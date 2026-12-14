# Building the Windows runtime package

Place Godot Agent MCP 0.1.0 in a sibling `godot-agent-mcp/` checkout or set `GODOT_AGENT_MCP_DIR` to its root. Run `npm ci --ignore-scripts` and `npm run build` there. Regression and packaging use the same compiled files and license.

English | [简体中文](release.zh.md)

This guide covers building a Windows x64 runtime package from source. For a downloaded ZIP, see [installation](../release/README.md).

## Build and package

Set the version in `agent/release/version.json`. Testing releases use `0.x.y`, starting with tag `v0.1.0`. Follow the [build guide](../README.md) to install locked dependencies and build both the editor and native diagnostic service. Run these commands from the repository root.

```powershell
.venv\Scripts\python.exe agent/tools/verify_release.py
.venv\Scripts\python.exe agent/tools/package_release.py
```

Build, test and packaging outputs default to `agent/artifacts/`. To store them elsewhere, set `GODOT_AGENT_ARTIFACT_ROOT` to an absolute path to a dedicated empty directory outside the repository. Keep the same setting through all steps and substitute it for `agent/artifacts/` below.

Build both binaries from the same clean local commit. Packaging checks their embedded revision against HEAD and requires every regression gate in order with a successful exit code and matching input hashes. Each package uses a fresh temporary dependency directory.

Checks run sequentially and stop at the first failure. Logs are stored in `agent/artifacts/release-checks/`. With `--resume`, passing checks are reused only when input hashes match.

The packager checks regression inputs, downloads Python dependencies and runs npm audit. Project scripts and documentation come from Git-tracked files. It verifies ZIP CRCs and file hashes and writes the ZIP and SHA-256 sidecar to `agent/artifacts/release-package/`.

## Before publishing

1. Check the version, source revision and engine build against `release-manifest.json`. Verify executable signing separately.
2. Extract to a fresh writable directory and run `setup-release.bat --verify` to test edits, input, images and snapshot restoration.
3. Follow the [client and independent-machine checks](acceptance.md) to validate the actual client and graphics environment. Include reproducible capabilities, setup requirements and known limitations in the release notes.
