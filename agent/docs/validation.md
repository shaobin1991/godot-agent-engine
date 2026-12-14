# Validation

`verify_unified_mcp.py` compares tool schemas against upstream and runtime baselines for 17 project, 32 combined and 41 diagnostic tools. It checks editing and execution on one connection. Counts of 15 and 24 below refer to the runtime subset.

`verify_mcp.py` checks the 15-tool default profile with diagnostic-service startup forbidden, rejects all nine legacy tools there, then separately tests the opt-in 24-tool diagnostic profile. Fixed-UI, fixture benchmark and native-query tracing regressions explicitly select diagnostics. `release_smoke.py` edits and saves one scene through upstream MCP, opens that result through the default extension, and checks real-scene input, captures and setter-failure rollback without fixture tools.

`verify_release.py` runs the release regression gates serially, first testing native no-show behavior on an inactive desktop. `verify_unified_mcp.py --install` works in the extracted runtime package and checks project edits, controlled input/stepping, PNG changes and rollback through real MCP clients. Packaging requires passing gates for current inputs. Clean-directory, second-machine and model-host acceptance are separate; see [release guide](release.md).

English | [简体中文](validation.zh.md)

Run checks from the repository root. See [Build and usage](../README.md) for builds and dependencies, and [baseline.json](../baseline.json) for the source baseline.

## Background execution

`verify_release_tools.py` validates Codex TOML paths/environment/Unicode, preserves authored examples, refuses unowned directories, and checks diagnostic privacy, redaction, size/count limits and no-overwrite behavior. The [real-project workflow](real-project.md) covers integration beyond fixtures; project-specific scripts and results stay outside this repository.

Prefer off-screen viewport capture for image checks and `--headless` for logic checks. Routine verification must not display editor/game windows or take focus. Confirm that initialization, capture and shutdown remain non-displaying; positioning an OpenGL window outside the desktop is not proof of flash-free startup. Until that property is verified, keep image checks pending and continue independent headless checks.

Inspect invoked helpers and build scripts before running them. `verify_editor.py` defaults to headless startup, import, physics and Agent checks; `build_editor.py` inherits that default. The optional `python agent/tools/verify_editor.py --graphical` startup check is separate and runs only when requested. Headless exit success or a blank image cannot substitute for rendered-pixel evidence.

`verify_offscreen.py` installs a process-filtered Windows event hook before resuming the renderer primary thread, observes native create/show/focus events through shutdown, polls visibility, and independently checks PNG pixels. Preview workers use the opt-in native offscreen policy; a supported Windows graphics driver is still required. Run the first candidate check on an inactive desktop until its no-show behavior is established.

## Check coverage

