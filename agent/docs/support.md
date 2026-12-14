# Collect diagnostics

English | [简体中文](support.zh.md)

From the installed package or a configured source environment:

```powershell
.venv\Scripts\python.exe agent/tools/collect_diagnostics.py
```

The command creates a new ZIP under `agent/artifacts/diagnostics/`, or the configured external artifact root. It includes OS/architecture, Python/Node versions, the four distribution executable hashes and bounded status summaries from known checks. It does not upload anything.

Default collection excludes logs, source projects, client/local configuration, environment variables, images, model conversations and resource backups. To add recent log tails explicitly:

```powershell
.venv\Scripts\python.exe agent/tools/collect_diagnostics.py --include-logs
```

This includes at most eight known session/job/server logs, capped at 128 KiB each. Credential-like lines and local paths/URLs are redacted; arbitrary secrets cannot all be recognized, so inspect the ZIP before sharing it. Redirected files are skipped, log filenames are numbered, and existing output archives are never overwritten. Use `--output NEW_PATH.zip` for a different destination.

When reporting an issue, include the package version, client version, attempted tool/operation, expected and observed behavior, and whether it reproduces in the generated example. Share only a reviewed support ZIP. Keep private project assets and raw model transcripts separate.
