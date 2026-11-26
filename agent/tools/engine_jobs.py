"""Actual isolated import/render workloads for the adapter's bounded scheduler."""

import base64
import hashlib
import json
import shutil
import tempfile
import uuid
from pathlib import Path

from engine_workspace import EngineWorkspace
from owned_process import run
from paths import validate_preview
from project_files import collect, copy_file, digest
from resource_batch import project_lease, require_recovered, run_engine
from runtime_projects import ROOT
from worker_control import checkpoint, current_job, phase

EDITOR = ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe"
OUTPUT = ROOT / "artifacts/engine-jobs"


def prepare_preview(project, scene, width, height, render=False):
    validate_preview(scene, width, height)
    control = current_job.get()
    identifier = control.data["job_id"] if control is not None else uuid.uuid4().hex
    output = OUTPUT / identifier
    output.mkdir(parents=True)
    if output.resolve() != OUTPUT.resolve() / identifier:
        raise ValueError("Job output escaped its owned directory")
    with EngineWorkspace(EDITOR) as worker:
        with tempfile.TemporaryDirectory(prefix="project-", dir=output) as directory:
            candidate = Path(directory) / "project"
            phase("copy")
            with project_lease(project, wait=True) as (project, folder):
                require_recovered(folder)
                files = collect(project, False)
                for name, expected in files.items():
                    source, target = project / name, candidate / name
                    if source.resolve() != source:
                        raise ValueError("Project contains redirected source files")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    copy_file(source, target)
                    if digest(target) != expected:
                        raise RuntimeError("Project changed during job copy")
                if collect(project, False) != files:
                    raise RuntimeError("Project changed during job copy")
            phase("import")
            run_engine(worker, candidate, "", {}, output / "import.log", True)
            imported = {
                name: value for name, value in collect(candidate).items() if name.startswith(".godot/imported/")
            }
            import_manifest = output / "imported-files.json"
            import_manifest.write_text(json.dumps(imported, sort_keys=True) + "\n", encoding="utf-8")
            result = dict(
                import_status="passed",
                source_content_sha256=hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(),
                editor_sha256=worker.source_sha256,
                imported_files=dict(
                    count=len(imported), manifest=str(import_manifest), manifest_sha256=digest(import_manifest)
                ),
            )
            if render:
                from project_capabilities import require_offscreen

                require_offscreen(worker.binary, project=worker.probe_project, env=worker.env)
                phase("render")
                shutil.copy2(ROOT / "workers/preview_override.cfg", candidate / "override.cfg")
                request = dict(scene=scene, width=width, height=height)
                rendered = run(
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
                    env=worker.env,
                    timeout=45,
                )
                (output / "render.log").write_bytes(rendered.stdout)
                frames = [
                    line.split(b":", 1)[1]
                    for line in rendered.stdout.splitlines()
                    if line.startswith(b"AGENT_PREVIEW:")
                ]
                if rendered.returncode or b"ERROR:" in rendered.stdout or len(frames) != 1:
                    raise RuntimeError("Job rendering failed; inspect its render log")
                frame = json.loads(frames[0])
                if "error" in frame:
                    raise RuntimeError("Job scene failed: " + frame["error"])
                png = base64.b64decode(frame.pop("png"), validate=True)
                if hashlib.sha256(png).hexdigest() != frame["png_sha256"]:
                    raise RuntimeError("Job render PNG hash mismatch")
                image = output / "preview.png"
                image.write_bytes(png)
                result.update(image_path=str(image), image=frame)
            with project_lease(project, wait=True) as (_, folder):
                require_recovered(folder)
                if collect(project, False) != files:
                    raise RuntimeError("Source project changed during job execution")
            checkpoint()
            return result
