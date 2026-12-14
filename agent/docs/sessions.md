# Real scene sessions

English | [简体中文](sessions.zh.md)

The existing native MCP adapter can own two real project sessions. Each session prepares a private project copy, starts a full editor with `AgentSceneTree`, and waits paused. Project scripts and extensions execute as trusted code. Application data, editor settings, caches and temporary files belong to the worker; closing it terminates its process tree and removes its private workspace. Source files, caches and saves remain separate.

[Documentation](README.md) · [Frame inspection](visual.md) · [Replay](snapshots.md)

## Opening and closing

Call `engine_session_open(project_path, scene, physics_hz=60, rendering=false, width=320, height=180, startup_timeout_seconds=30, reuse_import=false)`. `scene` is a canonical `res://` scene path. The physics rate is 1–240 Hz; the session configures both the engine's fixed frame driver and the copied project's physics setting. Project changes to the physics rate or effective time scale stop controlled advancement. The result includes `session_id`, source/editor hashes, phase, engine PIDs and initial runtime state. Opening executes project initialization; pause starts after initialization, before the first controlled frame.

Viewport dimensions are explicit: each axis must be an integer in 64..4096, with at most 8,388,608 total pixels. Defaults remain 320x180. For a panorama, open a rendering session at 3840x1280 and use the existing capture/observe operations; one image comes from one viewport without application-specific tiling. The 12 MiB PNG file limit still applies, so a high-entropy image can be rejected even within the pixel budget. Larger viewports require more rendering resources; no GPU or token savings are implied.

After opening, inspect `startup_ms` to locate delays. Its `total` covers worker preparation through the first ready status, excluding client transport and the first capture. Compare `import` and `copy` on fresh starts with `restore` on hits. `capabilities` measures the engine feature check, `spawn` includes launch setup and `ready` measures the wait for the scene.

When `capabilities_reused` is true, a matching import also supplied a successful class and build feature check. Switching rendering modes, changing the offscreen setting, required classes or probe script triggers a fresh check. Each session still verifies its editor and starts a separate runtime.

To reuse an import across scenes in one project, pass `reuse_import: true` on the first and subsequent opens on the same MCP connection. Closing a session releases its runtime. The import stays available until replaced, disabled for that project or disconnected. Scene initialization runs again with fresh saves, object handles and runtime state.

| `import_status` | Meaning |
| --- | --- |
| `disabled` | Default. Discard any entry for this project and run a fresh import. |
| `stored` | A fresh import produced a reusable copy before scene initialization. |
| `hit` | The project path, source digest and editor digest matched. Editor import was skipped. |
| `bypassed` | Import completed but the copy exceeded the limits or could not be cached. |

One connection retains one project with at most 64 MiB of file contents and 8,192 files and directories combined. Leave reuse disabled for custom importers that depend on external files, environment variables, absolute paths or other dynamic inputs. The startup readiness timeout excludes copying, restoring and importing.

`engine_session_control(operation="list")` lists opening/ready sessions. `operation="close", session_id=...` closes one; adapter shutdown closes all. `operation="logs"` reads bounded diagnostic events with an optional `cursor` and `limit` (1–200). Cursors expire and belong to one worker. Normal `print()` output is suppressed with the engine's `--quiet` option to keep STDIO RPC intact; errors and `printerr()` remain in diagnostics. Logs and compact verification artifacts are local, outside tracked source content.

`engine_session_call(session_id, operation, params={}, timeout_seconds=30)` sends a serialized call to that session. Calls to separate sessions may run concurrently. Timeout is 0.1–120 seconds; expiry closes the owned process tree, because a script may be stuck inside a setter or callback. A call does not provide a code sandbox or prevent trusted code from accessing the machine.

Closing a session stops its audio players, frees the isolated scene and autoload children, and drains native iterations while waiting up to two seconds for weakly observed playbacks to retire. These are shutdown frames after the last collected observation, not additional replay samples. Cleanup errors remain failures before the owned process is terminated. This does not establish audible output or device latency.

An error reported after worker termination still releases the closed session's capacity. Adapter shutdown attempts every session before reporting cleanup failures; sessions whose workspace cleanup failed remain available for diagnosis.

