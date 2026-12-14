# Architecture

Runtime distribution uses `package_release.py` after serial regression gates. It includes the two engine roles and offline tool dependencies, with an explicit file manifest and SHA-256 sidecar. `setup_release.py` verifies the extracted files before local installation and emits configuration without changing a host's global settings. Packaging does not replace engine builds or imply full-model-host acceptance; see [release guide](release.md).

English | [简体中文](architecture.zh.md)

## Call paths

```mermaid
flowchart LR
    Client[AI client] -->|MCP STDIO| Node[Godot Agent MCP]
    Node -->|Project edits| Editor[Godot editor]
    Node -->|Private JSON pipe| MCP[Python runtime]
    MCP -->|Isolated import| Editor
    MCP -->|Sessions and PNG| Visual[Engine workers]
    MCP -.->|Diagnostics| Native[AgentMainLoop]
    RPC[RPC client] -->|TCP / STDIO / WebSocket| Native
```

Only Node exposes MCP to the client. Editing tools write to the specified project. The runtime opens saved files in isolated copies. Sessions do not share live editor objects. See [MCP setup](mcp.md).

The external host handles model execution and tool selection. The default adapter owns real-scene, job and preview workers and returns selected state or PNG data. Only explicit `--diagnostics` starts the separate detached-object/fixture service. This separates general editing, complementary execution and legacy experiments; it does not establish that each native component requires an engine-source modification.

## Native service and thread boundaries

[AgentMainLoop](../../modules/agent_runtime/agent_main_loop.cpp) is selected explicitly with `--main-loop AgentMainLoop`. The Windows entry point uses MainLoop's service flag to select the wait-and-dispatch path. Ordinary SceneTree execution keeps its existing frame loop.

TCP, STDIO, and WebSocket share protocol validation and dispatch in [agent_rpc.cpp](../../modules/agent_runtime/agent_rpc.cpp). Engine calls run on the main thread. A separate task thread currently handles cancellable diagnostic tasks. The worker runs concurrently with request handling, so a long diagnostic task does not block queries from other clients. There is currently one worker: queued tasks execute sequentially, with up to eight pending tasks and 32 retained records. Task APIs support submission, status queries, statistics, cooperative cancellation, and release. Input sizes are bounded. Task completion and shutdown wake the service. SceneTree, resource, and rendering calls are not executed by this worker.

## Controlled bindings

The [allowlist](../api/allowlist.json) declares the singleton methods exposed to callers. The executable exports actual ClassDB signatures through `api.metadata`. The [generator](../tools/generate_bindings.py) checks arguments, types, and defaults, then generates API descriptions and compiled wrappers. Export metadata again and rebuild when changing the engine version or allowlist.

Generated bindings cover allowlisted read-only singleton calls. The separate [owned object API](objects.md) in [agent_objects.cpp](../../modules/agent_runtime/agent_objects.cpp) manages detached Node/Node2D graphs on the main thread. An explicit class/property policy bounds mutation. Opaque handles map to ObjectIDs and are resolved through ObjectDB on every call. A random namespace rejects handles from other processes; subtree release invalidates descendant handles before deletion. The service caps ownership at 64 nodes and clears them on normal shutdown. Arbitrary reflection calls and live project access are not exposed.

The MCP adapter uses the MCP SDK and forwards native object operations through one `engine_objects` tool. Native policy and lifecycle remain independent of MCP.

## Experiment state and rollback

[agent_snapshots.cpp](../../modules/agent_runtime/agent_snapshots.cpp) saves isolated two-node experiment state as a PackedScene. MCP compound operations create a snapshot before applying changes, then restore state on failure and release the snapshot. This covers only the experiment state, excluding active games, GPU state, physics, and external files.

## Off-screen rendering and resource copies

Project snapshots prune excluded metadata directories during traversal, including `.git`, `.codex` and `__pycache__`. Source-only scans skip `.godot`; cache-inclusive scans retain the declared import caches. Included files still receive content hashes and resolved-path boundary checks, so source changes and redirected files remain detectable.

