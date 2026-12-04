# Real scene sessions

English | [简体中文](sessions.zh.md)

The existing native MCP adapter can own two real project sessions. Each session imports a private project copy, starts a full editor with `AgentSceneTree`, and waits paused. Project scripts and extensions execute as trusted code. Application data, editor settings, caches and temporary files belong to the worker; closing it terminates its process tree and removes its private workspace. Source files, caches and saves remain separate.

## Opening and closing

Call `engine_session_open(project_path, scene, physics_hz=60, rendering=false, width=320, height=180)`. `scene` is a canonical `res://` scene path. The physics rate is 1–240 Hz; the session configures both the engine's fixed frame driver and the copied project's physics setting. Project changes to the physics rate or effective time scale stop controlled advancement. The result includes `session_id`, source/editor hashes, phase, engine PIDs and initial runtime state. Opening executes project initialization; pause starts after initialization, before the first controlled frame.

`engine_session_control(operation="list")` lists opening/ready sessions. `operation="close", session_id=...` closes one; adapter shutdown closes all. `operation="logs"` reads bounded diagnostic events with an optional `cursor` and `limit` (1–200). Cursors expire and belong to one worker. Normal `print()` output is suppressed with the engine's `--quiet` option to keep STDIO RPC intact; errors and `printerr()` remain in diagnostics. Logs and compact verification artifacts are local, outside tracked source content.

`engine_session_call(session_id, operation, params={}, timeout_seconds=30)` sends a serialized call to that session. Calls to separate sessions may run concurrently. Timeout is 0.1–120 seconds; expiry closes the owned process tree, because a script may be stuck inside a setter or callback. A call does not provide a code sandbox or prevent trusted code from accessing the machine.

Closing a session stops its audio players, frees the isolated scene and autoload children, and drains native iterations while waiting up to two seconds for weakly observed playbacks to retire. These are shutdown frames after the last collected observation, not additional replay samples. Cleanup errors remain failures before the owned process is terminated. This does not establish audible output or device latency.

An error reported after worker termination still releases the closed session's capacity. Adapter shutdown attempts every session before reporting cleanup failures; sessions whose workspace cleanup failed remain available for diagnosis.

## Objects and values

Use `describe` for allowlisted node/resource classes and limits, `status` for state, `find` with a scene-relative `path`, and `nodes` with optional `parent`, `offset` and `limit` (1–32). Object descriptions contain scoped handles. `get` takes `handle` and up to 16 `properties`; `set` takes `handle`, `property`, `value`. Properties come from the actual runtime property list; `script`, `owner`, `scene_file_path` and read-only fields cannot be assigned. Setters are checked by reading the result back. Arbitrary method invocation is unavailable.

Nodes: `create_node` takes `class`, `name`, optional `parent`; `free_node` takes `handle`; `reparent` takes `handle` and `parent`. The scene root cannot be freed. Resources: `create_resource` takes `class`; `load_resource` takes a canonical project `.res`, `.tres` or `.tscn` path in `resource`; `release_resource` drops the session's owned reference and handle. `release_handle` releases an identifier without freeing a scene node. Handles are weak references; references held by scene properties can keep resources alive. Creation is limited to 512 scene nodes, 128 owned resources and 1,024 handles. Freed, released, foreign and pre-restore handles fail explicitly.

Primitive JSON values and arrays are supported. Vectors, colors and transforms use tags, for example `{"$type":"Vector3","values":[1,2,3]}` and `{"$type":"Color","values":[0,1,0,1]}`. Supported tags include Vector2/3/4 and integer variants, Rect2/Rect2i, Quaternion, Basis, Transform2D and Transform3D. Components must be finite within ±1,000,000. `StringName`/`NodePath` use a `value` string; exact 64-bit integers use `{"$type":"Int64","value":"9007199254740993"}`. Resource/node references use `{"$type":"Object","handle":"..."}`; null resource references use JSON null. Packed arrays use their Godot type name and `items`; dictionaries can use `{"$type":"Dictionary","items":[[key,value]]}` for non-string keys. Containers have at most 64 entries, eight levels of nesting and strings at most 8,192 UTF-8 bytes. Nested reads also stop at 2,048 total entries or an estimated 128 KiB budget; native replies are limited to 48,000 bytes. Typed properties validate element types before assignment. Integer entries inside containers use Int64 tags even when small, preserving their type through Godot JSON; top-level safe scalar integers remain plain JSON numbers.

## Structured development context

`context` takes `targets` (1–8 objects), `ancestors` (0–4, default 1) and `children` (0–8, default 0). Each target selects exactly one existing `handle` or scene-relative `path`, with optional `properties` (at most 16). Control defaults include position, size, minimum size, anchors, offsets, size flags and mouse filter. Other defaults cover Node2D/Node3D transforms, basic Node fields or Resource names. Results include typed values, property metadata, bounded ancestor context, child descriptions and Control layout evidence; truncated relatives are marked. The reply is limited to 40,000 bytes. Request fewer targets/fields if it exceeds that budget.