| Area | Entry points | Coverage |
|---|---|---|
| Capability preflight | `verify_engine_preflight.py` | Native service and full editor class/physics differences, optional reduced profile when built, invalid requirements and missing versus unverified templates |
| Standard editor | `verify_editor.py` | Import and texture output, scene save/reload, actual 2D/3D gravity and floor collisions, Agent STDIO startup/shutdown |
| Generated projects | `verify_runtime_projects.py` | Configuration preparation, repeatability, preservation of existing settings, isolated preview workspace and invalid workspace rejection |
| Native service | `verify_native.py`, `verify_event_loop.py`, `verify_tasks.py` | Protocol boundaries, lifecycle, event wakeups, ordinary frame execution, task queues, and cancellation |
| Transport consistency | `verify_stdio.py`, `verify_websocket.py` | STDIO/TCP/WebSocket responses, disconnection, shutdown, and errors |
| Bindings | `verify_bindings.py` | Actual signatures, allowlist, types, default arguments, and generated output consistency |
| Upstream MCP integration | `verify_external_mcp.py` | SDK discovery, custom editor selection, scene creation/edit/save/reload, and missing project rejection |
| Editing feedback and tracing | `verify_project_workflow.py`, `verify_tracing.py` | Upstream edit/save, actual changed pixels after refresh, failure retention, correlation/cursors, private import workspace and concurrent query responsiveness |
| Resource sets | `verify_resource_transaction.py`, `verify_resource_batch.py` | Real save/reload, binary UID preservation, same-batch/import dependencies, independently loaded PCK, conflicts, rollback and actual publisher-process interruption recovery |
| Real engine jobs | `verify_engine_jobs.py`, `verify_resource_parallel.py`, `verify_resource_batches.py` | Same-project parallel imports and resource edits, source revalidation, explicit draft flush, generation isolation, conflicting-write exclusion, peer cancellation, dependency publication/rendering, bounded records, canceled/expired jobs, owned descendants, source preservation, native no-show events and local measurements |
| Owned objects | `verify_objects.py` | Three transports, strict property codecs, graph invariants, stale/foreign handles, object limit recovery, and shutdown cleanup |
| Snapshots and MCP | `verify_snapshots.py`, `verify_mcp.py` | Experiment state restoration, tool discovery, strict arguments, and rollback after compound operation failures |
| Images | `verify_visual.py`, `verify_visual_cases.py` | PNG/MCP data consistency, repeated state, pixel checks, and invalid input |
| Import | `verify_import.py` | First and unchanged imports, texture outputs, clean exit, and corrupt resource diagnostics |
| GUI import preparation | `verify_gui_imports.py` | Default/feature-overridden fonts, quoted and unquoted override keys, jobs/transactions/sessions/preview refresh, restored configuration, missing-font rejection, prior snapshot retention and offscreen lifecycle |
| Private file copies | `verify_file_copy.py` | Contents/metadata, independent destinations, long Unicode paths, missing-source errors, cancellation and partial-copy cleanup |
| Native documentation reuse | `verify_editor_docs.py` | Binary-hash keys, bounded immutable snapshots, cold/seeded real imports, unchanged cache reuse, private settings/saves, mutation isolation and cleanup |
| Project snapshot scans | `verify_project_files.py` | Source/cache/import-output manifests, directory pruning, content changes, additions/deletions, cancellation and redirected-path boundaries |
| Project previews | `verify_project_preview.py`, `verify_preview_workflow.py` | Independent scenes, pixels/dimensions, source isolation, worker cleanup, freshness, and five refresh failure phases |

All scripts are in `agent/tools/`. Preview checks generate independent temporary projects under ignored artifacts and require no external application assets. Generated logs, reports, and images go into the ignored `agent/artifacts/` directory.

`benchmark_minimal.py` times small queries and MCP compound operations. Its results describe that machine and workload; they do not establish real resource import, rendering, or physics performance.

## Reports

Verification scripts write local reports to the ignored `agent/artifacts/` directory. Keep execution logs, image captures, and dated result summaries outside Git. Rerun relevant checks after changing source, build options, or resources.

Actual image checks require a graphical session. Static PNGs do not establish sustained frame performance, and two-node snapshots do not establish complete game rollback.

## Real scene sessions

`python agent/tools/verify_session_input.py` additionally checks cold default-font import, copied configuration restoration after an exception, native Button press/hold/release delivery, ordered held-button motion within a frame, explicit JSON button indices 1..3 with integer masks and clean release, bounded audio-playback retirement on close, pointer validation and snapshot boundaries, source preservation and no visible/focused windows. It uses the repository's existing font in an owned temporary project.

The same native MCP adapter provides `engine_session_open`, `engine_session_call` and `engine_session_control`. See [Real scene sessions](sessions.md) for object/resource lifetimes, export, exact physics stepping, declared rollback, 2D/3D capture and verification commands. Sessions use private profiles, project copies and owned process trees; snapshots exclude VM stacks, contact/solver caches, GPU and external state.

