"""Prepare/import a candidate, then publish under a lease; failures preserve old preview."""

import argparse
import hashlib
import json
import msvcrt
import shutil
import time

from engine_workspace import EngineWorkspace
from owned_process import run as run_owned
from paths import ENGINE_ROOT, PREVIEW_SCENE, PREVIEW_WORKSPACE, PROJECT_SOURCE
from preview_snapshot import collect
from resource_batch import project_lease, require_recovered
from trace_journal import journal
from verify_native import ROOT

SOURCE = PROJECT_SOURCE
STAGE = PREVIEW_WORKSPACE / "project"
EDITOR = ENGINE_ROOT / "bin/godot.windows.editor.x86_64.agent_editor.exe"


def owned(path):
    if path.resolve() != ROOT.resolve() / path.relative_to(ROOT):
        raise RuntimeError("Preview workspace path escapes its fixed location")


def acquire_project():
    owned(STAGE)
    STAGE.parent.mkdir(parents=True, exist_ok=True)
    lease = (STAGE.parent / "project.lock").open("a+b")
    if lease.tell() == 0:
        lease.write(b"0")
        lease.flush()
    lease.seek(0)
    try:
        msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError as error:
        lease.close()
        raise RuntimeError("Game snapshot is in use; close its renderer before refresh") from error
    return lease


def _smoke(candidate):
    import base64

    from visual_client import VISUAL_BINARY

    request = dict(width=320, height=180, scene=PREVIEW_SCENE)
    with EngineWorkspace(VISUAL_BINARY) as worker:
        result = run_owned(
            [
                str(worker.binary),
                "--path",
                str(candidate),
                "--script",
                str(ROOT / "workers/scene_preview.gd"),
                "--rendering-method",
                "gl_compatibility",
                "--rendering-driver",
                "opengl3",
                "--audio-driver",
                "Dummy",
                "--disable-render-loop",
                "--max-fps",
                "60",
            ],
            input=(json.dumps(request) + '\n{"shutdown":true}\n').encode(),
            timeout=45,
            env=worker.env,
        )
    (ROOT / "artifacts/project-candidate-smoke.log").write_bytes(result.stdout)
    frames = [line for line in result.stdout.splitlines() if line.startswith(b"AGENT_PREVIEW:")]
    if result.returncode or b"ERROR:" in result.stdout or len(frames) != 1:
        raise RuntimeError("Candidate scene smoke failed; old published snapshot retained")
    frame = json.loads(frames[0].split(b":", 1)[1])
    if "error" in frame:
        raise RuntimeError("Candidate scene failed: " + frame["error"])
    if hashlib.sha256(base64.b64decode(frame["png"])).hexdigest() != frame["png_sha256"]:
        raise RuntimeError("Candidate PNG hash mismatch")


def prepare(import_with_editor=False, verbose=True):
    with acquire_project(), project_lease(SOURCE) as (_, folder):
        require_recovered(folder)
        result = _prepare(import_with_editor)
    if verbose:
        print("Published", len(result["files_sha256"]), "files;", result["content_sha256"], result["timings_ms"])
    return result


