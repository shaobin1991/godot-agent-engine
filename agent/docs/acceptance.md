# Release acceptance

English | [简体中文](acceptance.zh.md)

Use this checklist for a model client and another Windows machine. SDK regression results alone do not complete these checks. Save dated records, screenshots and logs outside Git with the tested archive and checksum.

## Model client

1. Install the runtime ZIP with `setup-release.bat --check` and `setup-release.bat --verify`. Import the `godot-agent` entry from `agent/artifacts/release/mcp-servers.json` into the selected client. Record its version and model; leave diagnostics disabled.
2. Use a disposable project with an InputMap action and visible moving node. Ask the model to edit/save through Godot Agent MCP, then open the same saved scene with `engine_session_open` and `rendering=true`.
3. Request an image and a description of the visible result. Send input, advance a specified number of frames and observe again. Confirm the client delivers actual PNG content to the model; a file path or JSON hash alone is insufficient. Compare its description with the images.
4. Capture a declared-state snapshot, change the scene, restore and observe. Check restored properties and pixels, then close sessions and servers.

Preserve prompts, relevant tool calls, image responses, model descriptions and results. Distinguish client support failures, model errors and runtime failures. Initialization alone is not acceptance.

## Independent machine

1. On another Windows x64 machine, install the documented Python/Node/graphics prerequisites. Transfer only the ZIP and checksum, without the source checkout, old `.venv`, caches or generated configuration.
2. Verify SHA-256 and extract into a writable path containing spaces. Run `setup-release.bat --check`, then `setup-release.bat --verify`; Python installation must use the bundled wheels through `--no-index`.
3. Confirm generated paths belong to this machine. Start the editor and repeat the model-client workflow, or record that model acceptance is still separate.
4. Close and reopen services, then repeat the smoke check. Record driver, runtime, path and security-software failures; use documented recovery for quarantine.

## Evidence record

Record package version, source commit, ZIP SHA-256, OS/CPU, Python/Node versions, GPU/driver, extraction path, client/model and command exit codes. Attach installation logs, `agent/artifacts/release/smoke.json`, images and passed/failed/unrun steps. Describe failures and whether source files changed.

See [release preparation](release.md), [installation and recovery](../release/README.md) and [session boundaries](sessions.md). Public release metadata must identify the exact tested commit and archive.