### Startup readiness budget

`engine_session_open(..., startup_timeout_seconds=30)` accepts a numeric readiness timeout from 0.1 to 120 seconds. The Python manager exposes the same option as `SceneSessions.open(..., startup_timeout=30)`. Set a larger value explicitly for a trusted scene whose initialization legitimately exceeds the default. The selected value is returned as `startup_timeout_seconds` in session metadata.

This budget covers the runtime readiness RPC after the scene process starts, including scene loading and initialization; it does not replace the separate copy/import budgets or bound the entire open request. Timeout still closes the owned process tree and private workspace. Cancellation remains active during the wait. Increasing the budget does not accelerate initialization or provide loading progress from inside a blocked script. Project-owned staged loading can continue using the existing explicit calls; no fallback to visible windows is made.

The MCP client must also allow enough total request time for copy, import and readiness. This parameter does not extend the host/client deadline.

## Controlled execution

Cold session imports temporarily defer `gui/theme/custom_font` and `gui/theme/custom` in the isolated copy's `project.godot`, so their import data can be generated before ThemeDB loads them. Original bytes are restored even on failure. Runtime uses the original settings; missing or invalid GUI resources still fail normal loading.

`step` accepts `steps` (1–600) and optional `delta`, which must equal `1/physics_hz`. Each step runs one complete native main-loop iteration with exactly one real physics frame, including script callbacks, 2D/3D physics and normal deferred processing. The reply reports actual advancement; it is not a synthetic counter. `resume` runs paced iterations; `pause` acknowledges only between complete iterations. Control pause is separate from the game's `SceneTree.paused` flag. Paused requests do not automatically run physics or process callbacks.

`input` queues a known InputMap `action`, boolean `pressed` and optional `strength` (0–1), at most 64 events. Events are delivered before the next controlled frame. This supports action-based scripted replay; it does not emulate every operating-system input device.

### Pointer events

`pointer` queues viewport `x`, `y`, boolean `pressed` and optional `button` (1 left, 2 right, 3 middle). Omit `pressed` and `button` for motion. Motion carries relative displacement and the held-button mask; queued out-and-back events remain ordered within a frame. Coordinates must be inside the configured viewport. Pointer and action events share the 64-event queue and are delivered through native input before the next frame. Press and release explicitly. This exercises event-based UI/game input without moving the desktop cursor; it does not virtualize physical cursor polling or certify OS/device input. Snapshot creation/restoration requires all pointer events to be stepped and buttons released, because pointer device state is outside snapshot scope.

For a wheel gesture use `pointer` with `x`, `y`, `wheel: "up"|"down"|"left"|"right"` and optional `factor` (finite, greater than 0 and at most 10; default 1). Do not include `button` or `pressed`; `factor` is only valid with `wheel`. The gesture occupies one shared queue slot and delivers an ordered press/release pair before the next physics frame, leaving held mouse buttons unchanged. Pending gestures block snapshots just like other pointer events. This drives native scroll/zoom handlers without moving the desktop cursor; fractional-factor behavior depends on the receiving control.

## Objects and values

Use `describe` for allowlisted node/resource classes and limits, `status` for state, `find` with a scene-relative `path`, and `nodes` with optional `parent`, `offset` and `limit` (1–32). Object descriptions contain scoped handles. `get` takes `handle` and up to 16 `properties`; `set` takes `handle`, `property`, `value`. Properties come from the actual runtime property list; `script`, `owner`, `scene_file_path` and read-only fields cannot be assigned. Setters are checked by reading the result back. Arbitrary method invocation is unavailable.

Nodes: `create_node` takes `class`, `name`, optional `parent`; `free_node` takes `handle`; `reparent` takes `handle` and `parent`. The scene root cannot be freed. Resources: `create_resource` takes `class`; `load_resource` takes a canonical project `.res`, `.tres` or `.tscn` path in `resource`; `release_resource` drops the session's owned reference and handle. `release_handle` releases an identifier without freeing a scene node. Handles are weak references; references held by scene properties can keep resources alive. Creation is limited to 512 scene nodes, 128 owned resources and 1,024 handles. Freed, released, foreign and pre-restore handles fail explicitly.

