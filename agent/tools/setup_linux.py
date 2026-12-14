"""Install the Linux x64 runtime dependencies and generate a local MCP configuration."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import companion
from host_platform import build_target
from runtime_projects import ARTIFACTS

ROOT = companion.ENGINE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if build_target() != ("linuxbsd", "x86_64") or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use Python 3.12 on Linux x64")
    manifest = json.loads((ROOT / "linux-runtime.json").read_text())
    for name, expected in manifest["files"].items():
        path = ROOT / name
        if not path.is_relative_to(ROOT) or path.resolve() != path or not path.is_file():
            raise RuntimeError(f"Invalid runtime path: {name}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise RuntimeError(f"File checksum mismatch: {name}")
    node = shutil.which("node")
    if not node or not shutil.which("npm") or int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"])) < 20:
        raise RuntimeError("Install Node.js 20+ and npm first")
    from owned_process_linux import virtual_display

    virtual_display()
    python = ROOT / ".venv/bin/python"
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", ROOT / ".venv"], check=True)
    subprocess.run([python, "-m", "pip", "install", "-r", ROOT / "agent/requirements-linux.txt"], check=True)
    subprocess.run(["npm", "ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund"],
                   cwd=companion.directory(), check=True)
    config = ARTIFACTS / "linux/mcp-servers.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps(companion.configuration(node), indent=2) + "\n", encoding="utf-8")
    if args.verify:
        for command in [
            ["verify_host_platform.py"],
            ["verify_linux_workers.py", "--rendering"],
            ["verify_editor.py"],
            ["verify_native_platform.py"],
            ["verify_unified_mcp.py", "--install"],
            ["verify_query_replay.py"],
            ["verify_runtime_jobs.py"],
        ]:
            subprocess.run([python, ROOT / "agent/tools" / command[0], *command[1:]], cwd=ROOT, check=True)
    print("MCP settings:", config)


if __name__ == "__main__":
    main()
