# Engine jobs

English | [简体中文](jobs.zh.md)

The native MCP adapter schedules actual editor imports, resource-set transactions and scene captures. It uses two independent engine workers, at most eight queued jobs and 32 retained records. The original native diagnostic task API remains separate. No additional MCP server is required.

## Calls

`engine_job_submit` accepts:

| Argument | Meaning |
|---|---|
| `kind` | `project_import`, `scene_preview` or `resource_transaction` |
| `project_path` | Existing trusted local project containing `project.godot` |
| `after` | Up to eight retained job IDs that must complete successfully first |
| `timeout_seconds` | Integer 1–600, including queue time; default 120 |
| `scene`, `width`, `height` | Preview scene and dimensions; defaults to configured scene, 320×180 |
| `changes`, `package` | Resource transaction inputs; see [Resource publication](resources.md) |

The result contains `job_id`. Use `engine_job_control(operation="list")` to recover retained IDs and inspect queue limits, or `engine_job_control(operation="status", job_id=...)` to read state, current phase, queue/run/total time, active engine PIDs and measured root-process CPU/peak working set. Phases describe real work; they are not estimates of percent completion. Resource and import outputs include source/editor hashes or resource validation data; imported file hashes live in a local manifest with its own digest, keeping retained records compact. `engine_job_result(job_id)` returns the completed result and, for a preview, its actual PNG as MCP image content.

For example, submit a `resource_transaction` that creates `res://level.tscn`, then submit `scene_preview` with that scene and `after: [<resource-job-id>]`. The preview cannot start before publication succeeds. A failed, canceled or expired dependency produces `dependency_failed` without running its dependent workload. IDs belong to one adapter process; unknown, released and foreign IDs fail explicitly.

## Isolation and parallelism

Import-result manifests scan only the private candidate's `.godot/imported/` subtree. They retain project-relative paths, content hashes, cancellation and project-root boundary checks. Full source revision checks still run before copying and before returning the job result; producing this output manifest does not rehash unrelated source files.

Imports and previews of the same resolved project run concurrently in private copies. Resource transactions with disjoint canonical write paths can also prepare, import and validate concurrently. The adapter derives the write paths from `changes`; callers cannot weaken these reservations. Status reports `access` and `writes` (null means whole-project access). Intersecting writes queue; imports/previews conservatively reserve a whole-project read and exclude writes. Ready conflicting jobs cannot be overtaken, while unrelated jobs can proceed. Use `after` when a task must observe another task's result.

Resource publication acquires the project lease and checks the full source revision, including dependencies and scripts. If another task changed that revision, the transaction releases its candidate and revalidates on a fresh copy, up to three attempts within its original deadline. A changed destination still fails its expected-hash check; it is never silently overwritten. The response reports `validation_attempts` and the final attempt's `logs` directory. This conservative optimistic check avoids assuming that declared dependencies cover arbitrary script reads. Repeated concurrent edits may exhaust retries; retry from current source. Preparation/validation run in parallel; the final publication is exclusive.

A short project lease protects each source copy and final source check; it is released during private import/render work. Copy/check lease acquisition waits up to 30 seconds and honors job cancellation/deadlines; existing synchronous writers still fail on contention. Source changes during execution reject the result. GUI writers do not participate in the lease, so it cannot prevent their edits.

Each job copies the selected full editor into a private portable profile and isolates application data, cache and temporary files. Imports and rendering use private project copies. Source caches and saves are not updated. Preview jobs use the native offscreen policy and a supported Windows OpenGL driver; resource jobs use the engine's normal main-thread loaders in a separate process. Trusted scripts and native extensions may execute. These copies are not a code sandbox.

Windows Job Objects own each engine process and its descendants. The initial process starts suspended, joins its job, then resumes. Completion, cancellation, timeout or adapter shutdown terminate remaining owned descendants. The adapter never kills processes by executable name. Engine input/output uses temporary files so pipe writes cannot block cancellation; output is limited to 8 MiB per process.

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