`python agent/tools/verify_scene_layout.py` exercises the default adapter without a diagnostic service: batched Control overflow/clipping, Camera2D/CanvasLayer transforms, rotated geometry and negative scale, local nested viewports, unsupported clips, paused reads without deferred callbacks, stale/invalid targets, bounded traversal/output and source isolation. The release gate includes this check. These generic scenes do not establish model-host acceptance, final pixel visibility or token savings.

Session, scheduler and parallel resource-job cleanup checks use a unique verification scope shared by direct workers and that check's MCP child. Crash recovery instead checks its journal-owned paths directly, preserving production path validation. They assert that the owned scope is empty, retaining it on failure, while leaving unrelated clients' directories untouched. Run `python agent/tools/verification_workers.py` to check this isolation independently.

`verify_transaction_candidate.py` checks retry input reuse, reconstruction after importer/validator writes, source mutations and code-change cache invalidation. `verify_resource_parallel.py` additionally retries packaged resources while retaining shared-dependency, conflict, cancellation and merged reload checks. `verify_development_workflow.py` exercises context-driven creation/edit/publication, stale-version rejection, exact ordered observations, pixel-equivalent region/target crops, headless rejection and errors after advancement. Both new checks are included in the release runner. Model-host and token acceptance remain separate.

`verify_authoring.py` checks saved-source inheritance/instance overrides, resource/type metadata without target instantiation (with an initialization positive control), source hashes and explicit publication, plus property-scoped failure/alias/packed-array restoration and unrecoverable setter/freed-target errors. It also confirms the default scene scope remains strict.

`verify_owned_directories.py` injects transient/permanent Windows sharing failures, checks eventual cleanup, refuses external parents and propagates unrelated errors. Authoring checks include autoload-reference compilation without constructing the singleton and a runtime initialization positive control.

`verify_saved_context_batch.py` compares separate and combined saved-scene reports/hashes, checks aggregate budgets, malformed/stale/missing selections and failure without partial results, then injects real importer/reader-side private-input rewrites and requires rejection while preserving original source files.
It also asserts that malformed single/batch selections fail before worker creation, exercises these failures through MCP with zero engine processes, and reads valid Unicode targets with null/default fields and boundary relative counts.

`python agent/tools/verify_large_capture.py` checks dimension/type/pixel-budget boundaries and a real 3840x1280 capture through MCP, including RGB-region pixels, unchanged physical/logical frames and source preservation.

The input check also exercises four-direction wheel press/release pairs and factors, native ScrollContainer movement, simultaneous held-button masks, pending-input snapshot rejection and the shared queue limit through MCP.

### Scene import reuse

`verify_session_reuse.py` compares fresh and reused opening times on one MCP connection. It checks frame 12 state and PNG hashes, reimport after a texture change, source isolation, cache bounds and cleanup. Local timings go to `session-reuse.json` in the artifact directory.


Run `python agent/tools/verify_query_replay.py` to check filtering, stale revisions, running/paused/stopped timers, frame sequences and identical APNG hashes after snapshot replay.

## Linux x64

Follow the [Linux guide](linux.md) to install or build the runtime. The package runs `setup_linux.py --verify` in a fresh directory before creating the archive. To check the actual archive, extract it elsewhere and repeat the same command.

- `verify_linux_workers.py --rendering` tests cleanup after owner disconnect, cancellation, timeout and detached descendants. Two concurrent OpenGL probes must use different displays.
- `verify_editor.py` tests normal editor startup, scene loading, imports and 2D/3D physics. `verify_native_platform.py` covers the diagnostic transports.
- `verify_unified_mcp.py --install` exercises project editing, input, frame stepping, image return and restore. `verify_query_replay.py` checks that queries and image captures leave the paused counter unchanged and that replay restores the timer and recording.
- `verify_runtime_jobs.py` publishes a scene, renders a dependent preview and cancels an active import.

Check PNG hashes within the same rendering environment. Different graphics drivers can round color channels differently. Across hosts, compare the geometry and sampled colors as well.
