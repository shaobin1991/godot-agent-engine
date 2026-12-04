# Godot Agent Engine

Windows developer-preview packaging and acceptance: [release guide](agent/docs/release.md). The candidate includes editor and MCP runtime tools; publication and model-host acceptance are separate gates.

English | [简体中文](README.zh.md)

An experimental Godot fork for coding agents. Structured calls, controlled execution, and visual feedback let agents query the engine, change isolated experiment state, inspect results, and handle failures. The external agent host provides model planning and conversation; this project provides engine execution and feedback.


Saved-source authoring context is also available through the existing job tools, with inheritance/instance overrides and source hashes. Runtime batches can explicitly select property-only recovery when a whole-scene snapshot is unsuitable. See [engine jobs](agent/docs/jobs.md) and [sessions](agent/docs/sessions.md).

## Agent-driven validation

A controlled scene session keeps input, simulation, state inspection and images in one workflow:

- Replay InputMap action presses, holds and releases without taking desktop focus.
- Advance a specified number of physics frames, then inspect runtime properties without wall-clock waiting to choose the sample time.
- Inspect a batch of UI rectangles for viewport overflow, ancestor clipping and visibility filters without drawing or advancing frames; request images when appearance needs checking.
- Read task-scoped development context with typed properties and related layout, guard edits against stale session versions, and explicitly export/publish changes when they should reach source files.
- Combine exact frame advancement and selected state/layout observations in one call, with optional full, pixel-region or Control-target images.
- Capture off-screen PNGs together with selected state without advancing physics, making logic and visuals easier to compare at the same simulation step.
- Repeat checks in isolated project copies with private user data and automatic worker cleanup, reducing setup work and the risk of changing the source project.

These controls make execution and validation easier to observe and automate. End-to-end time, tool-call and token savings depend on the workload and are not guaranteed by these controls. Code quality still depends on the external agent and its tools. See [Real scene sessions](agent/docs/sessions.md) for input, rendering and replay boundaries.

## Implemented AI / agent capabilities

The default configuration keeps upstream Godot MCP for general editing and exposes 15 complementary runtime tools. Nine legacy version/object/fixture/fixed-UI tools require explicit `--diagnostics`. Normal startup does not launch the detached diagnostic service. See [MCP profiles](agent/docs/mcp.md). The table includes retained implementation experiments; existence does not establish that an engine-source patch is necessary.

| Capability | Current implementation |
|---|---|
| Engine service | A native C++ `AgentMainLoop` starts a persistent headless service from the CLI. It waits for events when idle and wakes on requests or task completion. Diagnostic tasks support a bounded queue, status queries, and cooperative cancellation. |
| Background tasks and concurrent queries | Submit actual import, resource transaction and render jobs through the existing MCP adapter. Two workers run same-project imports/previews or disjoint resource edits concurrently. Conflicting writes queue; publication checks the source revision and revalidates against intervening edits before merging. Explicit draft batches combine up to eight resource edits into one import/validation/publication job. The scheduler supports bounded queues, dependencies, cancellation, deadlines and process-tree cleanup. |
| Unified remote calls | TCP, STDIO, and WebSocket share JSON-RPC validation and dispatch, with request IDs, batches, notifications, and explicit error responses. |
| Controlled engine API | Metadata is exported from the actual ClassDB. An allowlist drives API descriptions and generated C++ wrappers, with type, default argument, and method signature checks. |
| Owned object operations | Create detached `Node`/`Node2D` instances, inspect and edit allowlisted properties, manage parent/child relationships, and release subtrees. Process-local handles reject stale or foreign references; errors identify the failed operation. |
| Real scene sessions | Open isolated trusted projects, create/edit/free real nodes and resources with scoped handles and rich property values, then export `.res`/`.tres`/`.tscn` for validated publication. Two sessions have independent process and user-data lifetimes. |
| MCP integration | Upstream handles general editing; the extension handles real-scene execution, resource validation, jobs and feedback. Version queries and fixture tools are diagnostic-only. |
| Editing feedback and tracing | Upstream scene edits flow through freshness checks, candidate import and pixel-verified refresh. Failed refresh retains the prior copy. Bounded request traces correlate native tool phases without recording resource contents. |
| Resource transactions | Stage up to eight `.tscn`/`.tres`/binary `.res` changes together, import and validate with the full editor, preserve existing UIDs, coordinate writers and recover interrupted publication. Optional PCK packaging includes declared/imported dependencies and independent reload verification. |
| Controlled simulation and rollback | Pause/resume real scenes, advance exactly N native physics frames at a fixed delta, inject action and viewport-pointer input, and restore declared scene/resource/2D/3D rigid-body state. Failed compound edits use the same bounded snapshot mechanism. |
| On-demand off-screen rendering | Separate OpenGL workers render fixed UI and real 2D/3D scenes without showing or activating engine-owned windows. Session captures return actual PNG pixels and inspected state without advancing physics. Workers have private profiles and owned process-tree cleanup. |
| Preview copy management | Build capabilities and source freshness are checked before importing and running isolated copies. Full refresh validates a candidate before publication and restores the previous copy on failure. Runtime caches are separate from published copies. |

