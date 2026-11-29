# Godot Agent Engine 0.1.0-alpha.2

English | [简体中文](README.zh.md)

Windows x64 developer preview for trusted local projects. This package contains the editor, native Agent service, Python tools, pinned Node MCP tools and offline Python wheels. You do not need to compile Godot.

## Install and check

Install **Python 3.12 x64 with the Python launcher**, **Node.js 20 or newer**, and a working Windows OpenGL driver. Extract the ZIP to a writable folder; keep it there after setup because MCP configuration contains absolute paths. Do not put the package in a read-only system directory.

From the extracted directory:

```powershell
.\setup-release.bat --check
.\setup-release.bat --verify
```

The first command checks package hashes and prerequisites. The second creates `.venv`, installs from the bundled wheelhouse without network access, generates `agent/artifacts/release/mcp-servers.json`, and runs real MCP integration checks. The example edits and reloads disposable scenes, advances a scene with input, captures changed PNG pixels, and checks rollback. Reports and images are in `agent/artifacts/release/`.

Copy the two generated server entries into your MCP client configuration and reload that client. Setup never edits global client configuration. Query upstream `get_godot_version`; the default extension has 15 complementary tools, with session management available through `engine_session_control`. Use `project_preview_refresh` and `project_preview` for a configured trusted scene. Nine legacy diagnostic tools require explicit `--diagnostics`. The local smoke check uses SDK clients; it does not prove that your particular model host receives image content.

Double-click `bin/godot.windows.editor.x86_64.agent_editor.exe` for the regular graphical editor. Export templates are not included. The `.agent` service is a separate executable for the native adapter.

## Select your project

Create `agent/local.json` with absolute paths:

```json
{"preview_project":"C:/Projects/MyGame","preview_scene":"res://main.tscn"}
```

Without this file, the tools generate an independent example project. See [MCP setup](../docs/mcp.md), [scene sessions](../docs/sessions.md), and [resource publication](../docs/resources.md). The runtime ZIP keeps documentation under `agent/docs/`.

## Limits and recovery

- This alpha targets Windows x64 and trusted local code. There is no embedded model, existing-editor attachment, mobile host integration, macOS/Linux release, or export-template bundle.
- Captures require a Windows graphical session and OpenGL driver; hidden rendering is not a renderer-free headless mode.
- Snapshots restore declared scene state, not VM stacks, GPU state, external services, or every autoload. Source isolation is not a sandbox for untrusted scripts. Upstream MCP project tools write to the explicit project path supplied by the caller.
- Keep project saves separate from disposable preview state. Read the resource transaction limits before concurrent edits with a GUI editor.
- If an executable is quarantined, inspect your security software's record. Setup does not restore files, add exclusions or relocate programs to evade detection.
- Re-extract into a new folder if a manifest check fails. Close MCP servers before replacing a package. Keep the old package for rollback, recreate its environment, and regenerate configuration after changing paths. Do not copy an old `.venv` into the new package.

The upstream baseline is Godot 4.7.2 stable. The executables are not code-signed. `release-manifest.json` records source provenance, file hashes, regression gates and the package version. The adjacent `.zip.sha256` verifies the delivered ZIP when obtained through a trusted channel; hashes are not a publisher signature.

Godot and third-party notices are included in `LICENSE.txt` and `COPYRIGHT.txt`; Agent code uses `agent/LICENSE`. Node dependency notices remain in their package directories. This independently maintained project is not affiliated with the Godot Foundation.
