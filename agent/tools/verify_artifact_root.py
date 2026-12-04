"""Exercise external runtime storage without changing installation artifacts."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def inventory(folder):
    return {
        str(path.relative_to(folder)): (path.stat().st_size, path.stat().st_mtime_ns)
        for path in folder.rglob("*")
        if path.is_file()
    }


def main():
    with tempfile.TemporaryDirectory(prefix="agent-artifact-check-") as temporary:
        base = Path(temporary).resolve()
        installation = base / "installation"
        agent = installation / "agent"
        for name in ["tools", "workers", "api"]:
            shutil.copytree(ROOT / name, agent / name, ignore=shutil.ignore_patterns("__pycache__"))
        binary = ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe"
        (installation / "bin").mkdir()
        shutil.copyfile(binary, installation / "bin" / binary.name)
        unowned = base / "unowned"
        unowned.mkdir()
        (unowned / "keep").write_text("unrelated", encoding="utf-8")
        environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        environment.pop("GODOT_AGENT_WORKER_ROOT", None)
        for invalid in ["", "relative", str(unowned), str(agent), str(base)]:
            result = subprocess.run(
                [sys.executable, "-c", "import runtime_projects"],
                cwd=agent / "tools",
                env={**environment, "GODOT_AGENT_ARTIFACT_ROOT": invalid},
                capture_output=True,
                timeout=30,
            )
            assert result.returncode and b"ValueError" in result.stderr, result.stderr
        assert (unowned / "keep").read_text(encoding="utf-8") == "unrelated"
        artifacts = base / "runtime"
        environment["GODOT_AGENT_ARTIFACT_ROOT"] = str(artifacts)
        before = inventory(installation)
        for name in ["verify_runtime_projects", "verify_development_workflow", "verify_resource_batch"]:
            result = subprocess.run(
                [sys.executable, str(agent / "tools" / (name + ".py"))],
                env=environment,
                capture_output=True,
                timeout=600,
            )
            print(name, result.returncode, flush=True)
            if result.returncode and (artifacts / "mcp-adapter.stderr.log").is_file():
                print((artifacts / "mcp-adapter.stderr.log").read_text(encoding="utf-8"), flush=True)
            assert result.returncode == 0, result.stdout + result.stderr
        code = r"""
from pathlib import Path
from engine_jobs import prepare_preview
from paths import PROJECT_SOURCE, PREVIEW_SCENE
from prepare_project_preview import prepare
from project_visual_client import ProjectVisualClient
result = prepare_preview(PROJECT_SOURCE, PREVIEW_SCENE, 320, 180, render=True)
assert Path(result['image_path']).is_file()
prepare(import_with_editor=True, verbose=False)
client = ProjectVisualClient()
try:
    response, png = client.preview(width=320, height=180)
    assert png.startswith(b'\x89PNG')
finally:
    client.close()
"""
        environment["GODOT_AGENT_CONFIG"] = str(artifacts / "verification/preview/preview-config.json")
        result = subprocess.run(
            [sys.executable, "-c", code], cwd=agent / "tools", env=environment, capture_output=True, timeout=600
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert inventory(installation) == before, "Installation files changed"
        for name in ["engine-workers", "engine-jobs", "scene-sessions", "resource-sets", "runtime", "verification"]:
            assert (artifacts / name).is_dir(), name
        assert not list((artifacts / "engine-workers").glob("worker-*"))
        print(json.dumps(dict(status="passed", installation_artifacts_unchanged=True)), flush=True)


if __name__ == "__main__":
    main()