Primitive JSON values and arrays are supported. Vectors, colors and transforms use tags, for example `{"$type":"Vector3","values":[1,2,3]}` and `{"$type":"Color","values":[0,1,0,1]}`. Supported tags include Vector2/3/4 and integer variants, Rect2/Rect2i, Quaternion, Basis, Transform2D and Transform3D. Components must be finite within ±1,000,000. `StringName`/`NodePath` use a `value` string; exact 64-bit integers use `{"$type":"Int64","value":"9007199254740993"}`. Resource/node references use `{"$type":"Object","handle":"..."}`; null resource references use JSON null. Packed arrays use their Godot type name and `items`; dictionaries can use `{"$type":"Dictionary","items":[[key,value]]}` for non-string keys. Containers have at most 64 entries, eight levels of nesting and strings at most 8,192 UTF-8 bytes. Nested reads also stop at 2,048 total entries or an estimated 128 KiB budget; native replies are limited to 48,000 bytes. Typed properties validate element types before assignment. Integer entries inside containers use Int64 tags even when small, preserving their type through Godot JSON; top-level safe scalar integers remain plain JSON numbers.

## Structured development context

`context` takes `targets` (1–8 objects), `ancestors` (0–4, default 1) and `children` (0–8, default 0). Each target selects exactly one existing `handle` or scene-relative `path`, with optional `properties` (at most 16). Control defaults include position, size, minimum size, anchors, offsets, size flags and mouse filter. Other defaults cover Node2D/Node3D transforms, basic Node fields or Resource names. Results include typed values, property metadata, bounded ancestor context, child descriptions and Control layout evidence; truncated relatives are marked. The reply is limited to 40,000 bytes. Request fewer targets/fields if it exceeds that budget.

```json
{"operation":"context","params":{"targets":[{"path":"HUD/Panel"}],"ancestors":1,"children":4}}
```

This supports understanding a parent/container before creating a node, choosing coordinates/properties, and reading back edits. Reuse `create_node`, `set` and `apply`; general saved-project editing stays with Godot Agent MCP. `set` and `apply` can take `expected_generation` and `expected_revision` from the context and rejects mismatches before applying edits. `context` and `observe` accept the same optional guards. These counters track controller changes; matching counters do not certify settled layout or arbitrary script state. Re-read relevant data when pending callbacks or project code may change it.

Single-property `set` keeps its existing setter semantics and does not take a whole-scene rollback snapshot; use it for supported property edits when `apply` cannot snapshot the scene. A version guard does not add rollback or undo arbitrary setter side effects. `apply` retains its declared-snapshot limits.

Context requires pause and does not itself advance frames or settle layout. Property-list hooks and property getters can execute trusted project code, as with `get`. Metadata describes types and read-only flags; a setter may still reject a particular value. Protected property policy remains unchanged.

Responses identify `scope: "isolated_runtime"`, `saved_to_source: false`, the opened `source_snapshot_sha256` and `source_freshness: "not_rechecked"`. This is the private runtime copy, not a live GUI or a newly scanned source project. Reopen to consume later saved source changes. Export and resource publication explicitly save desired changes; inspecting or editing runtime objects does not save source files.

## Resource publication

`export_resource` takes `handle` and optional `format` (`res`, default, or `tres`); `export_scene` exports the current graph as `.tscn`. Exports are deep-copied, saved, assigned a new UID and reloaded by Godot. Output is limited to 2 MiB and includes content, encoding and hash. Pass that content to [resource publication](resources.md) to validate and publish into a real project. Existing-file UID preservation and concurrency guards belong to that publication operation. Session exports alone do not write the source project.

Run `agent/tools/verify_scene_values.py`, `agent/tools/verify_controlled_loop.py` and `agent/tools/verify_scene_sessions.py` with the repository Python; `--editor` selects a candidate full editor. These use disposable generic scenes with real 2D/3D rigid bodies, script fields, input, resources and rendered pixels. Results are local measurements, not platform-wide performance guarantees.