def _prepare(import_with_editor):
    from project_capabilities import REQUIREMENTS, require, require_offscreen
    from visual_client import VISUAL_BINARY

    start = time.perf_counter()
    capability_reports = [require_offscreen(VISUAL_BINARY)]
    if import_with_editor:
        capability_reports.append(require(EDITOR))
        first, second = (item["engine"] for item in capability_reports)
        if (first["hash"], first["string"]) != (second["hash"], second["string"]):
            raise RuntimeError("Runtime/editor version mismatch before refresh; old snapshot retained")
    if not (SOURCE / "project.godot").is_file():
        raise RuntimeError("Configure preview_project in agent/local.json before preparing a project preview")
    candidate = STAGE.parent / "candidate/project"
    backup = STAGE.parent / "previous/project"
    manifest_path = STAGE.parent / "manifest.json"
    temporary = STAGE.parent / "manifest.next.json"
    for path in [candidate, backup, temporary]:
        owned(path)
    if backup.exists():
        raise RuntimeError("Unfinished publication backup exists; inspect before refreshing")
    source_root = SOURCE.resolve()
    workspace = STAGE.parent.resolve()
    if source_root.is_relative_to(workspace) or workspace.is_relative_to(source_root):
        raise RuntimeError("Source project must not overlap the preview workspace")
    files = collect(SOURCE)
    if candidate.exists():
        shutil.rmtree(candidate)
    published = False
    moved_old = False
    old_manifest = manifest_path.read_bytes() if manifest_path.exists() else None
    try:
        copy_start = time.perf_counter()
        journal.emit("copy")
        for name, h in files.items():
            target = candidate / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SOURCE / name, target)
            if hashlib.sha256(target.read_bytes()).hexdigest() != h:
                raise RuntimeError("Source changed during copy: " + name)
        shutil.copy2(ROOT / "workers/preview_override.cfg", candidate / "override.cfg")
        copy_ms = (time.perf_counter() - copy_start) * 1000
        import_start = time.perf_counter()
        if import_with_editor:
            journal.emit("import")
            imported = candidate / ".godot/imported"
            owned(imported)
            if imported.exists():
                shutil.rmtree(imported)
            with EngineWorkspace(EDITOR) as worker:
                result = run_owned(
                    [str(worker.binary), "--headless", "--editor", "--path", str(candidate), "--import"],
                    timeout=120,
                    env=worker.env,
                )
            (ROOT / "artifacts/project-import.log").write_bytes(result.stdout)
            import_log = (ROOT / "artifacts/project-import.log").read_text(encoding="utf-8", errors="replace")
            if result.returncode or "ERROR:" in import_log or "Scan thread aborted" in import_log:
                raise RuntimeError(
                    "Candidate import failed; old snapshot retained; inspect artifacts/project-import.log"
                )
        import_ms = (time.perf_counter() - import_start) * 1000
        smoke_start = time.perf_counter()
        journal.emit("render_validation")
        _smoke(candidate)
        smoke_ms = (time.perf_counter() - smoke_start) * 1000
        if collect(SOURCE, False) != {n: h for n, h in files.items() if not n.startswith(".godot/")}:
            raise RuntimeError("Source changed while preparing candidate; retry; old snapshot retained")
        runtime = collect(candidate)
        manifest = dict(
            default_scene=PREVIEW_SCENE,
            source=str(SOURCE),
            stage=str(STAGE),
            files_sha256=files,
            runtime_files_sha256=runtime,
            source_content_sha256=hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(),
            content_sha256=hashlib.sha256(json.dumps(runtime, sort_keys=True).encode()).hexdigest(),
            required_classes=REQUIREMENTS,
            capabilities=capability_reports,
            compatibility="same-commit editor reimport"
            if import_with_editor
            else "copied imports; scene smoke verified",
            timings_ms=dict(
                copy=round(copy_ms, 3),
                editor_import=round(import_ms, 3),
                scene_smoke=round(smoke_ms, 3),
                total=round((time.perf_counter() - start) * 1000, 3),
            ),
        )
        if import_with_editor:
            manifest["import_editor_sha256"] = hashlib.sha256(EDITOR.read_bytes()).hexdigest()
        temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        if STAGE.exists():
            backup.parent.mkdir(parents=True, exist_ok=True)
            STAGE.rename(backup)
            moved_old = True
        journal.emit("publish")
        candidate.rename(STAGE)
        published = True
        temporary.replace(manifest_path)
        journal.emit("committed")
    except BaseException:
        if published and STAGE.exists():
            shutil.rmtree(STAGE)
        if moved_old:
            backup.rename(STAGE)
        if old_manifest is None:
            if manifest_path.exists():
                manifest_path.unlink()
        else:
            manifest_path.write_bytes(old_manifest)
        raise
    finally:
        if candidate.exists():
            shutil.rmtree(candidate)
        if temporary.exists():
            temporary.unlink()
    if backup.exists():
        shutil.rmtree(backup)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--import-with-editor", action="store_true")
    prepare(parser.parse_args().import_with_editor)
