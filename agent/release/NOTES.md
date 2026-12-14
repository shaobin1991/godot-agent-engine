# 0.1.0 release notes

English | [简体中文](NOTES.zh.md)

Godot Agent Engine 0.1.0 ships a Windows x64 editor and MCP runtime based on Godot 4.7.2. Replay input, inspect state frame by frame and capture images in isolated sessions. See [installation](README.md) for requirements.

## Included

- Regular graphical editor and one Godot Agent MCP entry with 17 project tools and 15 runtime tools. Nine additional diagnostic tools are opt-in.
- Isolated scene sessions with typed context, layout inspection, action/pointer input, frame control, declared-state snapshots and PNG observation.
- Validated resource publication, transaction recovery, bounded jobs, cancellation and independent-worker concurrency.
- Offline Python dependencies, pinned Node dependencies, generated MCP configuration and file checksums.

## Getting started

- Run `setup-release.bat --verify`, then use the generated `codex-mcp.toml` or `mcp-servers.json` for your client.
- Paste the generated first prompt to edit, run, observe and restore the included example. Follow [Codex setup](../docs/codex.md) for configuration and approvals.
- For your game, follow the [real-project workflow](../docs/real-project.md). Export a [diagnostic ZIP](../docs/support.md) when reporting problems.

## Known limits

Capture requires a graphical session and an OpenGL driver. Snapshots restore declared state only. Workers run separately from open editors. Executables are unsigned. The package excludes the .NET editor and game export templates.
