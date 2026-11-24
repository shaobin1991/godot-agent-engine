# Resource publication

English | [简体中文](resources.zh.md)

`engine_publish_resource` validates and publishes one `.tscn` or `.tres` file in an explicit trusted local project, using the full editor's ResourceLoader/ResourceSaver. General scene construction can continue through the pinned upstream MCP tools in a disposable project; pass the resulting resource text to this tool for publication.

| Input | Meaning |
|---|---|
| `project_path` | Existing local directory containing `project.godot` |
| `resource` | Canonical `res://` path with an existing parent directory |
| `content` | Nonempty resource text, at most 2 MiB |
| `expected_sha256` | Current file SHA256 for replacement; null or omitted requires a new file |

Hidden paths, traversal, alternate streams, reserved Windows device names and redirected destinations are rejected. Copied source files must remain inside the project without links. The project must not overlap the transaction workspace.

The result includes previous/new file hashes, editor hash, resource class, UID and dependency paths. The published text is Godot's saved representation; formatting can differ from the input. Replacement preserves the existing resource UID even when it is omitted from the submitted text. New files receive fresh UIDs so copied text does not duplicate another resource's identity.

## Validation and publication

A per-target lease coordinates this tool's writers. Project source and relevant import caches are copied under ignored `agent/artifacts/resource-transactions/`. The subprocess also uses temporary Windows data/cache directories, keeping ordinary `user://` writes away from the original game's saves. The worker resolves up to 256 dependencies within the copy, loads the candidate, saves it beside the candidate and reloads the saved resource. Missing dependencies, engine errors and timeouts reject the edit. Candidate projects are removed after the operation.

Before publishing, the tool checks project source and editor hashes again. It writes validated bytes to a temporary file beside the target, flushes them and replaces the target by rename. Validation, conflict or replacement failure retains the existing target and removes the temporary file. Other files and import caches are not published.

Use trusted projects and trusted resource text: project/tool code can run during validation. The copied project is not a code sandbox. Close other writers for the target, including the GUI editor. Leases coordinate this tool; independent programs can still race the final filesystem operation or later overwrite its result.

This is a single-file transaction. Multi-resource commits, crash/power-loss recovery, incremental import, active editor-session synchronization and general native resource handles remain outside its scope. Native owned objects remain separate from project resources.

## CLI and verification

```powershell
.venv\Scripts\python.exe agent/tools/resource_transaction.py --project C:/projects/example --resource res://world.tscn --content-file C:/changes/world.tscn --editor bin/godot.windows.editor.x86_64.agent_editor.exe
```

This creates a new file. Add `--expected-sha256 <current-file-hash>` to replace one. The MCP tool uses the repository's fixed `.agent_editor.exe` path.

```powershell
.venv\Scripts\python.exe agent/tools/verify_resource_transaction.py --editor bin/godot.windows.editor.x86_64.agent_editor.exe
```

Verification generates temporary projects, creates/replaces scenes and resources, reloads their contents in the real engine, checks existing/missing dependencies and invalid paths, injects lock/conflict/publication failures, and calls the tool through the MCP SDK. Project bodies and reports remain under ignored artifacts.
