# Start with Codex

English | [简体中文](codex.zh.md)

Connect Godot Agent MCP to a Codex client with STDIO and image support, then run the editable example.

## Install and connect

1. Extract the runtime ZIP to a writable folder. Install Python 3.12 x64 with Launcher, Node.js 20+ and an OpenGL driver.
2. Run `setup-release.bat --verify` from that folder. It installs Python dependencies offline and runs the SDK smoke check.
3. Merge the `godot-agent` settings from `agent/artifacts/release/codex-mcp.toml` into `~/.codex/config.toml`. Disable previous Godot editing and runtime entries. Keep unrelated settings.
4. Reload the client and check `godot-agent` with `/mcp` in the CLI. Setup leaves global settings unchanged.

## Run the first example

Setup prints the editable project path, normally `agent/artifacts/client-example`. Copy `agent/artifacts/release/first-prompt.en.txt` into Codex. It contains the actual project path and asks the model to:

1. Add a marker through Godot Agent MCP and save the scene.
2. Open that result in a rendered runtime session and inspect the marker.
3. Capture an image and create a declared-state snapshot.
4. Send input, advance 3+1 frames and observe the moved rectangle and counter value 4.
5. Restore the snapshot, check counter 0 and the original image, then close the session.

Confirm that the model sees the PNG content, rather than only reporting a filename. Existing example edits are preserved when setup is repeated. For another clean example run:

```powershell
.venv\Scripts\python.exe agent/tools/prepare_client_example.py --output D:/Temp/another-agent-example
```

Use the returned project path in the prompt. Source edits by Godot Agent MCP affect this disposable example; runtime sessions operate in private copies.

## Approvals and failures

The generated configuration uses `prompt`. Review the tool and project path before allowing edits or execution. A non-interactive `never` approval policy cannot execute a tool that still needs approval. For trusted automated acceptance, compatible Codex clients offer `codex exec --approve-for-me`, which routes approval requests through the client's reviewer; do not combine it with `--sandbox`. This is not a reason to disable permissions globally.

If an older CLI cannot parse your existing Codex settings, use a client version compatible with those settings. Do not delete unrelated configuration to repair MCP setup. Rendering failures still require a graphical session and working OpenGL driver. Larger projects may need a longer client tool deadline as well as the session startup budget.

For failures, [export diagnostics](support.md) and record the client version and attempted operation. See [MCP profiles](mcp.md) and [session boundaries](sessions.md) for tool contracts.