```json
{"operation":"context","params":{"targets":[{"path":"HUD/Panel"}],"ancestors":1,"children":4}}
```

This supports understanding a parent/container before creating a node, choosing coordinates/properties, and reading back edits. Reuse `create_node`, `set` and `apply`; general saved-project editing stays with upstream MCP. `set` and `apply` can take `expected_generation` and `expected_revision` from the context and rejects mismatches before applying edits. `context` and `observe` accept the same optional guards. These counters track controller changes; matching counters do not certify settled layout or arbitrary script state. Re-read relevant data when pending callbacks or project code may change it.

Single-property `set` keeps its existing setter semantics and does not take a whole-scene rollback snapshot; use it for supported property edits when `apply` cannot snapshot the scene. A version guard does not add rollback or undo arbitrary setter side effects. `apply` retains its declared-snapshot limits.

Context requires pause and does not itself advance frames or settle layout. Property-list hooks and property getters can execute trusted project code, as with `get`. Metadata describes types and read-only flags; a setter may still reject a particular value. Protected property policy remains unchanged.

Responses identify `scope: "isolated_runtime"`, `saved_to_source: false`, the opened `source_snapshot_sha256` and `source_freshness: "not_rechecked"`. This is the private runtime copy, not a live GUI or a newly scanned source project. Reopen to consume later saved source changes. Export and resource publication explicitly save desired changes; inspecting or editing runtime objects does not save source files.

## Controlled execution

Cold session imports temporarily defer `gui/theme/custom_font` and `gui/theme/custom` in the isolated copy's `project.godot`, so their import data can be generated before ThemeDB loads them. Original bytes are restored even on failure. Runtime uses the original settings; missing or invalid GUI resources still fail normal loading.

`step` accepts `steps` (1–600) and optional `delta`, which must equal `1/physics_hz`. Each step runs one complete native main-loop iteration with exactly one real physics frame, including script callbacks, 2D/3D physics and normal deferred processing. The reply reports actual advancement; it is not a synthetic counter. `resume` runs paced iterations; `pause` acknowledges only between complete iterations. Control pause is separate from the game's `SceneTree.paused` flag. Paused requests do not automatically run physics or process callbacks.

`input` queues a known InputMap `action`, boolean `pressed` and optional `strength` (0–1), at most 64 events. Events are delivered before the next controlled frame. This supports action-based scripted replay; it does not emulate every operating-system input device.

## Ordered observations and targeted images

`observe` runs explicit `steps` (0–600, default 0), then reads `inspect` property queries (up to eight, using the `get` shape) and `layout_handles` (up to eight Controls). Optional `image` is a capture-options object; omit it for no rendering. The existing session serializes this entire operation, avoiding client-dependent ordering between separate step/read/capture calls.

```json
{"operation":"observe","params":{"steps":12,"inspect":[{"handle":"<state-handle>","properties":["health"]}],"layout_handles":["<ui-handle>"],"image":{"target":"<ui-handle>","padding":8}}}
```

Without an image, observation does not flush deferred work. With an image, capture explicitly flushes deferred work, samples selected state/layout, draws and checks those samples again. Drawing must not change the selected samples, scene generation or native frame counters. Results include `advanced`, frame/version metadata, `deferred_flushed`, `state`, `layout` and optional `image` metadata plus MCP image content. Input shape/handle/property checks precede advancement, but project execution can free a target or otherwise prevent later sampling. Such failures report the number of requested frames already run; simulation is not automatically rolled back. Use declared snapshots when replay needs rollback.

`capture` now accepts either `region: [x,y,width,height]` in rendered root-image pixels or `target: "<Control-handle>"` with optional integer `padding` (0–256). The same options are accepted inside `observe.image`. Regions are clipped to the root image and an empty intersection fails. Metadata reports full dimensions, the requested and returned regions, and cropped dimensions. Target capture uses the transformed Control rectangle, including rotation/scale, and requires its root viewport's logical size to match the image size; nested/custom viewport routing and root stretch need an explicit pixel region instead. Target bounds are not glyph/shader/occlusion bounds. Full capture remains available.

Cropping reduces returned pixels and PNG transfer; the root viewport is still rendered and read back in full. It does not establish reduced GPU work or a particular model-token saving. Rendering callbacks/deferred work retain the capture side effects described below. Run `python agent/tools/verify_development_workflow.py` for context → guarded edit → explicit export/publication, ordered samples, image-region equivalence and failure/cleanup checks.

