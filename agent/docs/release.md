# Windows developer preview

English | [简体中文](release.zh.md)

The current source targets `0.1.0-alpha.2`: Windows x64, trusted local projects and external STDIO MCP hosts. It defaults to 15 complementary tools; legacy diagnostics are opt-in. Previously built alpha.1 packages retain their original profile. A new ZIP requires fresh matching release gates; source changes do not update an existing package. The runtime package includes the full editor, optional diagnostic service, Python tools, pinned upstream Node tools, Python wheels and notices, excluding source history, compilers, game assets, export templates and local configuration.

## Prepare a candidate

Build the editor and service using [Build and usage](../README.md), install the locked Node dependency, then run:

```powershell
.venv\Scripts\python.exe agent/tools/verify_release.py
.venv\Scripts\python.exe agent/tools/package_release.py
```

The regression runner runs checks serially, preserves logs and stops on the first failure. Its initial no-show test runs on an inactive desktop with owned-process cleanup. `--resume` reuses passed gates only if every recorded tool, worker, lockfile and binary input still matches. This is not a replacement for target-host testing.

The packager requires passing gates with matching inputs, downloads pinned Python wheels, requires a passing npm audit, builds the ZIP with an explicit set of directories and four executables, and checks ZIP CRCs and every file hash. Source changes are recorded rather than represented as a clean tagged build. The ZIP and SHA-256 sidecar appear under ignored `agent/artifacts/release-package/`.

Extract to a new fixed acceptance directory without copying the source `.venv` or local configuration. Run `setup-release.bat --check`, then `setup-release.bat --verify`. A successful run establishes clean-directory installation and SDK-client use on that machine; it does not establish another computer's runtime, driver or antivirus behavior. Keep the acceptance folder fixed when rerunning. Never relocate a quarantined executable to bypass protection.

## What the example proves

`release_smoke.py` uses upstream MCP to add a node and save an edited scene, then opens that same result through the default extension. It checks the added node's property, action input, exact frames, changed PNG pixels and snapshot image restoration. A real scene setter refuses a compound edit and the declared state must roll back; fixture tools are not used. Source files and caches must remain unchanged after the upstream edit. Images and results stay in ignored artifacts.

The upstream server remains `@coding-solo/godot-mcp` 0.1.1. The SDK and Zod overrides are pinned to 1.32.2 and 4.6.7, respectively; regenerate the npm lock and repeat integration checks when changing them. Their security advisories are [SDK DNS rebinding](https://github.com/advisories/GHSA-w48q-cv73-mx4w), [SDK redirect handling](https://github.com/advisories/GHSA-6prh-2h8m-c8cw), and [Zod resource consumption](https://github.com/advisories/GHSA-mrhx-c7xc-m3w5). The DNS issue specifically excludes STDIO, but this distribution also updates affected dependencies rather than silently retaining the old lock.

## Remaining publication gates

Before calling a candidate publicly validated, test a supported MCP model host with an actual image response, repeat installation on another Windows machine/profile, review known issues and notices, and assign a source revision/tag and release checksum. Code signing and automated release CI can follow; unsigned status must be stated. This repository's scripts do not push, tag, create a GitHub release or modify client configuration.

Changes to candidate implementation belong in the repository. Dated outcomes, machine-specific reports and screenshots belong under ignored artifacts or external local notes. See [release package instructions](../release/README.md) for end-user setup and recovery.
