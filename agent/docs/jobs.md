# Engine jobs

English | [简体中文](jobs.zh.md)

The native MCP adapter schedules actual editor imports, resource-set transactions and scene captures. It uses two independent engine workers, at most eight queued jobs and 32 retained records. The original native diagnostic task API remains separate. No additional MCP server is required.

## Calls

`engine_job_submit` accepts:

| Argument | Meaning |
|---|---|
| `kind` | `project_import`, `scene_preview`, `resource_transaction` or `saved_scene_context` |
| `project_path` | Existing trusted local project containing `project.godot` |
| `after` | Up to eight retained job IDs that must complete successfully first |
| `timeout_seconds` | Integer 1–600, including queue time; default 120 |
| `scene`, `width`, `height` | Preview scene and dimensions; defaults to configured scene, 320×180 |
| `context` | Saved-scene target/relative selection; required only for `saved_scene_context` |
| `changes`, `package` | Resource transaction inputs; see [Resource publication](resources.md) |

The result contains `job_id`. Use `engine_job_control(operation="list")` to recover retained IDs and inspect queue limits, or `engine_job_control(operation="status", job_id=...)` to read state, current phase, queue/run/total time, active engine PIDs and measured root-process CPU/peak working set. Phases describe real work; they are not estimates of percent completion. Resource and import outputs include source/editor hashes or resource validation data; imported file hashes live in a local manifest with its own digest, keeping retained records compact. `engine_job_result(job_id)` returns the completed result and, for a preview, its actual PNG as MCP image content.

For example, submit a `resource_transaction` that creates `res://level.tscn`, then submit `scene_preview` with that scene and `after: [<resource-job-id>]`. The preview cannot start before publication succeeds. A failed, canceled or expired dependency produces `dependency_failed` without running its dependent workload. IDs belong to one adapter process; unknown, released and foreign IDs fail explicitly.

## Isolation and parallelism

Import-result manifests scan only the private candidate's `.godot/imported/` subtree. They retain project-relative paths, content hashes, cancellation and project-root boundary checks. Full source revision checks still run before copying and before returning the job result; producing this output manifest does not rehash unrelated source files.

Imports and previews of the same resolved project run concurrently in private copies. Resource transactions with disjoint canonical write paths can also prepare, import and validate concurrently. The adapter derives the write paths from `changes`; callers cannot weaken these reservations. Status reports `access` and `writes` (null means whole-project access). Intersecting writes queue; imports/previews conservatively reserve a whole-project read and exclude writes. Ready conflicting jobs cannot be overtaken, while unrelated jobs can proceed. Use `after` when a task must observe another task's result.

Resource publication acquires the project lease and checks the full source revision, including dependencies and scripts. If another task changed that revision, the transaction synchronizes its private candidate to the new complete source snapshot and revalidates, up to three attempts within its original deadline. A changed destination still fails its expected-hash check; it is never silently overwritten. The response reports `validation_attempts` and the final attempt's `logs` directory. This conservative optimistic check avoids assuming that declared dependencies cover arbitrary script reads. Repeated concurrent edits may exhaust retries; retry from current source. Preparation/validation run in parallel; the final publication is exclusive.

A short project lease protects each source copy and final source check; it is released during private import/render work. Copy/check lease acquisition waits up to 30 seconds and honors job cancellation/deadlines; existing synchronous writers still fail on contention. Source changes during execution reject the result. GUI writers do not participate in the lease, so it cannot prevent their edits.

Each job copies the selected full editor into a private portable profile and isolates application data, cache and temporary files. Imports and rendering use private project copies. Source caches and saves are not updated. Preview jobs use OpenGL with a hidden Windows window or a private Linux Xvfb display; resource jobs use the engine's normal main-thread loaders in a separate process. Trusted scripts and native extensions may execute. These copies are not a code sandbox.

Linux runs each worker under a [dedicated supervisor](platforms.md) that reaps descendants on cancellation or disconnect. Windows Job Objects own each engine process and its descendants. The initial process starts suspended, joins its job, then resumes. Completion, cancellation, timeout or adapter shutdown terminate remaining owned descendants. The adapter never kills processes by executable name. Engine input/output uses temporary files so pipe writes cannot block cancellation; output is limited to 8 MiB per process.

## Explicit resource batches

Use `engine_resource_batch` to collect one round of Agent drafts before one combined import, validation and publication. Staging does not write source files or occupy scheduler workers. It is not a published success.