## Declared snapshots and rollback

`pointer` queues viewport `x`, `y`, boolean `pressed` and optional `button` (1 left, 2 right, 3 middle). Omit `pressed` and `button` for motion. Motion carries relative displacement and the held-button mask; queued out-and-back events remain ordered within a frame. Coordinates must be inside the configured viewport. Pointer and action events share the 64-event queue and are delivered through native input before the next frame. Press and release explicitly. This exercises event-based UI/game input without moving the desktop cursor; it does not virtualize physical cursor polling or certify OS/device input. Snapshot creation/restoration requires all pointer events to be stepped and buttons released, because pointer device state is outside snapshot scope.

`snapshot_create` accepts optional `properties: [{"handle":"...","properties":["runtime_counter"]}]` (32 targets, 32 names each). Stored node properties are captured automatically; explicitly declare non-storage script fields and resource fields needed by the experiment. Snapshots support at most 512 InputMap actions. Up to eight snapshots capture a graph of at most 512 nodes, 256 resources and a bounded 32 MiB file/estimated resource graph. Node references are remapped within the captured root; mutable resource aliases are preserved through one Godot deep-duplication operation. Script references retain their original project paths.

`snapshot_restore` takes `snapshot_id`. It checks the snapshot hash, reconstructs the graph, applies stored/declared fields, processing flags, groups, original node ownership, shared resources, held/queued action input and rebased press/release frame markers, logical tick and rigid-body transforms, linear/angular velocities and sleep state. Original `_ready()` and `_enter_tree()` callbacks are not replayed on the reconstructed graph. Constructors and property setters may run. Constructors or setters that change the recorded node paths, classes or count reject restoration. A failed reconstruction retains the old root. Successful restoration increments the generation and invalidates every previous node/resource handle; rediscover objects by path. Native physics frame counters remain monotonic; `logical_tick` rewinds. `snapshot_release` removes the retained snapshot.

This is declared scene-state rollback. It excludes script stacks/coroutines, arbitrary deferred queues, autoloads and objects outside the root, contact/solver caches, global resource-cache identities, GPU state, external files, network activity and threads. It cannot undo arbitrary setter side effects. Physical device state and original input-event object IDs are excluded. Action caches restore directly under the Input lock, avoiding synthetic press/release edges; native frame markers rebase to the current monotonically increasing counters. Contact-heavy or custom solver replay may differ; choose explicit state and physics tolerances for the experiment. Capture flushes pending deferred initialization first, which may invoke project callbacks. Snapshot/export calls reject changed runtime project code; reopen after code changes.

`apply` takes 1–8 `changes` with `handle`, `property`, `value`. It validates types, captures a temporary declared snapshot, applies changes and restores that snapshot if a setter rejects a value. Inspect both `applied` and `rolled_back`; failed rollback is reported explicitly. Rollback changes handle generation as above.

## UI geometry without images

`inspect_layout` accepts `handles` (1–8 distinct Control handles) and optional `tolerance` (0–16, default 0.5 viewport units). It requires a paused session and uses native geometry getters in one serialized request. It does not draw, advance frames or flush deferred callbacks. For example:

```json
{"operation":"inspect_layout","params":{"handles":["<control-handle>"],"tolerance":0.5}}
```

The response identifies the generation, revision, logical tick and native frame counters. Each target reports its own viewport, bounds, per-side `overflow`, rectangle area inside the viewport, `remaining_geometry_area` after supported ancestor clips, `tree_visible`, filtered CanvasItem depths, `issues` and `unknown`. Tolerance only controls the viewport-overflow issue threshold; distances and areas are returned unchanged. Coordinates are logical units of the target's viewport, not desktop pixels. Camera and CanvasLayer transforms come from Godot; target rotation and negative scale use all four corners. A bare Node or `top_level` ends the CanvasItem clip/filter chain.

Ordinary axis-aligned Control ancestor clips are evaluated as geometry. Rotated/skewed ancestor clips, CanvasGroup and CanvasItem `clip_children` masks return unknown clipping with a null remaining area. Custom CanvasLayer routing to another viewport is rejected. Each CanvasItem chain is limited to 64 nodes; clip evidence includes at most eight names/depths, with an explicit total and truncation flag. Coordinates must be finite and within ±10000000 viewport units. Target count, invalid/stale/foreign handles and unsupported targets fail the whole request.

`layout_settlement: "not_certified"` means pending container sorts may still change the layout. Inspect reads the current state; it does not settle it implicitly. Explicit frame advancement or image capture may execute pending work. Deferred callbacks can change layout without advancing native frame counters or the controller revision; matching counters do not certify matching layout. `pixel_visibility` and `input_hit_test` are always `not_evaluated`: these rectangles exclude raster rounding, interpolation, custom drawing/shaders and occlusion. Nested viewports are evaluated locally, without claiming their final screen placement. A hidden or layer-filtered node can still have nonzero geometric area. Use images for appearance and input replay for interaction checks.

