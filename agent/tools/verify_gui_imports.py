"""Check shared cold GUI imports, restored settings and rejection of invalid fonts."""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

import prepare_project_preview as preview
from engine_jobs import prepare_preview
from import_settings import deferred_gui_import
from project_files import collect
from resource_batch import transact
from runtime_projects import ROOT
from scene_sessions import EDITOR, SceneSessions
from verify_offscreen import WindowObserver

SCENE = '[gd_scene format=3]\n[node name="Root" type="Control"]\n'


def rejected(action):
    try:
        action()
    except RuntimeError:
        return
    raise AssertionError("Invalid GUI configuration was accepted")


def main():
    observers = []
    popen = subprocess.Popen

    def observed(*args, **kwargs):
        process = popen(*args, **kwargs)
        assert kwargs.get("creationflags", 0) & 4
        observers.append(WindowObserver(process.pid))
        return process

    try:
        with tempfile.TemporaryDirectory(prefix="gui-import-", dir=ROOT / "artifacts") as temporary:
            folder = Path(temporary).resolve()
            settings_project = folder / "settings"
            settings_project.mkdir()
            settings_file = settings_project / "project.godot"
            for key in [
                "theme/custom_font.windows",
                '"theme/custom_font.windows"',
                '"theme/custom.windows"',
            ]:
                original = ("config_version=5\n[gui]\n" + key + '="res://gui-resource"\n').encode()
                settings_file.write_bytes(original)
                with deferred_gui_import(settings_project):
                    canonical = key.strip('"').encode()
                    assert canonical + b'=""\n' in settings_file.read_bytes()
                assert settings_file.read_bytes() == original
            project = folder / "source"
            project.mkdir()
            settings = (
                'config_version=5\n[gui]\ntheme/custom_font="res://font.woff2"\n'
                '"theme/custom_font.windows"="res://font.woff2"\n'
                '[rendering]\nrenderer/rendering_method="gl_compatibility"\n'
            )
            (project / "project.godot").write_text(settings, encoding="utf-8")
            (project / "preview.tscn").write_text(SCENE, encoding="utf-8")
            shutil.copyfile(ROOT.parent / "thirdparty/fonts/OpenSans_SemiBold.woff2", project / "font.woff2")
            before = collect(project, False)
            with patch("owned_process.subprocess.Popen", observed):
                imported = prepare_preview(project, "res://preview.tscn", 320, 180)
                assert imported["import_status"] == "passed" and imported["imported_files"]["count"] > 0
                assert collect(project, False) == before
                published = transact(project, [dict(resource="res://published.tscn", content=SCENE)], EDITOR)
                assert published["status"] == "committed"
                after = collect(project, False)
                assert all(after[name] == value for name, value in before.items())
                before = after
                workspace = folder / "preview"
                with patch.multiple(
                    preview,
                    SOURCE=project,
                    PREVIEW_WORKSPACE=workspace,
                    STAGE=workspace / "project",
                    PREVIEW_SCENE="res://preview.tscn",
                ):
                    preview.prepare(True, verbose=False)
                    manifest = (workspace / "manifest.json").read_bytes()
                    snapshot = collect(workspace / "project")
                    missing = folder / "missing"
                    shutil.copytree(project, missing)
                    (missing / "font.woff2").unlink()
                    missing_before = collect(missing, False)
                    rejected(lambda: prepare_preview(missing, "res://preview.tscn", 320, 180))
                    rejected(lambda: transact(missing, [dict(resource="res://rejected.tscn", content=SCENE)], EDITOR))
                    manager = SceneSessions()
                    try:
                        rejected(lambda: manager.open(missing, "res://preview.tscn"))
                        assert not manager.list()["sessions"]
                    finally:
                        manager.close_all()
                    with patch.object(preview, "SOURCE", missing):
                        rejected(lambda: preview.prepare(True, verbose=False))
                    assert (workspace / "manifest.json").read_bytes() == manifest
                    assert collect(workspace / "project") == snapshot
                    assert collect(missing, False) == missing_before
                assert collect(project, False) == before and not (project / ".godot").exists()
    finally:
        for observer in observers:
            observer.close()
    assert all(
        not observer.visible and not any(e["event"] in (3, 0x8002, 0x8005) for e in observer.events)
        for observer in observers
    )
    report = dict(
        status="passed",
        checks=[
            "cold GUI import across jobs, transactions and preview refresh",
            "original settings restored before normal configuration validation",
            "missing fonts rejected by jobs, transactions, sessions and refresh",
            "failed refresh retains the previous published snapshot",
            "source files and caches isolated; no visible/focused windows",
        ],
        processes=len(observers),
    )
    (ROOT / "artifacts/gui-import-verification.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
