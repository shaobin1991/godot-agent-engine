# MCP setup

Prebuilt runtime installation is described in the [release guide](release.md). The pinned upstream package remains 0.1.1; package overrides select SDK 1.32.2 and Zod 4.6.7. Both the npm lockfile and real integration checks must be updated when changing these overrides.

English | [简体中文](mcp.zh.md)

Use [Coding-Solo/godot-mcp](https://github.com/Coding-Solo/godot-mcp) for general project operations. The exact published version is declared in [package.json](../mcp/package.json), with transitive dependencies and integrity hashes in [package-lock.json](../mcp/package-lock.json). The upstream server is installed as a dependency; its implementation is not copied into the engine module.

## Install and configure

Install Node.js 20 or later with npm (required by the locked dependency tree), build the matching editor using [Build and usage](../README.md), and run from the repository root:

```powershell
npm ci --prefix agent/mcp --ignore-scripts
.venv\Scripts\python.exe agent/tools/build_editor.py
.venv\Scripts\python.exe agent/tools/verify_external_mcp.py
```

Copy the entries in [servers.example.json](../mcp/servers.example.json) into your MCP client's configuration and replace every `C:/path/to/godot-agent-engine` prefix with the absolute repository path. Restart or reload the client as required by that client. This repository does not automatically modify global client configuration.

The `godot` entry launches the pinned upstream server with Node. `GODOT_PATH` selects our matching editor executable. The pure native service executable is not a replacement: upstream project tools run GDScript operations and need the editor build.

The sample configuration and integration check use the full `.agent_editor.exe` build. General project operations use this editor by default. Preview import and rendering also select the full editor, preserving the same version and asset/physics modules. Existing client configurations must update `GODOT_PATH` and reload the server to change editors.

For manual server startup, set `GODOT_PATH` to the editor's absolute path, then run:

```powershell
npm start --prefix agent/mcp
```

MCP uses STDIO; interactive startup alone does not issue tool calls. `verify_external_mcp.py` provides a real MCP client for the integration check.

## Server responsibilities

| Server entry | Responsibility |
|---|---|
| `godot` | Upstream project tools, including `get_project_info`, `create_scene`, `add_node`, and `save_scene` |
| `godot-agent-runtime` | Complementary real-scene sessions, controlled execution/capture, resource validation/publication, jobs, previews and tracing; 15 tools by default |

The extension uses the Python MCP SDK and owns its session/job/preview workers. Normal startup does not start the separate diagnostic service. Upstream project tools launch their own editor/runtime processes. The two servers do not share live object handles or a scene model. A preview is a snapshot until explicitly refreshed; a session must be reopened to consume later saved source changes.

## Default and diagnostic tools

The default profile exposes 15 tools: `engine_session_open/call/control`, `project_preview/close/status/refresh`, `engine_publish_resource`, `engine_resource_transaction/recover/batch`, `engine_job_submit/control/result`, and `engine_trace_events`. General creation and editing stay in upstream MCP.

For the old fixture, detached-object, version and fixed-UI regression tools, explicitly launch `agent/tools/mcp_server.py --diagnostics`. This adds nine tools: `engine_version`, `engine_objects`, `fixture_state`, `fixture_set`, `snapshot_create/restore/release`, `apply_change`, and `ui_preview`. Only this profile starts the separate native service. The sample client configuration does not enable it. Session-level snapshots and rollback remain available through `engine_session_call` in the default profile.

A real-project workflow is: upstream saves an edit, the extension opens that saved scene in an isolated session, runs input/steps, checks selected state and captures PNG, then restores declared state if needed. `release_smoke.py` exercises both servers on the same scene and verifies that an upstream-added node reaches the session. It returns selected properties and image data instead of the whole scene graph. Engine-internal necessity remains a separate question from this tool integration.

The upstream server writes to the project path supplied in tool arguments. Configure and use it as a trusted local editing tool. It does not inherit the native adapter's preview-copy isolation or object policy.

The native adapter exposes `engine_publish_resource` for single-file `.tscn`/`.tres` publication, and `engine_resource_transaction` / `engine_resource_recover` for validated resource sets including binary `.res`, import dependencies, recovery and PCK packaging. See [Resource publication](resources.md) for inputs, writer coordination and limits.

## Verification and updates

`verify_external_mcp.py` initializes the upstream server through the MCP SDK, checks tool discovery and the custom editor version, inspects a temporary project, creates 2D/3D scenes, adds nodes with properties, and saves a copy. The scenes are then reloaded by the engine to verify their contents, including a 3D rigid body. A missing project must be rejected. Temporary project files and reports stay under ignored `agent/artifacts/`.

This checks the exercised project workflow. It does not establish compatibility for all upstream tools, GUI editor automation, or every Godot project. Native extension tests remain in `verify_mcp.py` and the other [verification scripts](validation.md).

To upgrade the dependency, change the exact version, regenerate the lock file with npm, and rerun the integration check before using the new version. Keep `node_modules` out of Git. The upstream server and installed dependencies retain their own license notices.

## Correlated editing and feedback

Use upstream tools to edit an explicit trusted project, then call `project_preview_status` and `project_preview_refresh` on the native adapter. An existing preview remains a snapshot until refresh succeeds. Failed imports or scene validation retain the last published copy. Refresh imports with a private editor binary/settings directory and private application data, cache and temporary directories; it does not share the running user's editor profile. This costs an executable copy per import and is not a sandbox for untrusted scripts.

Native tools accept an optional `trace_id` (1-64 ASCII letters, digits, `_` or `-`). Reuse it across a workflow. `engine_trace_events` returns phase, request, native-call and timing metadata, without arguments, resource text or image payloads. Forward `next_cursor` to paginate. The 512-event journal is process-local; overwritten or foreign cursors fail explicitly. Tracing does not change tool results. Upstream MCP calls remain a separate server and do not inherit this correlation automatically.

`verify_project_workflow.py` exercises upstream scene editing and save, stale preview detection, refresh with changed pixels, conflicting publication, failed import retention and recovery. It verifies offline project operations, not attachment to an existing GUI editor. `verify_tracing.py` checks correlation, cursor bounds, privacy and a responsive engine query during actual resource validation.

The same native adapter provides `engine_job_submit`, `engine_job_control` and `engine_job_result` for real imports, resource transactions and captures. `engine_resource_batch` collects member drafts and explicitly flushes them through one combined transaction. See [Engine jobs](jobs.md) for dependency ordering, cancellation, process ownership and measurements.

## Real scene sessions

The same native MCP adapter provides `engine_session_open`, `engine_session_call` and `engine_session_control`. See [Real scene sessions](sessions.md) for object/resource lifetimes, export, exact physics stepping, declared rollback, 2D/3D capture and verification commands. Sessions use private profiles, project copies and owned process trees; snapshots exclude VM stacks, contact/solver caches, GPU and external state.
