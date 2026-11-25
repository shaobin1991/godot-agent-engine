# Godot Agent Engine

English | [简体中文](README.zh.md)

An experimental Godot fork for coding agents. Structured calls, controlled execution, and visual feedback let agents query the engine, change isolated experiment state, inspect results, and handle failures. The external agent host provides model planning and conversation; this project provides engine execution and feedback.

## Implemented AI / agent capabilities

| Capability | Current implementation |
|---|---|
| Engine service | A native C++ `AgentMainLoop` starts a persistent headless service from the CLI. It waits for events when idle and wakes on requests or task completion. Diagnostic tasks support a bounded queue, status queries, and cooperative cancellation. |
| Background tasks and concurrent queries | Submit actual import, resource transaction and render jobs through the existing MCP adapter. Two workers run independent projects concurrently, serialize work per project and support bounded queues, dependencies, cancellation, deadlines and process-tree cleanup. |
| Unified remote calls | TCP, STDIO, and WebSocket share JSON-RPC validation and dispatch, with request IDs, batches, notifications, and explicit error responses. |
| Controlled engine API | Metadata is exported from the actual ClassDB. An allowlist drives API descriptions and generated C++ wrappers, with type, default argument, and method signature checks. |
| Owned object operations | Create detached `Node`/`Node2D` instances, inspect and edit allowlisted properties, manage parent/child relationships, and release subtrees. Process-local handles reject stale or foreign references; errors identify the failed operation. |
| MCP integration | Coding-Solo/godot-mcp supplies general project tools. A thin Python MCP adapter exposes native engine queries, owned objects, experiment snapshots, compound operations, and isolated previews. |
| Editing feedback and tracing | Upstream scene edits flow through freshness checks, candidate import and pixel-verified refresh. Failed refresh retains the prior copy. Bounded request traces correlate native tool phases without recording resource contents. |
| Resource transactions | Stage up to eight `.tscn`/`.tres`/binary `.res` changes together, import and validate with the full editor, preserve existing UIDs, coordinate writers and recover interrupted publication. Optional PCK packaging includes declared/imported dependencies and independent reload verification. |
| Experiment snapshots and rollback | PackedScene saves and restores an isolated two-node experiment. Failed compound operations restore state and release the snapshot. |
| On-demand off-screen rendering | A separate OpenGL worker renders fixed UI or 2D project scenes from isolated copies into a viewport texture without presenting the result on screen. Automatic rendering is disabled; requests explicitly trigger drawing. The same MCP response returns PNG data and state, with image digest verification. |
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
- [Owned object API](agent/docs/objects.md): methods, property types, ownership, lifecycle, and errors.
- [Architecture](agent/docs/architecture.md): call paths, thread and process boundaries, and state and resource flow.
- [Validation](agent/docs/validation.md): regression commands and check coverage.

## Current scope

Generated ClassDB bindings cover allowlisted read-only singleton calls. The separate owned object API supports detached Node/Node2D graphs and selected properties. Snapshots still cover only the two-node experiment, excluding owned object graphs and complete game state. The fixed UI can be verified independently.

Off-screen rendering uses a hidden native OpenGL drawable: the opt-in Agent policy prevents engine-owned windows from displaying or activating from startup through shutdown. A supported Windows graphics driver is required. Native live-project editing, physics stepping, full scene restoration, and a model planner are not currently provided. Resource-set leases coordinate Agent writers; arbitrary GUI readers/writers are outside multi-file consistency guarantees. Project previews instantiate trusted scenes and disable their processing; they do not provide simulation or application-specific state construction.

## Upstream and licensing

This project is based on [Godot Engine](https://github.com/godotengine/godot), preserving its source history, [license](LICENSE.txt), and [copyright notices](COPYRIGHT.txt). See the [official documentation](https://docs.godotengine.org/) for general Godot features. The original agent layer license is in [agent/LICENSE](agent/LICENSE).

This project is independently maintained and is not affiliated with the Godot Foundation.