Windows workers and preview copies use native file-copy progress callbacks for cooperative cancellation, including long Unicode paths. Other platforms retain the chunked Python copy. Copies remain independent, preserve file metadata and undergo the same destination/source content checks; no project cache or application save is shared to achieve this optimization.

Private editor profiles may be seeded with native documentation captured after a successful import. The adapter keeps at most two immutable snapshots in memory, each limited to 16 MiB and keyed by the exact editor executable hash. Each worker receives a verified private copy; Godot also checks its native documentation version. Project script/extension documentation, editor settings, application data and project import caches are not shared. Missing or unsupported snapshots use normal cold initialization; adapter restart discards the snapshots.

[visual_client.py](../tools/visual_client.py) manages the fixed UI OpenGL worker and checks request state, revisions, PNG format, and digests. The headless service and the full Editor preview renderer use separate processes. Both preview workers disable the automatic render loop and call `RenderingServer.force_draw(false)` on request. The fixed UI uses a SubViewport with `UPDATE_ONCE`, then reads its texture and encodes PNG data. Project previews read the root viewport texture. On Windows the native Agent offscreen policy suppresses engine window visibility and activation from creation onward; a Windows OpenGL driver is required. Returning an image does not require an intermediate screenshot file.

[project_visual_client.py](../tools/project_visual_client.py) and [prepare_project_preview.py](../tools/prepare_project_preview.py) manage one configured project copy. The default source is an ignored temporary scene prepared by the [verification project generator](../tools/verification_project.py). Worker project configurations are prepared by [runtime_projects.py](../tools/runtime_projects.py) under ignored artifacts; executable workers remain in source. Source file digests track freshness. A candidate must pass capability checks, matching editor import, and scene rendering before replacing the published copy. Failures preserve the previous copy. Actual rendering uses disposable copies so runtime caches cannot alter published resources.

[scene_preview.gd](../workers/scene_preview.gd) instantiates a requested PackedScene, disables its processing, waits for layout notifications, and reads the viewport texture. The Windows Agent renderer enables `GODOT_AGENT_OFFSCREEN=1` before process startup. Native window creation removes visible/activation styles; subsequent engine show/focus calls remain suppressed, fullscreen transitions stay windowed, and native modal dialogs are unavailable. A hidden native OpenGL drawable still requires a supported Windows graphics driver. This is not the dummy `--headless` renderer or an untrusted-code sandbox.

It contains no application-specific state construction. Scene initialization can execute project code; this is a trusted local interface.

Import uses `--import` and checks exit status, errors, and interrupted scans. Fixed service/UI fixtures have no global script classes and may initialize an empty class cache. Configured project copies still go through editor import. Texture-free scenes are supported; [import verification](validation.md) separately checks texture outputs on a tiny resource fixture.

## Linux runtime

The [LinuxBSD loop](../../platform/linuxbsd/os_linuxbsd.cpp) dispatches service requests before entering a regular engine iteration. While paused, a query or capture advances no simulation frames. Explicit steps enter the existing native iteration. A [worker supervisor](../tools/owned_process_linux.py) owns the process tree and launches graphical workers with Xvfb.

## Real engine jobs

The existing MCP adapter owns a bounded two-worker scheduler. It copies request correlation into worker contexts, allows same-project read jobs or disjoint resource writes to overlap, while queuing conflicting jobs, and checks retained dependency results before dispatch. Each engine process remains responsible for its own main-thread Godot work. Private editor profiles and project copies separate jobs; a shared project lease protects source copying and publication. Import and validation run outside the lease. Concurrent resource sets optimistically reimport the latest project copy and reload the changed roots and their dependencies after any source revision change, with at most three attempts; publication and recovery remain exclusive. A Windows Job Object receives each suspended child before it resumes and owns its descendants through completion or cancellation. File preparation uses streaming hashing/copying and cancellation checkpoints. A resource commit fence finishes publication or rollback before reporting a terminal job state. A bounded draft collector stages member patches without holding worker threads. Explicit flush freezes one batch and submits its resource union through the same transaction, with a captured-source check; completion clears only that batch's dirty paths. See [Engine jobs](jobs.md) for lifecycle and [Resource publication](resources.md) for recovery boundaries.

