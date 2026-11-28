# Build-profile checks

English | [简体中文](capabilities.zh.md)

This is a maintainer diagnostic for build-profile regressions, not an extra user setup step. Normal MCP configuration selects the complete editor; preview workers check their own class requirements automatically. For a manual read-only diagnostic:

```powershell
.venv\Scripts\python.exe agent/tools/inspect_engine.py --binary bin/godot.windows.editor.x86_64.agent_editor.exe --requirements agent/examples/engine-requirements.json
```

The input describes required classes, physics dimensions and optionally export template filenames:

```json
{"classes": ["Node3D"], "physics": ["2d", "3d"], "export_templates": ["web_nothreads_release.zip"]}
```

Each field is optional. Lists are bounded to 64 unique strings. Template entries must be individual `.zip` or `.exe` filenames. `--templates-dir` overrides the export template root; the tool checks the engine-version subdirectory beneath it. Without that option, it follows Windows Godot's standard data directory or the executable's self-contained `editor_data` directory.

The JSON report includes the actual binary path/hash, engine metadata, required class availability, default physics configuration, gravity probe results, actual integration-state class names from physics callbacks and template presence. If a matching local build manifest exists, its recorded source commit, build options and compiler-generated module inventory are included only when the executable hash matches. Without a matching manifest, `enabled_modules` remains null; registered classes alone are not a complete module inventory.

The tool starts temporary processes against a generated empty project under ignored artifacts. It never loads the user's project or executes its scripts. With GDScript available, a headless probe checks whether 2D/3D bodies move under gravity. Without it, physical execution remains unverified unless required backends are known to be missing. The existing full-editor verification separately tests floor collisions and resource operations.

| Status | Exit code | Meaning |
|---|---|---|
| `compatible` | 0 | The requested class and gravity checks passed |
| `missing` | 2 | A required class, physical capability or template is absent |
| `unverified` | 3 | Required execution could not be checked, or a template exists but export/source compatibility has not been validated |

A present template does not prove a matching source build or successful export. This tool does not install templates or perform exports. It checks the binary's default configuration, not a project's custom settings or gameplay behavior. A headless preflight does not validate graphical rendering.

Run `agent/tools/verify_engine_preflight.py` after building the native service and full editor. It checks class/physics differences, invalid requirements and missing/unverified templates. If the optional reduced preview editor exists, it is also checked; otherwise the report explicitly records `not_built`. The reduced profile is not required by the runtime release.
