# Engine and MCP capabilities

English | [简体中文](modules.zh.md)

[Documentation](README.md)

Use the MCP project tools with a stock editor for file discovery, scene edits and editor logs. Pair the server with this fork when a task needs a paused runtime. The server coordinates requests. The native scene loop controls when input, physics and rendering run.

## What changes from stock Godot?

### Engine controls

| Capability | How it works |
| --- | --- |
| Frame stepping | The native `AgentSceneTree` pauses between complete engine iterations. Each step runs one physics frame, including script callbacks and physics processing. |
| Snapshot and restore | Rebuild the scene graph and restore stored properties, explicitly declared fields, shared resource relationships, action input and rigid body motion. Logical ticks can rewind while the engine physics frame counter keeps increasing. Snapshots exclude script stacks and physics solver caches. |
| Offscreen rendering | The Windows backend draws into a hidden OpenGL window and suppresses window display and focus changes. Linux uses a private Xvfb display. Viewport capture requires no desktop screenshot and advances no extra physics frames. Logic-only sessions can run headless. |

### Project inspection and editing

| Workflow | Runtime and MCP support |
| --- | --- |
| Filter running nodes | On the development branch, `query` filters by class, group and name inside the scene and can return only the count. |
| Compare frames | The development branch adds `record` for APNG capture at fixed physics intervals. Snapshots also restore Timer countdowns and pause state. |
| Compare state and pixels | One `observe` request can advance the simulation, read node properties and UI layout, and return a PNG of the viewport, a pixel region or a specific control. |
| Trace property values | Inspect running nodes and ancestor layouts. Read inheritance and instance overrides from saved scenes without instantiating the target scene. |
| Validate edits before saving | Session edits stay in an isolated copy. After explicit export, stage up to eight resource changes per batch, validate them through editor import and check source revisions before publication. Interrupted writes support recovery. |
| Reuse project imports | Pass `reuse_import: true` on successive opens over one connection. An unchanged project and editor can skip repeated imports. Each session still gets a private copy and a fresh process. |
| Schedule independent jobs | Up to two worker processes can run independent jobs concurrently. The scheduler queues dependencies and conflicting writes, supports cancellation and timeouts, and keeps operations within one scene sequential. |

See [native changes](changes.md), [Sessions](sessions.md) · [Frame inspection](visual.md) · [Snapshots](snapshots.md), [resource transactions](resources.md) and [job scheduling](jobs.md).

## Automation and diagnostics

One [MCP connection](mcp.md) handles both project editing and runtime inspection. Project tools edit files directly. Sessions run isolated copies.

- **Discover project files.** On the development branch, `list_project_files` pages through scenes, scripts and resources by type. `launch_editor` reports early startup errors.
- **Refresh a preview.** After saving a scene, call `project_preview_refresh` to reimport it and inspect the rendered result. If import or scene validation fails, the previous working preview remains available.
- **Export and package resources.** Export scenes and resources as `.tscn`, `.tres` or `.res`. A resource transaction can pack declared dependencies into a PCK. A separate engine process mounts the pack and loads its root resources. Platform game export is a separate step.
- **Trace calls.** Pass the same `trace_id` to runtime tools and query `engine_trace_events` for phase and native call timings. Session logs expose runtime errors.

### Native diagnostics service

Run the native service from the command line or enable `--diagnostics` in MCP. The service waits for events while idle and wakes on requests or background task completion. STDIO, TCP and WebSocket expose the same JSON-RPC 2.0 methods on this service. The standard MCP connection uses STDIO.

The [binding generator](../tools/generate_bindings.py) uses ClassDB signatures and an allowlist to generate wrappers and API descriptions. The development branch covers ten read-only methods, including inheritance, instantiation support, methods and signals. See [architecture](architecture.md) and [validation](validation.md).