| Operation | Arguments and result |
|---|---|
| `begin` | `project_path`, optional `timeout_seconds` (1–600, default 120); captures the source revision and returns `batch_id` |
| `stage` | `batch_id`, `changes`, optional distinct `member_id`; members may submit concurrently, using the existing resource transaction change format |
| `flush` | `batch_id`, optional `after` and `package`; seals the drafts and returns one `job_id` for the existing scheduler/result tools |
| `status` / `list` | Inspect a batch or all retained batches, including members, revision, staged paths and dirty paths |
| `cancel` | Cancels an open batch or its entire sealed job; individual members cannot stop a shared validation process |
| `release` | Releases a terminal batch and its job after dependent jobs finish |

Begin a batch, stage the scene Agent's changes and resource Agent's changes, then flush when that declared group is ready. Both sets are present in the same private candidate before importing. A preview requiring this publication uses `engine_job_submit(..., after=[flush_job_id])`. Do not put a dependent on a member's draft: the flush job represents publication of the whole group.

There are eight retained batches and at most eight distinct resource destinations per batch. Duplicate members, overlapping destinations and invalid changes are rejected without changing existing drafts. The deadline includes draft collection, queueing and execution. An unflushed batch expires without starting workers. Create the batch after any prerequisite source writes: its captured source revision must still match when preparing the flush; a stale batch fails and must be recreated from current source. It never silently rebases drafts.

After sealing, new edits need a new batch. Completion clears only the completed batch's dirty paths; newer or separate drafts remain dirty. A failed batch retains draft metadata and payloads until release, publishes no unvalidated members, and uses the existing rollback/recovery during publication. Inspect errors through the flush job. Normal immediate resource jobs remain available. Drafts are process-local and lost on adapter restart.

Release a batch-owned job through `engine_resource_batch`, not `engine_job_control`. Cancellation after the commit fence follows the existing late-cancellation rules; stage/flush does not provide filesystem-wide atomic visibility to uncoordinated GUI readers. This implementation uses fresh workers and explicit flushes; it does not schedule automatic timed flushes or keep a persistent import worker.

## Cancellation and lifecycle

`engine_job_control(operation="cancel", job_id=...)` requests cancellation. Queued jobs stop immediately. Source enumeration checks between files; hashing and Python copies check per 1 MiB chunk, while native Windows copies check progress callbacks. Engine work checks cancellation while waiting for the owned process. Filesystem system calls and cleanup remain cooperative. The job reaches a terminal state only after its normal worker cleanup completes.

Resource publication has a short commit fence. Cancellation/deadline expiry is checked before entering it; once entered, publication or rollback finishes as one protected operation. A late cancellation can therefore return `completed` with `cancel_requested` and `late_cancel`, rather than claiming that a published write was canceled. A completed operation that crosses its deadline reports `deadline_exceeded_after_commit`. Interrupted publication still uses [resource recovery](resources.md).

States are `queued`, `running`, `completed`, `failed`, `canceled`, `timed_out` and `dependency_failed`. Each capability probe, render and import stage also has its own process timeout (20, 45 and 120 seconds respectively). A job stops at the first applicable deadline. Cancel and wait before releasing an active job. `engine_job_control(operation="release", job_id=...)` frees a terminal record; wait for active dependents to finish before releasing their parents. Release retains output artifacts such as logs, images and verified resource packages; remove those local artifacts when no longer needed. A service restart loses job records. A hard service interruption can leave ignored diagnostic workspaces even though Windows closes the process-tree job handles.

## Verification and measurements

```powershell
.venv\Scripts\python.exe agent/tools/verify_engine_jobs.py
```

The check exercises scheduler bounds, stale dependencies, a late commit cancellation, actual engine parent/child shutdown, same-project simultaneous imports producing textures, writer fairness, cancellation without stopping the same-project peer, responsive queries, dependent resource publication/rendering, actual PNG pixels, failed dependencies, cancellation during engine work and timeouts. It checks source preservation and private-worker cleanup.

The ignored report includes nine tiny-fixture import samples, serial/parallel throughput, queue/run/total latency, observed overlapping engine PIDs, root-process CPU/memory, error count and first/warm captures from one persistent renderer. Imports use fresh private editor caches; warm capture samples reuse a renderer. P95 uses nearest rank, with sample counts retained. Small local samples are not a general project performance guarantee.

## Saved scene development context

Submit `engine_job_submit(kind="saved_scene_context", project_path=..., scene="res://ui.tscn", context={"targets":[{"path":"Panel/Button","properties":["offset_left","offset_right","text"]}],"ancestors":1,"children":4})`, then use the existing job status/result tools. `context` is rejected for other job kinds. Same-project read reservations, cancellation, deadlines, private copies and final full-source checks are unchanged.

