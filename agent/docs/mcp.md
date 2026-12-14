# Godot Agent MCP setup

English | [简体中文](mcp.zh.md)

One STDIO server provides project editing, sessions and image feedback. Node starts a private Python child and invokes engine tools over a pipe. Configure only `godot-agent` in the client.

## Install and configure

- For a runtime ZIP, run `setup-release.bat --verify` and select `mcp-servers.json` or the [Codex settings](codex.md) under `agent/artifacts/release/`. The server is included.
- From source, follow the [build guide](../README.md) for the sibling Godot Agent MCP 0.1.0 checkout and editor. Replace the absolute paths in the [example](../mcp/servers.example.json). For a different checkout location, set `GODOT_AGENT_MCP_DIR` for verification scripts.
- Disable previous editing and runtime entries and reload your client. Use trusted local projects only. Edits write directly to the selected project. Reopen a session to load subsequent saved changes.
- With only `GODOT_PATH`, the server offers 17 project tools. Setting `GODOT_AGENT_ROOT` requires the matching editor and Python environment. This gives 32 tools by default or 41 with diagnostics enabled.
- These counts include `list_project_files`, which works without launching the editor. The 0.1.0 package bundles the same 17 project tools: 32 tools by default, or 41 with diagnostics enabled.

## Runtime tools

The 15 runtime tools are `engine_session_open/call/control`, `project_preview/close/status/refresh`, `engine_publish_resource`, `engine_resource_transaction/recover/batch`, `engine_job_submit/control/result`, and `engine_trace_events`.

For the old fixture, detached-object, version and fixed-UI regression tools, explicitly launch `node build/index.js --diagnostics`. This adds nine tools: `engine_version`, `engine_objects`, `fixture_state`, `fixture_set`, `snapshot_create/restore/release`, `apply_change`, and `ui_preview`. Only this profile starts the separate native service. The sample client configuration does not enable it. Session-level snapshots and rollback remain available through `engine_session_call` in the default profile.

The native adapter exposes `engine_publish_resource` for single-file `.tscn`/`.tres` publication, and `engine_resource_transaction` / `engine_resource_recover` for validated resource sets including binary `.res`, import dependencies, recovery and PCK packaging. See [Resource publication](resources.md) for inputs, writer coordination and limits.

Run `.venv\Scripts\python.exe agent/tools/verify_unified_mcp.py` from the engine root to compare schemas with [Godot MCP](https://github.com/Coding-Solo/godot-mcp) and the runtime, then verify editing, input, capture and rollback over one connection. Full checks require the diagnostic build. Append `--install` for just the default workflow.


## Correlated editing and feedback

Use project tools to edit an explicit trusted project, then call `project_preview_status` and `project_preview_refresh` on the native adapter. An existing preview remains a snapshot until refresh succeeds. Failed imports or scene validation retain the last published copy. Refresh imports with a private editor binary/settings directory and private application data, cache and temporary directories; it does not share the running user's editor profile. This costs an executable copy per import and is not a sandbox for untrusted scripts.

Native tools accept an optional `trace_id` (1-64 ASCII letters, digits, `_` or `-`). Reuse it across a workflow. `engine_trace_events` returns phase, request, native-call and timing metadata, without arguments, resource text or image payloads. Forward `next_cursor` to paginate. The 512-event journal is process-local; overwritten or foreign cursors fail explicitly. Tracing does not change tool results. Project editing tools do not inherit runtime trace IDs.

`verify_project_workflow.py` exercises upstream scene editing and save, stale preview detection, refresh with changed pixels, conflicting publication, failed import retention and recovery. It verifies offline project operations, not attachment to an existing GUI editor. `verify_tracing.py` checks correlation, cursor bounds, privacy and a responsive engine query during actual resource validation.

The same native adapter provides `engine_job_submit`, `engine_job_control` and `engine_job_result` for real imports, resource transactions and captures. `engine_resource_batch` collects member drafts and explicitly flushes them through one combined transaction. See [Engine jobs](jobs.md) for dependency ordering, cancellation, process ownership and measurements.

## Real scene sessions

The same native MCP adapter provides `engine_session_open`, `engine_session_call` and `engine_session_control`. See [Sessions](sessions.md) · [Frame inspection](visual.md) · [Snapshots](snapshots.md) for object/resource lifetimes, export, exact physics stepping, declared rollback, 2D/3D capture and verification commands. Sessions use private profiles, project copies and owned process trees; snapshots exclude VM stacks, contact/solver caches, GPU and external state.
