# Build and usage

For the prebuilt Windows runtime package, see [developer-preview setup](docs/release.md). Source-build instructions follow below.

English | [简体中文](README.zh.md)

See the [root README](../README.md) for capabilities and [baseline.json](baseline.json) for the upstream version and commit. Run all commands below from the repository root.

## Requirements and build

The full Editor/package profile below requires Windows x64, the Visual Studio 2022 C++ toolchain, and Windows SDK. The native diagnostic service builder selects the local desktop toolchain; see [platform status](docs/platforms.md). Use a dedicated virtual environment for Python tools:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r agent/requirements-agent-lock.txt
npm ci --prefix agent/mcp --ignore-scripts
.venv\Scripts\python.exe agent/tools/build_editor.py
```

The default MCP profile uses the full editor and does not require the separate diagnostic service. To build that service for legacy RPC/fixture regressions or `--diagnostics`:

```powershell
.venv\Scripts\python.exe agent/tools/build_native.py --bootstrap-bindings
.venv\Scripts\python.exe agent/tools/generate_bindings.py --from-runtime
.venv\Scripts\python.exe agent/tools/build_native.py
```

The first build exports ClassDB metadata from the target engine, generates allowlisted wrappers, and then rebuilds. Generate signatures from the engine version you are actually using.

## Verification and MCP

The native regression commands below require the optional service build. For the normal two-server workflow, run `agent/tools/release_smoke.py` after building the editor and installing Node dependencies.

```powershell
.venv\Scripts\python.exe agent/tools/verify_native.py
.venv\Scripts\python.exe agent/tools/verify_event_loop.py
.venv\Scripts\python.exe agent/tools/verify_tasks.py
.venv\Scripts\python.exe agent/tools/verify_stdio.py
.venv\Scripts\python.exe agent/tools/verify_websocket.py
.venv\Scripts\python.exe agent/tools/verify_bindings.py
.venv\Scripts\python.exe agent/tools/verify_objects.py
.venv\Scripts\python.exe agent/tools/verify_snapshots.py
.venv\Scripts\python.exe agent/tools/verify_mcp.py
```

General project operations use the pinned Coding-Solo/godot-mcp dependency. See [MCP setup](docs/mcp.md) for installation, client configuration, and the integration check. Native extensions use `agent/tools/mcp_server.py`, launched with the repository virtual environment's Python over STDIO. This thin adapter owns its native subprocess and shuts it down on exit.

For manual TCP calls, start the service in one terminal:

```powershell
.venv\Scripts\python.exe agent/tools/runtime_projects.py
bin\godot.windows.template_debug.x86_64.agent.console.exe --headless --path agent/artifacts/runtime/native --main-loop AgentMainLoop -- --transport tcp --port 9876
```

Query it and shut it down cleanly from another terminal:

```powershell
.venv\Scripts\python.exe agent/tools/rpc_client.py --method engine.info
.venv\Scripts\python.exe agent/tools/rpc_client.py --method object.describe
.venv\Scripts\python.exe agent/tools/rpc_client.py --method godot.class_exists --params-file agent/examples/godot-class.json
.venv\Scripts\python.exe agent/tools/rpc_client.py --method godot.format_unix_time --params-file agent/examples/godot-epoch.json
.venv\Scripts\python.exe agent/tools/rpc_client.py --method server.shutdown
```

Build the full Editor for both preview import and rendering:

```powershell
.venv\Scripts\python.exe agent/tools/build_editor.py
.venv\Scripts\python.exe agent/tools/verify_import.py
.venv\Scripts\python.exe agent/tools/verify_visual.py
.venv\Scripts\python.exe agent/tools/verify_visual_cases.py
```

Executables use fixed paths under the repository's `bin/`: `.agent.exe` for the native service and `.agent_editor.exe` for project tools and previews. Logic checks support headless operation; real image capture requires a supported Windows OpenGL driver.

## Game development editor

```powershell
.venv\Scripts\python.exe agent/tools/build_editor.py
```

This separate profile enables the default modules, 3D and real 2D/3D physics, with Agent support. It builds `bin/godot.windows.editor.x86_64.agent_editor.exe` and its console launcher. Direct3D 12, ANGLE and AccessKit are disabled in this profile to avoid optional SDK dependencies; Vulkan and OpenGL remain enabled. This is the regular native editor, not the .NET editor.

The build command verifies editor import, scene save/reload, gravity and floor collisions in both dimensions, and Agent STDIO startup/shutdown before packaging. The ZIP under `agent/artifacts/editor/` includes both executables, licenses, hashes, build options and verification results. Temporary verification projects stay under ignored artifacts. Game export templates are separate and are not included in this editor package.

Routine build verification runs headlessly. The optional `verify_editor.py --graphical` startup check requires a Windows graphical session and runs only when explicitly selected.

Use `agent/tools/verify_editor.py` to repeat the checks without rebuilding. Preview import and rendering use the full `.agent_editor` build. `build_visual.py` remains an optional reduced build profile for maintainer diagnostics.

Maintainers can use [Build-profile checks](docs/capabilities.md) for regression diagnosis. Normal MCP use selects the complete editor from the sample configuration; no separate manual preflight is required.

For validated single-file project resource edits, see [Resource publication](docs/resources.md).

## Owned objects

The native `object.*` API remains a detached-object diagnostic, not a default project-editing tool. Its MCP wrapper `engine_objects` requires `mcp_server.py --diagnostics`; use upstream MCP for general edits and `engine_session_call` for real-scene state. See [Owned objects](docs/objects.md) and [MCP profiles](docs/mcp.md).

## Background tasks and off-screen rendering

The RPC methods `tasks.submit`, `tasks.get`, `tasks.stats`, `tasks.cancel`, and `tasks.release` manage asynchronous diagnostic tasks. Use `agent/examples/tasks-delay.json` with `tasks.submit` and the returned task ID with the lifecycle methods. The worker runs concurrently with client queries; it executes queued diagnostic tasks one at a time, with eight pending slots and 32 retained records. Release completed task records to reclaim capacity.

Preview workers render into viewport textures on demand and return PNG data through pipes. They disable automatic rendering and enable the native Agent offscreen window policy before process startup. A Windows OpenGL driver is still required.

## Project scene previews

The default preview source is a minimal scene generated under the ignored `agent/artifacts/verification/preview/` directory. Worker project configurations are also generated under `agent/artifacts/runtime/`; clients prepare them automatically. No external application is required. Prepare and verify isolated scene previews:

```powershell
.venv\Scripts\python.exe agent/tools/prepare_project_preview.py --import-with-editor
.venv\Scripts\python.exe agent/tools/verify_project_preview.py
.venv\Scripts\python.exe agent/tools/verify_preview_workflow.py
```

MCP clients first call `project_preview_refresh`, then `project_preview` with a `res://` scene path and integer dimensions (width 64..1920, height 64..1080). Use `project_preview_status` for freshness and `project_preview_close` to release the worker. Captures are static: trusted scene initialization runs, then scene processing is disabled.