Run `python agent/tools/verify_scene_layout.py` for the default-MCP regression, including paused reads, deferred callbacks, clipping/transform cases, invalid handles, budgets and source isolation.

## Resource publication and pixels

`export_resource` takes `handle` and optional `format` (`res`, default, or `tres`); `export_scene` exports the current graph as `.tscn`. Exports are deep-copied, saved, assigned a new UID and reloaded by Godot. Output is limited to 2 MiB and includes content, encoding and hash. Pass that content to [resource publication](resources.md) to validate and publish into a real project. Existing-file UID preservation and concurrency guards belong to that publication operation. Session exports alone do not write the source project.

With `rendering=true`, `capture` returns actual root-viewport PNG pixels and metadata, optionally with up to eight `inspect` queries using the `get` shape. It checks that inspected state did not change while drawing. Drawing does not advance physics/process frames; normal rendering notifications and pending deferred work can execute. A supported Windows OpenGL driver and an Agent offscreen editor are required. Native window policy prevents engine-owned drawables from showing, focusing or activating during startup, capture and shutdown. Headless sessions reject capture rather than returning a blank image.

Run `agent/tools/verify_scene_values.py`, `agent/tools/verify_controlled_loop.py` and `agent/tools/verify_scene_sessions.py` with the repository Python; `--editor` selects a candidate full editor. These use disposable generic scenes with real 2D/3D rigid bodies, script fields, input, resources and rendered pixels. Results are local measurements, not platform-wide performance guarantees.

## Explicit property-only edit recovery

`apply` retains `rollback_scope: "scene"` by default, including existing snapshot/handle-generation behavior. Explicit `rollback_scope: "properties"` captures only the 1–8 selected object/property pairs, avoiding a whole-scene snapshot when unrelated materials or opaque state cannot be serialized. Pairs must be distinct, and optional expected generation/revision guards still run before mutation.

The property scope copies container/packed-array values while retaining resource/node reference identity. It validates all inputs before writing, verifies all selected desired values after all setters, and on failure restores selected values in reverse order before checking the full selected set again. Surviving handles remain usable. Failure increments the revision, even when selected values were restored. Inspect `applied`, `rolled_back`, `rollback_scope`, `error` and `restore_error`; a freed target or a setter refusing restoration reports `rolled_back: false`. Reopen or explicitly recover the experiment after such a failure.

This scope does not restore unselected fields, referenced-resource internals, node topology, input, physics or arbitrary getter/setter effects. Project code may execute on reads/writes. It does not silently replace the scene snapshot contract, and no automatic weaker fallback occurs. Publication/export remain explicit. Use declared scene snapshots when their wider scope is required and supported.

Viewport dimensions are explicit: each axis must be an integer in 64..4096, with at most 8,388,608 total pixels. Defaults remain 320x180. For a panorama, open a rendering session at 3840x1280 and use the existing capture/observe operations; one image comes from one viewport without application-specific tiling. The 12 MiB PNG file limit still applies, so a high-entropy image can be rejected even within the pixel budget. Larger viewports require more rendering resources; no GPU or token savings are implied.

For a wheel gesture use `pointer` with `x`, `y`, `wheel: "up"|"down"|"left"|"right"` and optional `factor` (finite, greater than 0 and at most 10; default 1). Do not include `button` or `pressed`; `factor` is only valid with `wheel`. The gesture occupies one shared queue slot and delivers an ordered press/release pair before the next physics frame, leaving held mouse buttons unchanged. Pending gestures block snapshots just like other pointer events. This drives native scroll/zoom handlers without moving the desktop cursor; fractional-factor behavior depends on the receiving control.

### Startup readiness budget

`engine_session_open(..., startup_timeout_seconds=30)` accepts a numeric readiness timeout from 0.1 to 120 seconds. The Python manager exposes the same option as `SceneSessions.open(..., startup_timeout=30)`. Set a larger value explicitly for a trusted scene whose initialization legitimately exceeds the default. The selected value is returned as `startup_timeout_seconds` in session metadata.

This budget covers the runtime readiness RPC after the scene process starts, including scene loading and initialization; it does not replace the separate copy/import budgets or bound the entire open request. Timeout still closes the owned process tree and private workspace. Cancellation remains active during the wait. Increasing the budget does not accelerate initialization or provide loading progress from inside a blocked script. Project-owned staged loading can continue using the existing explicit calls; no fallback to visible windows is made.

The MCP client must also allow enough total request time for copy, import and readiness. This parameter does not extend the host/client deadline.
