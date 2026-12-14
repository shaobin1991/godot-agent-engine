"""Export bounded support metadata, with optional reviewed/redacted logs; never upload."""

import argparse
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from runtime_projects import ARTIFACTS
from verify_release import RELEASE_BINARIES

ROOT = Path(__file__).resolve().parents[2]
LOG_LIMIT = 128 * 1024
LOG_COUNT = 8


def safe_file(path, root):
    return path.is_file() and path.resolve() == path.absolute() and path.is_relative_to(root)


def redact(text, roots):
    for root in sorted((str(p) for p in roots), key=len, reverse=True):
        text = text.replace(root, "<LOCAL_PATH>").replace(root.replace("\\", "/"), "<LOCAL_PATH>")
    lines = []
    for line in text.splitlines():
        if re.search(r"(?i)authorization|bearer\s|api[_-]?key|\btoken\b|access[_-]?token|refresh[_-]?token|password|secret|cookie|\bsk-[\w-]{12,}|\bgh[pousr]_[\w]+|github_pat_", line):
            lines.append("<REDACTED_SENSITIVE_LINE>")
            continue
        line = re.sub(r"https?://[^\s\"'<>]+", "<URL>", line)
        line = re.sub(r"[A-Za-z]:[\\/][^\r\n\"'<>]*", "<LOCAL_PATH>", line)
        line = re.sub(r"\\\\[^\r\n\"'<>]*", "<NETWORK_PATH>", line)
        line = re.sub(r"/(?:home|Users)/[^\r\n\"'<>]*", "<USER_PATH>", line)
        lines.append(line)
    return "\n".join(lines) + "\n"


def summary(path):
    try:
        if path.stat().st_size > 2 * 1024 * 1024:
            return {"status": "oversized"}
        value = json.loads(path.read_text(encoding="utf-8"))
        status = value.get("status")
        result = {"status": status if status in {"passed", "failed", "running"} else "unknown"}
        checks = value.get("checks", [])
        if isinstance(checks, list):
            result["check_count"] = len(checks)
            result["failed_checks"] = [
                c["name"] for c in checks if isinstance(c, dict) and c.get("status") == "failed"
                and re.fullmatch(r"verify_[a-z_]+|release_smoke|verification_workers", str(c.get("name", "")))
            ]
        return result
    except (OSError, ValueError, AttributeError, TypeError):
        return {"status": "unreadable"}


def collect(output=None, *, include_logs=False, installation=ROOT, artifacts=ARTIFACTS):
    installation, artifacts = Path(installation).resolve(), Path(artifacts).resolve()
    if output is None:
        directory = artifacts / "diagnostics"
        directory.mkdir(parents=True, exist_ok=True)
        if directory.resolve() != directory.absolute():
            raise ValueError("Diagnostic output directory must not be redirected")
        output = directory / ("support-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".zip")
    output = Path(output).absolute()
    if output.resolve() != output:
        raise ValueError("Diagnostic output must not use redirects")
    binaries = {}
    for name in RELEASE_BINARIES:
        p = installation / "bin" / name
        if safe_file(p, installation):
            value = hashlib.sha256()
            with p.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    value.update(chunk)
            binaries[name] = {"bytes": p.stat().st_size, "sha256": value.hexdigest()}
        else:
            binaries[name] = {"status": "missing_or_redirected"}
    version = installation / "agent/release/version.json"
    release = "unknown"
    if safe_file(version, installation):
        try:
            candidate = json.loads(version.read_text(encoding="utf-8")).get("version", "")
            if re.fullmatch(r"[0-9A-Za-z.+-]{1,64}", candidate):
                release = candidate
        except (OSError, ValueError, AttributeError, TypeError):
            pass
    reports = {}
    for name in ("release/smoke.json", "release/installation-verification.json", "release-checks/verification.json"):
        p = artifacts / name
        if safe_file(p, artifacts):
            reports[name] = summary(p)
    provenance = {}
    manifest = installation / "release-manifest.json"
    if safe_file(manifest, installation) and manifest.stat().st_size <= 2 * 1024 * 1024:
        try:
            value = json.loads(manifest.read_text(encoding="utf-8"))
            commit = value.get("source_commit", "")
            if isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit):
                provenance["source_commit"] = commit
        except (OSError, ValueError, AttributeError):
            pass
    node_version = "unavailable"
    node = shutil.which("node")
    if node:
        try:
            result = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=5)
            if result.returncode == 0 and re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", result.stdout.strip()):
                node_version = result.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    metadata = dict(format_version=1, release=release, os=platform.system(), os_release=platform.release(),
                    architecture=platform.machine(), python=platform.python_version(),
                    node=node_version, provenance=provenance, binaries=binaries, reports=reports, logs_included=include_logs,
                    excludes=["project sources", "local/client configs", "environment variables", "images", "backups", "model conversations"])
    selected = []
    if include_logs:
        candidates = [artifacts / n for n in ("mcp-adapter.stderr.log", "release/upstream-edit.stderr.log")]
        for pattern in ("scene-sessions/*/runtime.log", "scene-sessions/*/import.log", "engine-jobs/*/*.log"):
            candidates += list(artifacts.glob(pattern))
        candidates = [p for p in candidates if safe_file(p, artifacts)]
        selected = sorted(set(candidates), key=lambda p: p.stat().st_mtime_ns, reverse=True)[:LOG_COUNT]
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("summary.json", json.dumps(metadata, indent=2) + "\n")
        index = []
        for number, p in enumerate(selected, 1):
            with p.open("rb") as source:
                source.seek(max(0, p.stat().st_size - LOG_LIMIT))
                text = source.read(LOG_LIMIT).decode("utf-8", errors="replace")
            name = f"logs/{number:02d}.log"
            bundle.writestr(name, redact(text, (installation, artifacts, Path.home())))
            index.append(dict(file=name, truncated=p.stat().st_size > LOG_LIMIT))
        bundle.writestr("logs.json", json.dumps(index, indent=2) + "\n")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-logs", action="store_true", help="Include up to 8 redacted 128 KiB log tails; inspect before sharing")
    parser.add_argument("--output", type=Path, help="New ZIP path; existing files are never replaced")
    args = parser.parse_args()
    print("Diagnostic ZIP:", collect(args.output, include_logs=args.include_logs), flush=True)
    print("No upload performed. Review optional logs before sharing; redaction cannot recognize every secret.", flush=True)


if __name__ == "__main__":
    main()