To preview another trusted project, configure the ignored `agent/local.json`:

```json
{"preview_project": "C:/path/to/YourProject", "preview_scene": "res://scenes/main.tscn"}
```

Relative project paths resolve from the engine repository root. `GODOT_AGENT_CONFIG` can select a different local JSON configuration. Refresh after changing the configured source or default scene. Preview regression scripts generate their own scene and select a separate verification workspace, so they do not take the active project preview lease or depend on local application assets. Optional `preview_workspace` selects a separate directory under `agent/artifacts/` using a lowercase name (letters, digits, underscores and hyphens; up to 64 characters).

The matching editor imports a candidate copy using `--import`; exit status, errors, interrupted scans, and scene rendering are checked before publication. A project without textures is valid. Failed refreshes preserve the previous published copy. Runtime caches live in a disposable copy. Original project files, import caches, and saves are not the intended write targets; project scripts remain trusted code rather than sandboxed code.

Keep `agent/artifacts/`, `.venv/`, `bin/`, and import caches out of Git. See [Architecture](docs/architecture.md) for call paths and component responsibilities, and [Validation](docs/validation.md) for check coverage.

This independently maintained project is based on Godot and is not affiliated with the Godot Foundation. Upstream licenses and copyright notices are preserved. See [LICENSE](LICENSE) for the original agent layer license.


## Hidden Windows rendering

