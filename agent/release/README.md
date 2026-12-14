# Godot Agent Engine 0.1.0

English | [简体中文](README.zh.md)

[Documentation index](../docs/README.md)

This Windows x64 package adds offscreen rendering, precise frame stepping and job scheduling to Godot 4.7.2 for trusted local projects. It includes the graphical editor, Godot Agent MCP, the native diagnostic service and offline dependencies.

## Included workflows

- Use Godot Agent MCP for general project editing, then open the saved result in an isolated runtime session.
- Inject action or pointer input, advance explicit frames, and restore declared scene state for repeatable experiments.
- Return selected state, layout evidence and actual PNG pixels in an ordered observation; crop images to a requested region.
- Validate and publish resource changes with source guards, import checks and transaction recovery.
- Run owned jobs with cancellation and cleanup. `GODOT_AGENT_ARTIFACT_ROOT` can place runtime artifacts in a dedicated, empty absolute directory outside the installation. Keep that directory while transactions need recovery.

See [scene sessions](../docs/sessions.md) for snapshot scope, rendering requirements and startup timeouts.

## Install and check

Install **Python 3.12 x64 with the Python launcher**, **Node.js 20 or newer**, and a working Windows OpenGL driver. Extract the ZIP to a writable folder; keep it there after setup because MCP configuration contains absolute paths. Do not put the package in a read-only system directory.

From the extracted directory:

```powershell
.\setup-release.bat --check
.\setup-release.bat --verify
```

The first command checks package hashes and prerequisites. The second creates `.venv`, installs Python wheels offline, generates JSON and Codex TOML configuration plus first prompts under `agent/artifacts/release/`, and prepares an editable project under `agent/artifacts/client-example/`. It runs the SDK edit/input/PNG/rollback smoke check; reports and images remain local.

For Codex, follow [configuration, approvals and the first prompt](../docs/codex.md). A first workflow is ready in `agent/artifacts/release/first-prompt.en.txt`. Existing example edits are preserved. For errors, [export diagnostics](../docs/support.md).

Merge the `godot-agent` entry from `codex-mcp.toml` or `mcp-servers.json` into your client settings and reload the client. Setup leaves global settings intact. After the SDK check, use the first prompt to verify that your client displays PNGs and the counter returns from 4 to 0.

Double-click `bin/godot.windows.editor.x86_64.agent_editor.exe` for the regular graphical editor. Export templates are not included. The `.agent` service is a separate executable for the native adapter.

## Select your project

Create `agent/local.json` with absolute paths:

```json
{"preview_project":"C:/Projects/MyGame","preview_scene":"res://main.tscn"}
```

Without this file, the tools generate an independent example project. See [MCP setup](../docs/mcp.md), [scene sessions](../docs/sessions.md), and [resource publication](../docs/resources.md). The runtime ZIP keeps documentation under `agent/docs/`.

## Limits and recovery

- Run trusted local projects only. Upstream editing tools write to the selected directory. Runtime sessions use separate copies and do not attach to an open editor.
- Captures require a Windows graphical session and OpenGL driver; hidden rendering is not a renderer-free headless mode.
- Snapshots cover declared scene state. VM stacks, GPU state, external services and some autoloads are outside their scope.
- Keep project saves separate from disposable preview state. Read the resource transaction limits before concurrent edits with a GUI editor.
- If an executable is quarantined, inspect your security software's record. Setup does not restore files, add exclusions or relocate programs to evade detection.
- Re-extract into a new folder if a manifest check fails. Close MCP servers before replacing a package. Keep the old package for rollback, recreate its environment, and regenerate configuration after changing paths. Do not copy an old `.venv` into the new package.

The upstream baseline is Godot 4.7.2 stable. The executables are not code-signed. `release-manifest.json` records source provenance, file hashes, regression gates and the package version. The adjacent `.zip.sha256` verifies the delivered ZIP when obtained through a trusted channel; hashes are not a publisher signature.

Godot and third-party notices are included in `LICENSE.txt` and `COPYRIGHT.txt`; Agent code uses `agent/LICENSE`. Node dependency notices remain in their package directories. This independently maintained project is not affiliated with the Godot Foundation.
