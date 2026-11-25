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

Jobs for different project paths can run concurrently. Jobs for the same resolved project path serialize, even if they have different kinds. Use `after` for an explicit ordering requirement. Resource operations and copied-project reads also use the shared project lease, coordinating with synchronous Agent resource writers. GUI writers do not participate; source changes detected while preparing a copy reject that result.

Each job copies the selected full editor into a private portable profile and isolates application data, cache and temporary files. Imports and rendering use private project copies. Source caches and saves are not updated. Preview jobs use the native offscreen policy and a supported Windows OpenGL driver; resource jobs use the engine's normal main-thread loaders in a separate process. Trusted scripts and native extensions may execute. These copies are not a code sandbox.

Windows Job Objects own each engine process and its descendants. The initial process starts suspended, joins its job, then resumes. Completion, cancellation, timeout or adapter shutdown terminate remaining owned descendants. The adapter never kills processes by executable name. Engine input/output uses temporary files so pipe writes cannot block cancellation; output is limited to 8 MiB per process.

## Cancellation and lifecycle

`engine_job_control(operation="cancel", job_id=...)` requests cancellation. Queued jobs stop immediately. Source enumeration, hashing and copying check cancellation between files or 1 MiB chunks; native work checks it while waiting for the owned engine process. Filesystem system calls and cleanup remain cooperative. The job reaches a terminal state only after its normal worker cleanup completes.

Resource publication has a short commit fence. Cancellation/deadline expiry is checked before entering it; once entered, publication or rollback finishes as one protected operation. A late cancellation can therefore return `completed` with `cancel_requested` and `late_cancel`, rather than claiming that a published write was canceled. A completed operation that crosses its deadline reports `deadline_exceeded_after_commit`. Interrupted publication still uses [resource recovery](resources.md).

States are `queued`, `running`, `completed`, `failed`, `canceled`, `timed_out` and `dependency_failed`. Each capability probe, render and import stage also has its own process timeout (20, 45 and 120 seconds respectively). A job stops at the first applicable deadline. Cancel and wait before releasing an active job. `engine_job_control(operation="release", job_id=...)` frees a terminal record; wait for active dependents to finish before releasing their parents. Release retains output artifacts such as logs, images and verified resource packages; remove those local artifacts when no longer needed. A service restart loses job records. A hard service interruption can leave ignored diagnostic workspaces even though Windows closes the process-tree job handles.

## Verification and measurements

```powershell
.venv\Scripts\python.exe agent/tools/verify_engine_jobs.py
```

The check exercises scheduler bounds, stale dependencies, a late commit cancellation, actual engine parent/child shutdown, simultaneous imports producing textures, responsive queries, dependent resource publication/rendering, actual PNG pixels, failed dependencies, cancellation during engine work and timeouts. It checks source preservation and private-worker cleanup.

The ignored report includes nine tiny-fixture import samples, serial/parallel throughput, queue/run/total latency, observed overlapping engine PIDs, root-process CPU/memory, error count and first/warm captures from one persistent renderer. Imports use fresh private editor caches; warm capture samples reuse a renderer. P95 uses nearest rank, with sample counts retained. Small local samples are not a general project performance guarantee.