Preview workers use the matching full Editor, with `GODOT_AGENT_OFFSCREEN=1` set before startup. The opt-in native policy prevents engine-owned windows from becoming visible or activating, including startup; offscreen-position arguments are no longer used. A supported Windows OpenGL driver is required. Old binaries lacking `OS.has_feature("agent_offscreen")` are rejected by a headless probe before any renderer starts. Run `python agent/tools/verify_offscreen.py` to monitor window creation/show/focus events from a suspended startup and verify real PNG pixels through shutdown. This does not sandbox trusted project scripts or external applications.

## Real scene sessions

The same native MCP adapter provides `engine_session_open`, `engine_session_call` and `engine_session_control`. See [Real scene sessions](docs/sessions.md) for object/resource lifetimes, export, exact physics stepping, declared rollback, 2D/3D capture and verification commands. Sessions use private profiles, project copies and owned process trees; snapshots exclude VM stacks, contact/solver caches, GPU and external state.

Use the session's `inspect_layout` operation for bounded UI geometry summaries before requesting images. It reports viewport overflow, ancestor rectangular clipping and visibility filters without drawing, advancing frames or flushing deferred work. Layout settlement and final pixel visibility are not certified; see the session guide for supported geometry and limits.

`context` provides typed development data and related layout for explicit targets. Use its session versions to guard `apply`, then export/publish when edits should reach source. `observe` combines ordered steps and selected samples, optionally returning an image. `capture` and `observe.image` accept an explicit root-image pixel region or a root Control target; full images remain available. These operations complement existing editing tools without adding another service.

Saved-source context jobs can read multiple scenes with one shared import and source version. Invalid target paths, duplicate targets and malformed field/relative selections are rejected before copying or importing the project; see [engine jobs](docs/jobs.md).

Offscreen scene sessions and preview jobs accept explicitly sized viewports up to 4096 per axis within an 8,388,608-pixel budget, including 3840x1280 panoramas. Defaults stay small; see [sessions](docs/sessions.md) for image-size and resource limits.

Controlled pointer replay includes bounded four-direction wheel gestures and scroll factors, delivered on the next controlled frame without leaving wheel buttons held; see [scene sessions](docs/sessions.md).

### Private worker directory

Set `GODOT_AGENT_WORKER_ROOT` before starting the client to an absolute, canonical path to a dedicated empty directory (or one initialized by this service). Workers place their private editor copy, self-contained editor settings, user data, caches and temporary files there. The default remains `agent/artifacts/engine-workers`. Nonempty unmarked directories and redirected paths are rejected. The root ownership marker remains after workers close; cleanup removes only the individual worker carrying its matching ownership token, never the configured root or neighboring directories. This protects against accidental cleanup, not hostile processes with the same filesystem permissions.

This setting does not relocate job results, resource transaction stores, generated runtime projects or preview outputs. It alone does not make the entire engine installation read-only. Keep using their documented output configuration and writable artifact directory.

### External runtime artifacts

Set `GODOT_AGENT_ARTIFACT_ROOT` before launching the adapter to a dedicated, empty absolute directory outside the engine installation. Generated service/preview configurations, worker copies, session/job outputs, preview snapshots/logs and resource transaction journals use this directory. It must be canonical, without redirected ancestors; nonempty unmarked directories and installation overlap are rejected. The default remains `agent/artifacts`. `GODOT_AGENT_WORKER_ROOT`, if set, separately overrides the worker-copy subdirectory.

For a frozen installation, also set `PYTHONDONTWRITEBYTECODE=1` to avoid Python bytecode writes. Source projects remain writable when publishing intentional edits. This is runtime storage configuration; compiler outputs, build manifests, packaging and the complete development test suite keep their installation/build paths. It does not sandbox trusted project scripts.

Changing roots does not move old snapshots or journals. Keep the same artifact and worker roots while transactions need recovery. Recovery refuses to delete a worker with missing or mismatched ownership; older journals without a worker token retain that workspace for manual inspection after resource rollback. Never delete recovery evidence to switch configurations.

## Host platform backends

Shared runtime workflows select host adapters for file leases, private directories, executable lookup and owned processes. Full scene-session support remains Windows. Linux native diagnostic transports are built and tested in WSL; Linux/macOS trusted-project worker ownership and no-show rendering remain pending. See [host platform status](docs/platforms.md) for implementation and verification boundaries.
