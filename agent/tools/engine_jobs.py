"""Actual isolated import/render workloads for the adapter's bounded scheduler."""

import base64
import hashlib
import json
import math
import os
import shutil
import uuid
from pathlib import Path

from engine_workspace import EngineWorkspace, OwnedTemporaryDirectory
from owned_process import run
from paths import validate_preview, validate_scene
from project_files import collect, copy_file, digest
from resource_batch import project_lease, require_recovered, run_engine
from runtime_projects import ARTIFACTS, ROOT
from worker_control import checkpoint, current_job, phase

EDITOR = ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe"
OUTPUT = ARTIFACTS / "engine-jobs"


def context_queries(scene, context):
    if not isinstance(context, dict) or len(json.dumps(context).encode()) > 16000:
        raise ValueError("Saved context requires bounded explicit targets and relatives")
    if "scenes" in context:
        if set(context) - {"scenes", "expected_source_sha256"}:
            raise ValueError("Batch context uses scene-local targets and relatives")
        queries = context["scenes"]
    else:
        if set(context) - {"targets", "ancestors", "children", "expected_source_sha256"}:
            raise ValueError("Unknown single-scene context argument")
        queries = [dict(scene=scene, **{k: v for k, v in context.items() if k != "expected_source_sha256"})]
    if not isinstance(queries, list) or not 1 <= len(queries) <= 8:
        raise ValueError("Saved context requires 1..8 scene selections")
    targets = 0
    seen = set()
    for query in queries:
        if not isinstance(query, dict) or set(query) - {"scene", "targets", "ancestors", "children"}:
            raise ValueError("Invalid saved scene selection")
        path = validate_scene(query.get("scene"))
        key = os.path.normcase(path)
        if key in seen:
            raise ValueError("Combine targets for the same saved scene")
        seen.add(key)
        if not isinstance(query.get("targets"), list) or not 1 <= len(query["targets"]) <= 8:
            raise ValueError("Saved scene selection requires explicit targets")
        for option, maximum, default in [("ancestors", 4, 1), ("children", 8, 0)]:
            value = query.get(option, default)
            if (
                type(value) not in (int, float)
                or not 0 <= value <= maximum
                or not math.isfinite(value)
                or value != int(value)
            ):
                raise ValueError("Saved context ancestors must be 0..4 and children 0..8")
        paths = set()
        for target in query["targets"]:
            if not isinstance(target, dict) or set(target) - {"path", "properties"}:
                raise ValueError("Invalid saved target argument")
            node = target.get("path")
            if (
                not isinstance(node, str)
                or len(node) > 256
                or (
                    node != "."
                    and (
                        any(c in node for c in (":", "\\")) or any(part in {"", ".", ".."} for part in node.split("/"))
                    )
                )
            ):
                raise ValueError("Invalid saved node path")
            if node in paths:
                raise ValueError("Duplicate saved target")
            paths.add(node)
            properties = target.get("properties")
            if properties is not None:
                if not isinstance(properties, list) or len(properties) > 16:
                    raise ValueError("Saved context accepts at most 16 property names per target")
                names = set()
                for name in properties:
                    if not isinstance(name, str) or len(name) > 256 or name in names:
                        raise ValueError("Invalid or duplicate saved property name")
                    names.add(name)
        targets += len(query["targets"])
    if targets > 8:
        raise ValueError("Saved context accepts at most eight targets across all scenes")
    return queries


def check_saved_inputs(candidate, files):
    for name, expected in files.items():
        checkpoint()
        # Native importers regenerate sidecars; authored scene/script/data inputs must remain identical.
        if name.endswith((".import", ".uid")) and name.rsplit(".", 1)[0] in files:
            continue
        path = candidate / name
        if path.resolve() != path or digest(path) != expected:
            raise RuntimeError("Saved source input changed in the private candidate: " + name)


def prepare_preview(project, scene, width, height, render=False, context=None):
    validate_preview(scene, width, height)
    if render and context is not None:
        raise ValueError("Saved source context does not render a scene")
    queries = None if context is None else context_queries(scene, context)
    control = current_job.get()
    identifier = control.data["job_id"] if control is not None else uuid.uuid4().hex
    output = OUTPUT / identifier
    output.mkdir(parents=True)
    if output.resolve() != OUTPUT.resolve() / identifier:
        raise ValueError("Job output escaped its owned directory")
    with EngineWorkspace(EDITOR) as worker:
        with OwnedTemporaryDirectory(prefix="project-", dir=output) as directory:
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
            source_sha256 = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
            if context is not None and context.get("expected_source_sha256", source_sha256) != source_sha256:
                raise RuntimeError("Saved context source version is stale")
            source_hashes = {os.path.normcase(name): value for name, value in files.items()}
            if queries is not None and any(os.path.normcase(q["scene"][6:]) not in source_hashes for q in queries):
                raise ValueError("Saved scene is not present in the source snapshot")
            phase("import")
            run_engine(worker, candidate, "", {}, output / "import.log", True)
            imported = collect(candidate, imported_only=True)
            import_manifest = output / "imported-files.json"
            import_manifest.write_text(json.dumps(imported, sort_keys=True) + "\n", encoding="utf-8")
            result = dict(
                import_status="passed",
                source_content_sha256=source_sha256,
                editor_sha256=worker.source_sha256,
                imported_files=dict(
                    count=len(imported), manifest=str(import_manifest), manifest_sha256=digest(import_manifest)
                ),
            )
            if context is not None:
                check_saved_inputs(candidate, files)
                request = {"scenes": queries} if "scenes" in context else queries[0]
                phase("inspect")
                inspected = run_engine(worker, candidate, "saved_scene_context.gd", request, output / "context.log")
                if inspected.get("status") != "passed":
                    raise RuntimeError("Saved scene context failed: " + json.dumps(inspected))
                check_saved_inputs(candidate, files)
                for selected in inspected.get("scenes", [inspected]):
                    selected.update(
                        source_content_sha256=source_sha256,
                        scene_sha256=source_hashes[os.path.normcase(selected["scene"][6:])],
                        source_freshness="verified_at_completion",
                    )
                inspected.update(source_content_sha256=source_sha256, source_freshness="verified_at_completion")
                result["context"] = inspected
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
