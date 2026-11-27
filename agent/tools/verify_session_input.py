"""Check cold GUI imports and frame-delivered pointer input in private scene sessions."""

import json
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from import_settings import deferred_gui_import
from project_files import collect
from runtime_projects import ROOT
from scene_sessions import EDITOR, SceneSessions
from verify_offscreen import WindowObserver


def verify_cleanup_failures():
    class Session:
        def __init__(self, identity, fail):
            self.identity, self.fail = identity, fail
            self.state = "ready"
            self.output = Path(".")
            self.control = SimpleNamespace(stopped=threading.Event())

        def close(self):
            self.state = "closed"
            if self.fail:
                raise RuntimeError("Playback cleanup failed after terminating the worker")

    for all_sessions in [False, True]:
        manager = SceneSessions()
        failed, healthy = Session("failed", True), Session("healthy", False)
        manager.sessions = {s.identity: s for s in [failed, healthy]}
        try:
            manager.close_all() if all_sessions else manager.close("failed")
        except RuntimeError:
            pass
        else:
            raise AssertionError("Cleanup failure was hidden")
        assert "failed" not in manager.sessions, "Closed worker retained a session slot"
        if all_sessions:
            assert not manager.sessions and healthy.state == "closed", "Failure skipped another worker"
        else:
            manager.close("healthy")


def verify():
    verify_cleanup_failures()
    observers = []
    original = subprocess.Popen

    def observed(*args, **kwargs):
        process = original(*args, **kwargs)
        assert kwargs.get("creationflags", 0) & 4
        observers.append(WindowObserver(process.pid))
        return process

    with tempfile.TemporaryDirectory(prefix="session-input-", dir=ROOT / "artifacts") as folder:
        project = Path(folder) / "project"
        project.mkdir()
        override = project / "project.godot"
        for previous in [b"config_version=5\n", b'[application]\nconfig/name="Preserved"\n']:
            override.write_bytes(previous)
            try:
                with deferred_gui_import(project):
                    assert b'theme/custom_font=""' in override.read_bytes()
                    raise RuntimeError("failed import")
            except RuntimeError:
                pass
            assert override.read_bytes() == previous
        shutil.copyfile(ROOT.parent / "thirdparty/fonts/OpenSans_SemiBold.woff2", project / "font.woff2")
        (project / "project.godot").write_text(
            'config_version=5\n[application]\nrun/main_scene="res://main.tscn"\n'
            '[gui]\ntheme/custom_font="res://font.woff2"\n'
            "[display]\nwindow/size/viewport_width=320\nwindow/size/viewport_height=180\n"
            '[rendering]\nrenderer/rendering_method="gl_compatibility"\n',
            encoding="utf-8",
        )
        (project / "state.gd").write_text(
            "extends Control\nvar clicks = 0\nvar motions = []\nvar held_playback\nfunc _ready():\n"
            "\t$Button.pressed.connect(func(): clicks += 1)\n"
            "\tvar player=AudioStreamPlayer.new()\n\tvar stream=AudioStreamWAV.new()\n"
            "\tstream.mix_rate=48000\n\tstream.format=AudioStreamWAV.FORMAT_16_BITS\n"
            "\tvar data=PackedByteArray()\n\tdata.resize(96000)\n\tdata.fill(1)\n\tstream.data=data\n"
            "\tplayer.stream=stream\n\tadd_child(player)\n\tplayer.play()\n\theld_playback=player.get_stream_playback()\n"
            "func _input(event):\n\tif event is InputEventMouseMotion: motions.append([event.position.x,event.position.y,event.button_mask])\n",
            encoding="utf-8",
        )
        (project / "main.tscn").write_text(
            '[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://state.gd" id="1"]\n'
            '[node name="Root" type="Control"]\nlayout_mode=3\nanchors_preset=15\nanchor_right=1.0\nanchor_bottom=1.0\nscript=ExtResource("1")\n'
            '[node name="Button" type="Button" parent="."]\noffset_left=32.0\noffset_top=32.0\n'
            'offset_right=160.0\noffset_bottom=80.0\ntext="Native click"\n',
            encoding="utf-8",
        )
        source = collect(project, False)
        manager = SceneSessions()
        try:
            with patch("owned_process.subprocess.Popen", observed):
                opened = manager.open(project, "res://main.tscn", rendering=True, editor=EDITOR)
                session = manager.get(opened["session_id"])

                def call(operation, **params):
                    return session.call(operation, params)[0]

                def rejected(operation, **params):
                    try:
                        call(operation, **params)
                    except RuntimeError:
                        return
                    raise AssertionError("Invalid pointer or snapshot operation succeeded")

                root = call("find", path=".")["handle"]
                call("capture")
                rejected("pointer", x=-1, y=40, pressed=True)
                rejected("pointer", x=64, y=40, pressed=1)
                rejected("pointer", x=64, y=40, pressed=True, button=4)
                call("pointer", x=64, y=40, pressed=True)
                rejected("snapshot_create")
                call("step", steps=1)
                rejected("snapshot_create")
                assert call("get", handle=root, properties=["clicks"])["properties"]["clicks"] == 0
                rejected("pointer", x=64, y=40, button=1)
                call("pointer", x=200, y=100)
                call("pointer", x=64, y=40)
                call("step", steps=1)
                motions = call("get", handle=root, properties=["motions"])["properties"]["motions"]
                assert motions[-2:] == [
                    [200, 100, {"$type": "Int64", "value": "1"}],
                    [64, 40, {"$type": "Int64", "value": "1"}],
                ], motions
                call("pointer", x=64, y=40, pressed=False)
                call("step", steps=1)
                assert call("get", handle=root, properties=["clicks"])["properties"]["clicks"] == 1
                call("snapshot_create")
                assert collect(project, False) == source
        finally:
            manager.close_all()
            for observer in observers:
                observer.close()
        assert session.shutdown["audio_playbacks_released"] == 1
        assert all(
            not observer.visible and not any(e["event"] in (3, 0x8002, 0x8005) for e in observer.events)
            for observer in observers
        )
        report = {
            "passed": True,
            "editor_sha256": opened["editor_sha256"],
            "processes": len(observers),
            "checks": [
                "cold default font import",
                "override restoration on failure",
                "native Button press/hold/release",
                "ordered held-button motion within one step",
                "private audio playback shutdown",
                "invalid pointer rejection",
                "pointer snapshot boundary",
                "source isolation",
                "no visible/focused window",
            ],
        }
        (ROOT / "artifacts/session-input-verification.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report))


if __name__ == "__main__":
    verify()
