# Snapshots and replay

English | [简体中文](snapshots.zh.md)

[Documentation](README.md)

Use a snapshot to try two input sequences from the same scene state. For a failed property edit, see the narrower recovery option below.

## Compare two runs

1. Open [a session](sessions.md). Step any pending pointer events and release the buttons.
2. Call `snapshot_create` and save its `snapshot_id`. Declare any non-storage fields you plan to compare.
3. Send input and use [observe](visual.md) to advance a fixed number of steps and capture the result.
4. Call `snapshot_restore` with the saved ID. Check `logical_tick` and look up handles again.
5. Repeat with the second input and the same step count. Compare the selected properties and images. Call `snapshot_release` when done.

## Declared snapshots and rollback

`snapshot_create` accepts optional `properties: [{"handle":"...","properties":["runtime_counter"]}]` (32 targets, 32 names each). Stored node properties are captured automatically; explicitly declare non-storage script fields and resource fields needed by the experiment. Snapshots support at most 512 InputMap actions. Up to eight snapshots capture a graph of at most 512 nodes, 256 resources and a bounded 32 MiB file/estimated resource graph. Node references are remapped within the captured root; mutable resource aliases are preserved through one Godot deep-duplication operation. Script references retain their original project paths.

`snapshot_restore` takes `snapshot_id`. It checks the snapshot hash, reconstructs the graph, applies stored/declared fields, processing flags, groups, original node ownership, shared resources, held/queued action input and rebased press/release frame markers, logical tick and rigid-body transforms, linear/angular velocities and sleep state. Original `_ready()` and `_enter_tree()` callbacks are not replayed on the reconstructed graph. Constructors and property setters may run. Constructors or setters that change the recorded node paths, classes or count reject restoration. A failed reconstruction retains the old root. Successful restoration increments the generation and invalidates every previous node/resource handle; rediscover objects by path. Native physics frame counters remain monotonic; `logical_tick` rewinds. `snapshot_release` removes the retained snapshot.

This is declared scene-state rollback. It excludes script stacks/coroutines, arbitrary deferred queues, autoloads and objects outside the root, contact/solver caches, global resource-cache identities, GPU state, external files, network activity and threads. It cannot undo arbitrary setter side effects. Physical device state and original input-event object IDs are excluded. Action caches restore directly under the Input lock, avoiding synthetic press/release edges; native frame markers rebase to the current monotonically increasing counters. Contact-heavy or custom solver replay may differ; choose explicit state and physics tolerances for the experiment. Capture flushes pending deferred initialization first, which may invoke project callbacks. Snapshot/export calls reject changed runtime project code; reopen after code changes.

`apply` takes 1–8 `changes` with `handle`, `property`, `value`. It validates types, captures a temporary declared snapshot, applies changes and restores that snapshot if a setter rejects a value. Inspect both `applied` and `rolled_back`; failed rollback is reported explicitly. Rollback changes handle generation as above.

## Explicit property-only edit recovery

`apply` retains `rollback_scope: "scene"` by default, including existing snapshot/handle-generation behavior. Explicit `rollback_scope: "properties"` captures only the 1–8 selected object/property pairs, avoiding a whole-scene snapshot when unrelated materials or opaque state cannot be serialized. Pairs must be distinct, and optional expected generation/revision guards still run before mutation.

The property scope copies container/packed-array values while retaining resource/node reference identity. It validates all inputs before writing, verifies all selected desired values after all setters, and on failure restores selected values in reverse order before checking the full selected set again. Surviving handles remain usable. Failure increments the revision, even when selected values were restored. Inspect `applied`, `rolled_back`, `rollback_scope`, `error` and `restore_error`; a freed target or a setter refusing restoration reports `rolled_back: false`. Reopen or explicitly recover the experiment after such a failure.

This scope does not restore unselected fields, referenced-resource internals, node topology, input, physics or arbitrary getter/setter effects. Project code may execute on reads/writes. It does not silently replace the scene snapshot contract, and no automatic weaker fallback occurs. Publication/export remain explicit. Use declared scene snapshots when their wider scope is required and supported.
