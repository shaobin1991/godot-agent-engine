"""Build, verify and package a standard-feature Windows editor with Agent support."""

import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

from prepare_engine import prepare
from verify_editor import BINARY, verify

ROOT = Path(__file__).resolve().parents[1]
ENGINE_ROOT = ROOT.parent
OPTIONS = [
    "platform=windows",
    "target=editor",
    "arch=x86_64",
    "msvc_version=14.3",
    "modules_enabled_by_default=yes",
    "module_agent_runtime_enabled=yes",
    "module_text_server_fb_enabled=yes",
    "disable_3d=no",
    "disable_path_overrides=no",
    "debug_symbols=no",
    "dev_mode=no",
    "tests=no",
    "optimize=speed",
    "vulkan=yes",
    "opengl3=yes",
    "d3d12=no",
    "angle=no",
    "accesskit=no",
    "extra_suffix=agent_editor",
]


if __name__ == "__main__":
    prepare()
    output = ROOT / "artifacts/editor"
    output.mkdir(parents=True, exist_ok=True)
    source_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ENGINE_ROOT, text=True).strip()
    source_dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ENGINE_ROOT))
    command = [sys.executable, "-m", "SCons", "-j8", *OPTIONS]
    with (output / "build.log").open("w", encoding="utf-8") as log:
        log.write(" ".join(command) + "\n")
        log.flush()
        result = subprocess.run(command, cwd=ENGINE_ROOT, stdout=log, stderr=subprocess.STDOUT)
    if result.returncode:
        raise SystemExit("Editor build failed; inspect agent/artifacts/editor/build.log")
    report = verify()
    files = [BINARY, BINARY.with_name(BINARY.name.replace(".exe", ".console.exe"))]
    modules = re.findall(
        r"^#define MODULE_(\w+)_ENABLED\s*$",
        (ENGINE_ROOT / "modules/modules_enabled.gen.h").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert {"AGENT_RUNTIME", "GDSCRIPT", "GODOT_PHYSICS_2D"} <= set(modules), "Incomplete editor module inventory"
    manifest = dict(
        source_commit=source_commit,
        source_dirty=source_dirty,
        build_options=OPTIONS,
        enabled_modules=sorted(name.lower() for name in modules),
        verification=report,
        files_sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
    )
    (output / "build.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    archive = output / "godot-agent-editor-windows-x86_64.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for file in files:
            bundle.write(file, file.name)
        for name in ["LICENSE.txt", "COPYRIGHT.txt", "AUTHORS.md"]:
            bundle.write(ENGINE_ROOT / name, name)
        bundle.write(ROOT / "LICENSE", "AGENT-LICENSE.txt")
        bundle.write(output / "build.json", "build.json")
    print("Verified editor:", BINARY)
    print("Package:", archive)