## Real scene sessions

`import_settings.py` defers GUI resources and their declared feature overrides only while importing the private project copy. The shared import path restores the original configuration, then checks normal startup in the import profile when GUI settings may be present. Missing or invalid fonts/themes remain failures across imports, transactions, preview refreshes and sessions. Pointer input joins the action queue as bounded dictionaries and is dispatched as native mouse-button events; it does not use desktop input automation.

`AgentSceneTree` reuses native STDIO and JSON-RPC. It handles requests between complete `Main::iteration()` calls; input is delivered before an iteration so just-pressed flags apply to that physics frame. The small `Main::get_fixed_fps()` accessor validates the actual parsed frame driver against the copied project's physics rate. It does not change ordinary SceneTree or physics behavior.

`scene_sessions.py` owns imported project copies, private profiles and process trees. `runtime_session.gd` implements explicit object/resource operations; `scene_values.gd` validates typed values. `scene_snapshots.gd` uses one native Resource deep-duplication operation with PackedScene and ResourceSaver, preserving mutable aliases and original script references. Restoration replaces the declared graph and invalidates handles by generation. See [Sessions](sessions.md) · [Frame inspection](visual.md) · [Snapshots](snapshots.md) for interfaces and exclusions. Both original preview clients also use private profiles and owned process trees.

Action snapshots use a narrow `Input` friendship for `AgentSceneTree` to restore validated action caches under the existing Input mutex. Press/release markers are stored relative to physics/process frames and rebased without advancing the clock. Calling ordinary `Input.action_press/release` would synthesize new edges; ordinary engine input behavior is unchanged. Physical device state and event-object identity remain outside the declared snapshot scope.

`scene_layout.gd` computes bounded Control geometry in the existing session request path. It uses native canvas transforms, polygon/viewport intersection and supported ancestor rectangle clips, with separate visibility-filter evidence. It neither invokes arbitrary object methods nor flushes deferred layout. Unknown clipping and uncertified pixel/input visibility remain explicit; no separate service or native binding is needed.

`scene_context.gd` aggregates explicit runtime targets, typed property metadata and bounded relatives, reusing existing object/property/layout operations. It labels runtime state separately from source publication. `scene_observation.gd` orders explicit advancement and selected observations, and validates state/layout across drawing before producing a full or cropped image. `scene_sessions.py` verifies nested observation image paths/hashes using the same owned-file policy as capture. Resource retries use `transaction_candidate.py` to resynchronize task-local source bytes and native import caches; each retry retains complete validation and a fresh private editor profile.

Saved-source jobs reuse the isolated import/read pipeline, then inspect SceneState in a tree-free MainLoop. The small native `AgentResourceInfo.prepare_autoload_metadata` bridge performs only startup-style singleton-name declaration and refuses live SceneTree use. Runtime autoloads are not constructed by this reader. Property-scoped edits use `scene_property_edits.gd`; the default scene snapshot path remains in `scene_snapshots.gd`. `OwnedTemporaryDirectory` shares bounded Windows cleanup (up to 20 attempts at 250 ms intervals for transient image/directory locks; persistent failures remain errors) and canonical artifact containment across workers, jobs, sessions and transaction candidates.

Multi-scene source reads use the existing saved-scene job with a bounded selection list. All selections share import, source identity and aggregate scan/reply budgets. The adapter checks candidate input fidelity before and after the reader as well as the original source version before returning. Generated native sidecars/caches remain distinct from authored inputs.

### Scene import reuse

`session_imports.py` captures immutable file contents after successful import, before session overrides and runtime initialization. Under the project lease, a hit checks the source manifest and editor hash, restores the contents into a new private directory and rechecks the source. Processes and user data remain isolated. Only the runtime process retains the in-memory entry.
