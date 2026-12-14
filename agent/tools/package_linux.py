"""Build a Linux x64 test archive only after the staged runtime passes its checks."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import companion
from host_platform import build_target, engine_binary
from package_release import project_files
from runtime_projects import ARTIFACTS

ROOT = companion.ENGINE
NAME = "godot-agent-engine-linux-x86_64"


def stage(root, binaries):
    files = {p.relative_to(ROOT): p for p in project_files()
             if p.parent.name in {"api", "workers", "tools", "examples"}}
    for path in ("LICENSE.txt", "COPYRIGHT.txt", "AUTHORS.md", "agent/LICENSE", "agent/baseline.json"):
        files[Path(path)] = ROOT / path
    for lang in ("", ".zh"):
        name = Path(f"linux{lang}.md")
        files[name] = ROOT / "agent/docs" / name
    for role in ("editor", "service"):
        binary = engine_binary(role)
        files[binary.relative_to(ROOT)] = binaries / binary.name
    for name, source in companion.sources().items():
        files[Path("agent/mcp/unified") / name] = source
    for relative, source in files.items():
        if source.is_symlink() or not source.is_file():
            raise RuntimeError(f"Missing or redirected input: {source}")
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        target.chmod(0o755 if relative.parts[0] == "bin" else 0o644)
    lock = (ROOT / "agent/requirements-agent-lock.txt").read_text().splitlines()
    deps = root / "agent/requirements-linux.txt"
    deps.write_text("".join(line + "\n" for line in lock if not line.startswith(("pywin32==", "SCons=="))))
    checksums = {}
    for item in sorted(root.rglob("*")):
        if item.is_file():
            with item.open("rb") as stream:
                checksums[item.relative_to(root).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    manifest = root / "linux-runtime.json"
    manifest.write_text(json.dumps({"platform": "linux-x86_64", "files": checksums}, indent=2) + "\n")
    return [*checksums, manifest.name]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, default=ROOT / "bin")
    args = parser.parse_args()
    if build_target() != ("linuxbsd", "x86_64"):
        raise RuntimeError("Package on Linux x64")
    output = ARTIFACTS / "linux-package"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        root = Path(tmp) / NAME
        names = stage(root, args.bin_dir)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GODOT_AGENT_")}
        subprocess.run([sys.executable, root / "agent/tools/setup_linux.py", "--verify"],
                       cwd=root, env=env, check=True)
        path = Path(tmp) / (NAME + ".tar.gz")
        with tarfile.open(path, "w:gz", compresslevel=4) as archive:
            for name in names:
                archive.add(root / name, arcname=NAME + "/" + name, recursive=False)
        destination = output / path.name
        path.replace(destination)
        print(destination)


if __name__ == "__main__":
    main()
