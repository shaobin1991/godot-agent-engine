"""Install a verified offline runtime package and generate local MCP configuration."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "agent"


def verify_manifest():
    path = ROOT / "release-manifest.json"
    if not path.is_file():
        raise RuntimeError("Run this installer from the extracted release ZIP, not the source checkout")
    value = json.loads(path.read_text(encoding="utf-8"))
    for relative, expected in value["files_sha256"].items():
        target = ROOT / relative
        if not target.resolve().is_relative_to(ROOT) or not target.is_file():
            raise RuntimeError("Missing or redirected package file: " + relative)
        if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
            raise RuntimeError("Package file checksum differs: " + relative)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check package and prerequisites without installing")
    parser.add_argument("--verify", action="store_true", help="After installation run the end-to-end MCP smoke check")
    args = parser.parse_args()
    if os.name != "nt" or sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
        raise RuntimeError("Windows x64 and Python 3.12 x64 are required")
    manifest = verify_manifest()
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Install Node.js 20 or newer, then reopen the terminal")
    version = subprocess.check_output([node, "--version"], text=True).strip()
    if int(version.lstrip("v").split(".")[0]) < manifest["node_min_major"]:
        raise RuntimeError("Node.js " + str(manifest["node_min_major"]) + " or newer is required")
    print("Package:", manifest["version"], "Node:", version, flush=True)
    if args.check:
        return
    python = ROOT / ".venv/Scripts/python.exe"
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")], check=True)
    subprocess.run(
        [str(python), "-m", "pip", "--disable-pip-version-check", "install", "--no-index", "--find-links", str(ROOT / "wheelhouse"),
         "-r", str(AGENT / "requirements-agent-lock.txt")], check=True,
    )
    output = AGENT / "artifacts/release"
    output.mkdir(parents=True, exist_ok=True)
    example = (AGENT / "mcp/servers.example.json").read_text(encoding="utf-8")
    config = json.loads(example.replace("C:/path/to/godot-agent-engine", ROOT.as_posix()))
    config["mcpServers"]["godot"]["command"] = node
    target = output / "mcp-servers.json"
    target.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print("Copy these entries into your MCP client configuration:", target, flush=True)
    print("Existing client and preview project configuration was not changed.", flush=True)
    if args.verify:
        subprocess.run([str(python), str(AGENT / "tools/release_smoke.py")], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
