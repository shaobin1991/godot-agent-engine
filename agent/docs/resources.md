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

A project lease shared with resource-set transactions and a per-target lease coordinate this tool's writers. Project source and relevant import caches are copied under ignored `agent/artifacts/resource-transactions/`. The subprocess also uses temporary Windows data/cache directories, keeping ordinary `user://` writes away from the original game's saves. The worker resolves up to 256 dependencies within the copy, loads the candidate, saves it beside the candidate and reloads the saved resource. Missing dependencies, engine errors and timeouts reject the edit. Candidate projects are removed after the operation.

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

## Resource sets, binary resources and packaging

For explicit multi-Agent draft collection and one scheduled flush, use `engine_resource_batch`; see [Engine jobs](jobs.md#explicit-resource-batches).

`engine_resource_transaction(project_path, changes, package=false)` stages 1–8 changes together. Each change contains `resource`, `content`, optional `expected_sha256` and `encoding`. Paths and expected hashes have the same meaning as above. `encoding` defaults to `utf8`; use `base64` for an existing binary `.res` payload. Each decoded resource is limited to 2 MiB. Replacements preserve the original UID through the editor's resource loader; new resources receive distinct UIDs. All staged resources are available when validating their references, including references to other resources in the same transaction.

The full editor imports the candidate in private settings/data/cache directories. ResourceLoader and ResourceSaver then load, save and reload the set. The response reports resource classes, UIDs, dependency paths, package file hashes and the editor executable hash. `editor_docs_seeded` indicates that the private profile received a native documentation snapshot; it does not indicate project import-cache reuse. Only validated resource files are published; source import caches are unchanged.

With `package=true`, PCKPacker includes the declared dependency closure (up to 256 resources), importer remaps, imported payloads and resource/class caches. A second engine process mounts the PCK in an empty project, verifies file hashes and loads the roots. The response gives the local PCK path and hash under ignored `agent/artifacts/resource-sets/packages/`. Keep or remove these artifacts explicitly. Dynamic script loads and arbitrary application files are not inferred; this is resource packaging, not a platform game export.

Resource-set preparation and validation can overlap. The project lease protects source snapshots and serializes publication with cooperating single-file writers. Before publication, any source revision change triggers fresh import/validation, up to three attempts within the job deadline. Destination expected hashes must still match; conflicting edits fail rather than overwrite. Each attempt writes separate diagnostic logs, with the final directory returned as `logs`. Each source replacement is atomic; the entire set is **not** a filesystem-wide atomic rename. Close GUI writers and readers that require a consistent multi-file view. Engine validation and PCK reload operate on one private immutable candidate, so they do not observe partial publication.

Before replacing source files, the tool flushes original backups and a recovery journal under ignored `agent/artifacts/resource-sets/`. Ordinary publication failures roll back the set. A process interruption leaves a prepared journal and blocks subsequent Agent writes; call `engine_resource_recover(project_path)` to roll back. Recovery compares current files against old/new hashes and refuses to overwrite unrelated edits or use damaged backups. Retain the journal and resolve reported external conflicts before retrying. Do not delete transaction storage while a journal is prepared. This is process-interruption recovery; sudden power loss and filesystem corruption are not guaranteed recoverable.

```powershell
.venv\Scripts\python.exe agent/tools/verify_resource_batch.py
```

The check uses real binary resources, same-batch dependencies and imported texture pixels, independently reloads a PCK's properties/references, injects a second-file replacement failure, forcibly exits a publisher process, then verifies recovery, external-edit rejection and MCP calls.

Retry preparation stays private to one transaction. Before each attempt, the candidate is synchronized to the complete current input manifest: source files are reused only after SHA-256 equality, modified files are replaced, and extra generated source files are removed. Godot import caches can remain when only .tscn/.tres/.res inputs changed. Reuse verifies imported payload hashes and generated .import/.uid metadata against the post-import snapshot, with matching source hashes; changed cache bytes invalidate reuse. Only verified .godot/imported payloads and matching generated source metadata are retained; other generated editor/UID indexes are removed for regeneration. Other input changes clear the cache. Every attempt still runs import and resource load/save/reload validation in a fresh private editor profile, with complete source-version and target-hash publication guards. Validation results are never reused. Candidate state is discarded at transaction end. `candidate_preparation` reports completed synchronization copy/reuse byte and file counts; these are not end-to-end speed guarantees.
