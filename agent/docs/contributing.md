# Contributing to Godot Agent Engine

English | [简体中文](contributing.zh.md)

[Documentation](README.md)

Start with the MCP server and public Godot APIs. For work inside a running scene, try the existing runtime operations first. Propose a native change when those interfaces cannot provide the required behavior or would add substantial complexity. Include a minimal example or measurement that shows the constraint.

[Review the upstream changes](changes.md)

## Report a problem

Include the operating system, editor version, server revision and client. State whether you used a package or a source build. Share the smallest sequence of calls, expected behavior and actual result. Replace absolute paths and remove credentials, private assets and unrelated logs.

For a visual or replay issue, include the rendering mode, viewport size, input sequence and physics step where the result diverges.

## Validate a change

Follow the [build guide](../README.md) and run the relevant checks from the repository root with the configured Python environment.

| Change | Check |
| --- | --- |
| Client or tool contract | `python agent/tools/verify_unified_mcp.py` |
| Scene queries, capture or replay | `python agent/tools/verify_query_replay.py` |
| Native or packaging changes | [Validation guide](validation.md) |

## Submit a pull request

Describe the behavior change, compatibility impact and checks you ran. Include a regression test for a bug fix. Keep English and Chinese guides in sync and mark unreleased features. Preserve upstream attribution and identify the source and license of any third-party material.
