# Godot Agent Engine

English | [简体中文](README.zh.md)

**A Godot-based AI-native game engine that gives AI agents broader engine capabilities and makes game development and verification more efficient.**

[Quick start](#start) · [Documentation](agent/docs/README.md) · [Build from source](agent/README.md) · [Benchmarks](agent/docs/benchmarks.md)

[Contributing](agent/docs/contributing.md) · [Release notes](agent/release/NOTES.md) · [MIT license](LICENSE.txt) · [Third-party notices](COPYRIGHT.txt)

## Broader engine capabilities

Built on Godot 4.7.2, Godot Agent Engine retains the full graphical editor. One MCP connection reuses Godot Agent MCP's project-editing tools and adds scene, resource and runtime workflows. Engine changes focus on capabilities ordinary MCP calls cannot control: complete engine iterations, physics-frame stepping, runtime-state restoration and offscreen capture. Developers can keep working in the editor while an agent runs an isolated project copy in a worker process and controls it through tools, without operating the desktop UI.

**Trace a scene file through to its rendered result.** An agent can inspect node inheritance and property overrides, read runtime node state and UI layout, then compare them with the rendered image from the same frame to locate whether a problem comes from resource settings, runtime logic or layout.

**Turn a single run into a repeatable test.** An agent can inject input, control physics, save a scene snapshot and try different actions from the same starting point. Development builds can also record frames at fixed intervals to inspect changes over time.

**Take resource changes through validation and publication.** An agent can schedule resource imports, scene previews and packaging as dependent jobs. Before writing changes back, the engine checks resource dependencies and source revisions, with recovery for interrupted transactions. Developers can follow one trace across phases to inspect timings and runtime errors.

### Runtime control and visual feedback

| Capability | Implementation and result |
| --- | --- |
| [Exact stepping and input](agent/docs/sessions.md) | Native `AgentSceneTree` waits between complete engine iterations. Action, mouse and wheel events are delivered before the next step; queries and captures while paused do not advance physics. |
| [Offscreen rendering and layout inspection](agent/docs/visual.md) | Read properties, Control layout and actual pixels from the same frame. Capture the full viewport, a region or a selected Control. |
| [State snapshots and rollback](agent/docs/snapshots.md) | Restore the node graph, declared properties, shared resource relationships, action input and rigid body motion; Timer countdown and pause state are also supported. |
| [Scene queries and property sources](agent/docs/modules.md) | Inspect runtime nodes and parent layout, and read inherited scenes and instance overrides from saved sources. Development builds can filter by type, group and name. |

### Project isolation and resource management

| Capability | Implementation and result |
| --- | --- |
| [Isolated runtime](agent/docs/sessions.md) | Each session uses a separate project copy, user data and cache. |
| [Resource transactions and packaging](agent/docs/resources.md) | Validate up to eight changes per batch, preserve existing resource UIDs and recover interrupted writes. Declared dependencies can be packed into a PCK, then mounted and checked in a separate engine process. |

### Interfaces and diagnostics

- **[Unified MCP entry](agent/docs/mcp.md):** One service exposes 17 project tools and 15 runtime tools. Nine diagnostic tools are available as an opt-in profile.
- **[Native communication](agent/docs/architecture.md):** MCP remains the only client-facing entry; the optional native diagnostic process is an internal component, not a second MCP server. It exposes the same JSON-RPC 2.0 methods over STDIO, TCP and WebSocket, and waits for events while idle.
- **[API binding generation](agent/tools/generate_bindings.py):** Generate wrappers and interface descriptions from ClassDB signatures and an allowlist. Development builds cover ten read-only methods for class inheritance, instantiability, methods and signals.
- **[Call tracing](agent/docs/modules.md):** Reuse a `trace_id` across calls and inspect phase timings through `engine_trace_events`, alongside runtime errors in session logs.

[Source changes from upstream Godot](agent/docs/changes.md) · [Validation methods](agent/docs/validation.md)

## More efficient development and verification

Queries and aggregation stay inside Godot to reduce MCP round trips and repeated data transfer. Import reuse and job scheduling reduce repeated work and improve throughput for independent tasks. The measurements below are documented experiments; see [benchmarks](agent/docs/benchmarks.md) for environments, samples and limitations.

| Workload | Baseline | Optimized | Measured change |
| --- | --- | --- | --- |
| Count enemies among 100 child nodes | Page through nodes: 4 calls, 14,748 bytes, 44.32 ms | Count in Godot: 1 call, 292 bytes, 10.67 ms | 98% less response text; 76% lower median latency |
| Count four filters | Separate queries: 4 calls, 1,166 bytes, 44.86 ms | One engine traversal: 1 call, 279 bytes, 10.88 ms | 75% fewer calls |
| Recheck an unchanged image | 2 calls, transfer a 717-byte PNG, 42.20 ms | 1 call, no repeated image payload, 20.29 ms | Current state still returns with image metadata |
| Reuse an unchanged project import | Full import: 18.11 s | Cache hit: 10.10 s | 44% less opening time |
| Import independent project copies | Serial: 0.096 jobs/s | Two workers: 0.161 jobs/s | 1.67× throughput |

The first three measurements are controlled scene checks from a Windows x64 development build; the last two are from Godot Agent Engine 0.1.0. They measure specific workflows and do not imply that every operation is faster. In the ordinary add-node-and-save comparison, median times were 632 ms with stock Godot and upstream MCP and 624 ms with this project; the ranges overlap, so this does not establish a general speedup for editing.

The scheduler runs up to two workers at once. Dependencies and conflicting writes are queued; operations within one scene remain sequential. Resource imports, previews and packaging run concurrently only when task dependencies allow it.

<a id="start"></a>

## Quick start

The runtime package includes the Godot editor and Godot Agent MCP. Install Python 3.12 and Node.js 20+, extract the package to a writable directory and run the matching verification command from its root.

**[Windows x64 · ZIP](agent/release/README.md)** requires Python Launcher and an OpenGL driver. Python dependencies install offline.

```powershell
.\setup-release.bat --verify
```

**[Linux x64 · tar.gz development package](agent/docs/linux.md)** requires npm, Python venv, Xvfb, xauth and OpenGL dependencies. First-time setup needs network access.

```bash
python3.12 agent/tools/setup_linux.py --verify
```

### Connect an MCP client

1. Find the generated configuration under `agent/artifacts/`. On Windows, use `release/mcp-servers.json` or `release/codex-mcp.toml`; on Linux, use `linux/mcp-servers.json`.
2. Merge the `godot-agent` entry into the client configuration and reload it.
3. Call `get_godot_version` to check the editor, then call `engine_session_control` with `{"operation":"list"}`. With no active sessions, the result should contain `"sessions": []`.

**Run trusted projects only.** Runtime sessions use isolated copies; project editing tools modify the selected project directly.

## Compatibility and limits

- **Windows x64:** Editor, runtime service and ZIP installer are available. Captures use a hidden OpenGL window and still require a graphics session.
- **Linux x64:** The development tar.gz was verified on Ubuntu 24.04 x86_64 under WSL 1 with Xvfb and Mesa llvmpipe; it runs without a desktop. Native desktop GPU rendering and Wayland have not been verified.
- **macOS and other architectures:** No verified runtime package is available. See [platform support and replay checks](agent/docs/platforms.md).
- **Runtime:** Logic-only `--headless` sessions return no image. Snapshots restore declared state only. See [scene sessions](agent/docs/sessions.md).
- **Package:** The editor is unsigned and excludes the .NET editor and game export templates. See [build options](agent/README.md).

## Contributing

File reproducible issues or proposals in the repository that owns the component. [Contributing](agent/docs/contributing.md) · [Release notes](agent/release/NOTES.md)

## License

This project is based on [Godot Engine](https://github.com/godotengine/godot) and retains its [license](LICENSE.txt) and [third-party notices](COPYRIGHT.txt). The Agent layer license is in [agent/LICENSE](agent/LICENSE); the upstream version and commit are recorded in [agent/baseline.json](agent/baseline.json).

This is an independently maintained project and is not affiliated with the Godot Foundation.