Engine calls in each process run on its main thread. The native diagnostic worker executes one task at a time. The MCP job scheduler runs independent engine processes concurrently, while project leases protect resource publication.

## Usage

The agent extensions currently target Windows x64. Building requires the Visual Studio C++ toolchain, Windows SDK, and Python. See **[Build and usage](agent/README.md)** for commands, native service calls, MCP setup, and image previews.

The upstream baseline is recorded in [agent/baseline.json](agent/baseline.json). Rebuild and run regression checks when upgrading it.

## Implementation

- [modules/agent_runtime/](modules/agent_runtime/): native service, transports, allowlisted bindings, tasks, and experiment snapshots.
- [agent/tools/](agent/tools/): builds, code generation, RPC clients, MCP adapter, and verification scripts.
- [agent/workers/](agent/workers/): capability probes and image workers.
- [Verification project generator](agent/tools/verification_project.py): prepares disposable scenes under ignored artifacts for preview and refresh checks.
- [MCP setup](agent/docs/mcp.md): pinned upstream project tools and native extension configuration.
- [Engine jobs](agent/docs/jobs.md): actual imports, resource transactions and captures with bounded scheduling and cancellation.
- [Real scene sessions](agent/docs/sessions.md): object lifetimes, resource export, exact stepping, declared rollback and 2D/3D captures.
- [Owned object API](agent/docs/objects.md): methods, property types, ownership, lifecycle, and errors.
- [Architecture](agent/docs/architecture.md): call paths, thread and process boundaries, and state and resource flow.
- [Validation](agent/docs/validation.md): regression commands and check coverage.

## Current scope

Generated ClassDB bindings cover allowlisted read-only singleton calls. The detached object API remains available; real project sessions provide separate scene/resource handles, rich property values, native physics stepping and declared state snapshots. Snapshot scope excludes VM stacks, solver/contact caches, autoloads outside the captured root, GPU and external state; it does not promise complete application rollback.

Off-screen rendering uses a hidden native OpenGL drawable: the opt-in Agent policy prevents engine-owned windows from displaying or activating from startup through shutdown. A supported Windows graphics driver is required. Sessions operate on trusted project copies; they do not attach to an existing GUI editor or supply a model planner. Resource-set leases coordinate Agent writers; arbitrary GUI readers/writers are outside multi-file consistency guarantees. Existing project previews disable scene processing; use real scene sessions for controlled simulation.

## Upstream and licensing

This project is based on [Godot Engine](https://github.com/godotengine/godot), preserving its source history, [license](LICENSE.txt), and [copyright notices](COPYRIGHT.txt). See the [official documentation](https://docs.godotengine.org/) for general Godot features. The original agent layer license is in [agent/LICENSE](agent/LICENSE).

This project is independently maintained and is not affiliated with the Godot Foundation.
