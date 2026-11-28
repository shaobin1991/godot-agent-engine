"""Build the offline Windows runtime ZIP after the serial release gates pass."""

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

from verify_release import inputs

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "agent"
OUTPUT = AGENT / "artifacts/release-package"


def main():
    version = json.loads((AGENT / "release/version.json").read_text(encoding="utf-8"))
    report = json.loads((AGENT / "artifacts/release-checks/verification.json").read_text(encoding="utf-8"))
    if report.get("status") != "passed" or report.get("inputs_sha256") != inputs():
        raise RuntimeError("Run verify_release.py against the current runtime inputs before packaging")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    wheels = OUTPUT / "wheelhouse"
    wheels.mkdir(exist_ok=True)
    subprocess.run([sys.executable,"-m","pip","download","--only-binary=:all:","--dest",str(wheels),
                    "-r",str(AGENT / "requirements-agent-lock.txt")], check=True)
    npm = "npm.cmd" if os.name == "nt" else "npm"
    env = dict(os.environ)
    # Do not inherit development-machine settings that disable TLS verification.
    env.pop("NODE_TLS_REJECT_UNAUTHORIZED", None)
    audit = subprocess.run([npm,"audit","--json"],cwd=AGENT/"mcp",env=env,capture_output=True,text=True)
    (OUTPUT/"npm-audit.json").write_text(audit.stdout,encoding="utf-8")
    if audit.returncode:
        raise RuntimeError("npm audit did not pass; inspect release-package/npm-audit.json")
    package = AGENT / "mcp/node_modules/@coding-solo/godot-mcp/build/index.js"
    if not package.is_file(): raise RuntimeError("Install the pinned Node dependencies first")
    files = {}
    def add(source, relative=None):
        source = Path(source)
        if source.is_symlink(): raise RuntimeError("Release source must not be a symlink: " + str(source))
        files[relative or source.relative_to(ROOT).as_posix()] = source
    for name in ["LICENSE.txt","COPYRIGHT.txt","AUTHORS.md","setup-release.bat"]: add(ROOT/name)
    add(AGENT/"release/README.md","README.md")
    add(AGENT/"release/README.zh.md","README.zh.md")
    for folder in ["tools","workers","api","docs","release","examples"]:
        for source in (AGENT/folder).rglob("*"):
            if source.is_file() and "__pycache__" not in source.parts and source.suffix != ".pyc": add(source)
    for name in ["README.md","README.zh.md","LICENSE","baseline.json","requirements-agent.txt","requirements-agent-lock.txt"]:
        add(AGENT/name)
    for name in ["package.json","package-lock.json","servers.example.json"]: add(AGENT/"mcp"/name)
    for source in (AGENT/"mcp/node_modules").rglob("*"):
        if source.is_file() and ".bin" not in source.relative_to(AGENT/"mcp/node_modules").parts: add(source)
    for name in ["godot.windows.editor.x86_64.agent_editor.exe","godot.windows.editor.x86_64.agent_editor.console.exe",
                 "godot.windows.template_debug.x86_64.agent.exe","godot.windows.template_debug.x86_64.agent.console.exe"]:
        add(ROOT/"bin"/name)
    for source in wheels.glob("*.whl"): add(source,"wheelhouse/"+source.name)
    def contents(name, source):
        data = source.read_bytes()
        return data.replace(b"(../docs/", b"(agent/docs/") if name in {"README.md","README.zh.md"} else data
    editor_version = subprocess.check_output([str(ROOT/"bin/godot.windows.editor.x86_64.agent_editor.exe"),"--version"],text=True).strip()
    native_version = subprocess.check_output([str(ROOT/"bin/godot.windows.template_debug.x86_64.agent.exe"),"--version"],text=True).strip()
    if editor_version != native_version: raise RuntimeError("Editor and native service versions differ")
    manifest = dict(**version, source_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
                    engine_version=editor_version,
                    source_dirty=bool(subprocess.check_output(["git","status","--porcelain"],cwd=ROOT)),
                    files_sha256={n:hashlib.sha256(contents(n,p)).hexdigest() for n,p in sorted(files.items())},
                    regression_checks=[dict(name=c["name"],status=c["status"]) for c in report["checks"]])
    archive = OUTPUT / ("godot-agent-engine-"+version["version"]+"-windows-x86_64.zip")
    prefix = "godot-agent-engine/"
    with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as bundle:
        for relative,source in sorted(files.items()): bundle.writestr(prefix+relative,contents(relative,source))
        bundle.writestr(prefix+"release-manifest.json",json.dumps(manifest,indent=2)+"\n")
    with zipfile.ZipFile(archive) as bundle:
        if bundle.testzip() is not None: raise RuntimeError("ZIP CRC validation failed")
        for name,expected in manifest["files_sha256"].items():
            if hashlib.sha256(bundle.read(prefix+name)).hexdigest()!=expected:raise RuntimeError("ZIP hash differs: "+name)
    digest=hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(digest+"  "+archive.name+"\n",encoding="ascii")
    print("Verified runtime package:",archive,"bytes:",archive.stat().st_size,flush=True)


if __name__ == "__main__":
    main()