Targets select 1–8 canonical scene-relative paths (`.` selects the root), with up to 16 explicit property names. Omit properties for the first 16 sorted stored fields. Ancestors are 0–4 (default 1); children are 0–8 (default 0). Relatives/fields report truncation. SceneState merges base-scene and instance values before local overrides, with property `origin_scene`; scanning is limited to eight inheritance/instance levels, 4096 node records and 65536 stored properties. Placeholders remain identified without expansion. Replies are limited to 40000 bytes and 128 resource references.

The result's `context` identifies `scope: "saved_source"`, `source_content_sha256`, `scene_sha256` and `source_freshness: "verified_at_completion"`. Properties include stored values, type/hint/read-only metadata and resource descriptors tagged `SavedResource` with class/path; these are source references, not runtime handles. Missing stored values have `value_state: "default_not_materialized"`. Native defaults, script defaults, final container layout, getters and runtime transforms are not evaluated. Use runtime `context`/`inspect_layout` when actual resolved geometry is required.

The inspection worker uses a tree-free MainLoop and does not start runtime autoloads. The Agent editor provides `AgentResourceInfo.prepare_autoload_metadata()` to declare singleton names for script compilation without creating them; it rejects calls from a running SceneTree. Rebuild the editor when updating to this interface. The target PackedScene is not instantiated: scene `_init`/`_ready` do not run for this inspection. Trusted project code can still execute through editor import, plugins and resource loading; this is not a code sandbox. Source caches/files remain isolated, and a changed source revision rejects the result.

Use `scene_sha256` as the destination's `expected_sha256` for explicit resource publication. For a multi-file draft round, begin an existing resource batch first, query with `context.expected_source_sha256` set to the batch's `base_sha256`, stage drafts using destination hashes, and flush once ready. The saved context alone does not save or edit source. Later queries can use `expected_source_sha256` to reject a stale whole-source view.

For edits that form one publication round, prefer the existing explicit batch over independently publishing each resource: disjoint write paths permit overlap but do not prove independence from scripts/dependencies, so intervening publication can require full revalidation. Use independent jobs for work that must publish separately, and `after` for reads that require a completed publication. No timer or speculative batching is implied.

Owned worker/project/candidate directories use bounded cleanup retries for transient Windows access/sharing/directory-not-empty errors after process-tree shutdown. Canonical artifact containment is checked before cleanup. Persistent or unrelated errors remain failures; cleanup is not skipped to report cancellation success.

### Multiple saved scenes in one read

Both single-scene and batch requests validate target path syntax, duplicate targets, property-list shape/size and relative-count bounds before creating a worker or copying/importing the project. Invalid requests still finish as failed jobs. Node/property existence and scene contents remain engine-validated after import; preflight is not a substitute for those checks. Explicit `properties: null` retains default stored-field selection, and integer-valued numeric relative counts remain accepted.

Use `context={"scenes":[{"scene":"res://menu.tscn","targets":[{"path":".","properties":["script"]}]},{"scene":"res://hud.tscn","targets":[{"path":"Panel","properties":["offset_left"]}]}],"expected_source_sha256":"<optional whole-source hash>"}` with `kind="saved_scene_context"`. Leave the top-level `scene` argument at its default; each selection supplies its own scene. Targets/ancestors/children belong inside each selection and cannot be mixed with top-level single-scene options. Existing single-scene calls keep their result shape.

A batch accepts at most eight distinct scenes and eight total targets. It uses one source copy, one editor import and one tree-free inspection process, then returns `context.scenes` in request order. Each scene carries its own `scene_sha256`, selected stored values and origins, plus the shared `source_content_sha256`. Node/property scan counts, 128 resource references and the 40000-byte response limit apply to the whole batch. Any failed selection rejects the entire job; no partial successful context is returned. Combine targets within a scene instead of repeating that scene. Results are source reports, not cross-scene runtime handles or instantiated layout.

Saved-source jobs additionally verify original input bytes in the private candidate after import and after inspection. If a plugin/importer/resource loader changes an original scene, script, configuration or data file, the result is rejected rather than labeled as the saved source. Normal cache generation and native `.import`/`.uid` sidecars associated with an input are allowed; this does not bypass the final full original-source version check. Projects requiring source rewrites during preparation need an explicit source migration/publication before querying that new saved version. These checks detect mutations; they do not sandbox trusted project code or undo its external side effects.

Preview job dimensions use the same 64..4096 per-axis and 8,388,608 total-pixel limits as scene sessions; the default remains 320x180. Rendering an expanded viewport is distinct from cropping the returned image. The existing 8 MiB worker-output limit, including the encoded image and logs, still applies; noisy images may exceed it within the pixel budget.
