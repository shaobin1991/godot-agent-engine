"""Build the offline Windows runtime ZIP after the serial release gates pass."""

import hashlib
import json
import os
import re
import subprocess
import shutil
import tempfile
import sys
import zipfile
from pathlib import Path

from runtime_projects import ARTIFACTS
from verify_release import RELEASE_BINARIES, inputs, release_ready
import companion

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "agent"
OUTPUT = ARTIFACTS / "release-package"


def project_files():
    """Select tracked runtime inputs without picking up local notes or generated files."""
    extensions = {"tools": ".py", "workers": ".gd", "api": ".json", "docs": ".md", "examples": ".json"}
    allowed = {"agent/workers/preview_override.cfg", "agent/release/version.json"}
    allowed.update("agent/release/" + name for name in ("README.md", "README.zh.md", "NOTES.md", "NOTES.zh.md"))
    tracked = subprocess.check_output(["git", "ls-files", "-z", "--", "agent"], cwd=ROOT)
    for relative in tracked.decode("utf-8").split("\0"):
        path = Path(relative)
        if relative in allowed or (len(path.parts) == 3 and extensions.get(path.parts[1]) == path.suffix):
            source = ROOT / path
            if source.resolve(strict=True) != source:
                raise RuntimeError("Redirected package input: " + relative)
            yield source


def contents(name, source):
    data = source.read_bytes()
    if name in {"README.md", "README.zh.md"}:
        return data.replace(b"(../docs/", b"(agent/docs/")
    if name.startswith("agent/docs/") and name.endswith(".md"):
        # Native sources are only available in the source checkout.
        return re.sub(rb"\[([^\]\n]+)\]\(\.\./\.\./((?:core|main|modules|platform)/[^)]+)\)",
                      rb"\1 (`\2`)", data)
    return data


def main():
    version = json.loads((AGENT / "release/version.json").read_text(encoding="utf-8"))
    report = json.loads((ARTIFACTS / "release-checks/verification.json").read_text(encoding="utf-8"))
    if not release_ready(report, inputs()):
        raise RuntimeError("Run verify_release.py against the current runtime inputs before packaging")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    # Never include leftovers from a previous package or a different Python ABI.
    with tempfile.TemporaryDirectory(dir=OUTPUT) as folder:
        wheels = Path(folder) / "wheelhouse"
        wheels.mkdir()
        subprocess.run([sys.executable, "-m", "pip", "download", "--only-binary=:all:", "--dest", str(wheels),
                        "-r", str(AGENT / "requirements-agent-lock.txt")], check=True)
        stage = Path(folder) / "mcp"
        stage_mcp(stage, OUTPUT / "npm-audit.json")
        if not release_ready(report, inputs()):
            raise RuntimeError("Release inputs changed during staging")
        build_archive(version, report, wheels, stage)


def stage_mcp(stage, audit_log):
    # Install only the companion's locked production dependencies in a fresh directory.
    for name, source in companion.sources().items():
        target = stage / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    npm = "npm.cmd" if os.name == "nt" else "npm"
    env = dict(os.environ)
    env.pop("NODE_TLS_REJECT_UNAUTHORIZED", None)
    subprocess.run([npm, "ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund"],
                   cwd=stage, env=env, check=True)
    audit = subprocess.run([npm, "audit", "--omit=dev", "--json"], cwd=stage, env=env,
                           capture_output=True, text=True)
    audit_log.write_text(audit.stdout, encoding="utf-8")
    if audit.returncode:
        raise RuntimeError("npm audit did not pass. Inspect " + str(audit_log))


def build_archive(version, report, wheels, stage):
    files = {}
    def add(source, relative=None):
        source = Path(source)
        if source.is_symlink(): raise RuntimeError("Release source must not be a symlink: " + str(source))
        files[relative or source.relative_to(ROOT).as_posix()] = source
    for name in ["LICENSE.txt","COPYRIGHT.txt","AUTHORS.md","setup-release.bat"]: add(ROOT/name)
    add(AGENT/"release/README.md","README.md")
    add(AGENT/"release/README.zh.md","README.zh.md")
    for source in project_files():
        add(source)
    for name in ["README.md","README.zh.md","LICENSE","baseline.json","requirements-agent.txt","requirements-agent-lock.txt"]:
        add(AGENT/name)
    add(AGENT / "mcp/servers.example.json")
    for source in stage.rglob("*"):
        relative = source.relative_to(stage)
        if source.is_file() and ".bin" not in relative.parts:
            add(source, "agent/mcp/unified/" + relative.as_posix())
    for name in RELEASE_BINARIES:
        add(ROOT/"bin"/name)
    for source in wheels.glob("*.whl"): add(source,"wheelhouse/"+source.name)
    editor_version = subprocess.check_output([str(ROOT/"bin/godot.windows.editor.x86_64.agent_editor.exe"),"--version"],text=True).strip()
    native_version = subprocess.check_output([str(ROOT/"bin/godot.windows.template_debug.x86_64.agent.exe"),"--version"],text=True).strip()
    if editor_version != native_version: raise RuntimeError("Editor and native service versions differ")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if not editor_version.endswith("." + commit[:9]):
        raise RuntimeError("Rebuild both executables from the current engine commit")
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
        raise RuntimeError("Package a clean engine checkout so the source revision is reproducible")
    manifest = dict(**version, source_commit=commit,
                    engine_version=editor_version,
                    source_dirty=False,
                    files_sha256={n:hashlib.sha256(contents(n,p)).hexdigest() for n,p in sorted(files.items())},
                    regression_checks=[dict(name=c["name"],status=c["status"]) for c in report["checks"]])
    archive = OUTPUT / ("godot-agent-engine-"+version["version"]+"-windows-x86_64.zip")
    prefix = "godot-agent-engine/"
    pending = stage.parent / archive.name
    with zipfile.ZipFile(pending,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as bundle:
        for relative,source in sorted(files.items()): bundle.writestr(prefix+relative,contents(relative,source))
        bundle.writestr(prefix+"release-manifest.json",json.dumps(manifest,indent=2)+"\n")
    with zipfile.ZipFile(pending) as bundle:
        if bundle.testzip() is not None: raise RuntimeError("ZIP CRC validation failed")
        for name,expected in manifest["files_sha256"].items():
            if hashlib.sha256(bundle.read(prefix+name)).hexdigest()!=expected:raise RuntimeError("ZIP hash differs: "+name)
    if not release_ready(report, inputs()):
        raise RuntimeError("Release inputs changed while writing archive")
    digest=hashlib.sha256(pending.read_bytes()).hexdigest()
    pending.replace(archive)
    archive.with_suffix(".zip.sha256").write_text(digest+"  "+archive.name+"\n",encoding="ascii")
    print("Verified runtime package:",archive,"bytes:",archive.stat().st_size,flush=True)


if __name__ == "__main__":
    main()
