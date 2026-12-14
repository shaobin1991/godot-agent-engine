# Changes from upstream Godot

English | [简体中文](changes.zh.md)

Godot Agent Engine 0.1.0 builds on Godot 4.7.2. This guide describes the responsibilities of the project tools, runtime server and native module.

## Reused capabilities

Godot provides the editor, CLI, scene and resource APIs, input simulation and rendering. Godot Agent MCP inherits the editing tools from [Coding-Solo/godot-mcp](https://github.com/Coding-Solo/godot-mcp/tree/1209744fad78f3998f98c7394fd0f6ef50da5281). The engine repository pins version 0.1.1 for compatibility tests only.

## Added workflows for agents

Godot Agent MCP exposes **17 project tools and 15 runtime tools** over one connection. The 0.1.0 package includes the same tool set; normal startup does not launch the separate diagnostic service, which adds nine optional tools. See [MCP setup](../docs/mcp.md).

| Workflow | What this project adds |
|---|---|
| Isolated runtime sessions | Private project copies, user data and owned processes; typed scene/resource handles; action and pointer input; explicit frame advancement and declared-state restoration. |
| Development context | Bounded runtime properties and related layout; saved-source inheritance/instance overrides without constructing the target scene; source hashes and session-version guards. |
| State and visual observation | One ordered request can advance frames, sample selected state/layout and return actual PNG pixels. Full, pixel-region and Control-target captures are supported; capture does not advance physics. |
| Resource publication | Export runtime edits explicitly, stage up to eight resource changes, import and validate with the editor, preserve UIDs, check source revisions and recover interrupted publication. Failed preview refresh retains the prior copy. |
| Jobs and concurrency | Bounded queues, dependencies, cancellation, deadlines and cleanup. Independent processes can overlap work; conflicting resource writes queue. This does not make SceneTree operations parallel within one process. |
| Local installation | Offline Python wheels, pinned Node dependencies, generated MCP configuration, checksums and an end-to-end smoke check. Runtime artifacts can be stored outside the installation. |

Implementation is split between [Python tools](../tools/) and [GDScript workers](../workers/), using public APIs and the native extensions below. See [sessions](../docs/sessions.md), [jobs](../docs/jobs.md) and [resource transactions](../docs/resources.md) for operation limits.

## Actual native source modifications

Relative to [the declared upstream baseline](../baseline.json), native code is added under `modules/agent_runtime/` and existing integration changes are confined to the files listed below.

| Source | Implemented change |
|---|---|
| [Platform backends](../../modules/agent_runtime/agent_platform.h) | Select Windows or POSIX events and native STDIO/TCP implementations at build time. Linux process supervision and Xvfb rendering are handled in the Python tools. |
| [AgentSceneTree](../../modules/agent_runtime/agent_scene_tree.cpp) | Dispatch requests between complete native iterations; control frame advancement and coordinate declared state/input snapshots. |
| [Input](../../core/input/input.h) | Narrow `AgentSceneTree` friendship to restore validated action caches under the Input mutex without synthesizing press/release edges. |
| [Main](../../main/main.cpp), [declaration](../../main/main.h) | Read the parsed fixed-FPS setting so controlled sessions can validate their frame driver. |
| [MainLoop](../../core/os/main_loop.h), [Windows OS loop](../../platform/windows/os_windows.cpp), [LinuxBSD OS loop](../../platform/linuxbsd/os_linuxbsd.cpp) | Opt-in service-loop dispatch and event waiting for the native service; ordinary SceneTree keeps its existing iteration path. |
| [Windows display server](../../platform/windows/display_server_windows.cpp), [Windows OS](../../platform/windows/os_windows.cpp), [offscreen policy](../../modules/agent_runtime/agent_offscreen_windows.h) | Opt-in suppression of engine window display/focus, fullscreen transitions and modal alerts during Agent rendering. A real OpenGL drawable and driver are still required. |
| [Resource metadata bridge](../../modules/agent_runtime/agent_resource_info.cpp) | UID inspection and tree-free autoload-name declaration for saved-source inspection, without constructing runtime autoloads. |

With `--diagnostics`, the runtime starts a separate native diagnostic process and exposes nine additional tools, bringing the extension total to 24.

See [architecture](architecture.md) and [validation](validation.md).

## Editor build differences and limits

The editor includes 3D, 2D/3D physics, Vulkan and OpenGL. Direct3D 12, ANGLE and AccessKit are disabled. The separate `.agent.exe` handles diagnostics without rendering. See [build options](../README.md).

Runtime sessions open trusted project copies in separate processes. Snapshots restore declared state and cannot undo external side effects.
