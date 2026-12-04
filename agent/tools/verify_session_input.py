"""Check cold GUI imports and frame-delivered pointer input in private scene sessions."""

import asyncio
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
from verify_mcp import session as mcp_session
from verify_mcp import tool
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


async def verify_wheel_mcp(project):
    async with mcp_session(forbid_native=True) as (client, _):
        opened = await tool(
            client, "engine_session_open", project_path=str(project), scene="res://main.tscn", rendering=True
        )
        identity = opened["session_id"]

        async def call(operation, **params):
            return await tool(client, "engine_session_call", session_id=identity, operation=operation, params=params)

        try:
            root = (await call("find", path="."))["handle"]
            scroll = (await call("find", path="Scroll"))["handle"]
            await call("capture")
            await call("pointer", x=220, y=80, wheel="down")
            sampled = await call("observe", steps=1, inspect=[dict(handle=scroll, properties=["scroll_vertical"])])
            assert sampled["state"][0]["properties"]["scroll_vertical"] > 0, sampled
            for _ in range(64):
                await call("pointer", x=220, y=80, wheel="up")
            failed = await client.call_tool(
                "engine_session_call",
                dict(session_id=identity, operation="pointer", params=dict(x=220, y=80, wheel="down")),
            )
            assert failed.isError, failed
            await call("step", steps=1)
            assert (await call("get", handle=root, properties=["mouse_mask"]))["properties"]["mouse_mask"] == 0
            await call("set", handle=root, property="wheels", value=[])
            await call("snapshot_create")
        finally:
            await tool(client, "engine_session_control", operation="close", session_id=identity)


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
            "extends Control\nvar clicks = 0\nvar motions = []\nvar wheels = []\nvar held_playback\n"
            "var mouse_mask: int:\n\tget: return Input.get_mouse_button_mask()\nfunc _ready():\n"
            "\t$Button.pressed.connect(func(): clicks += 1)\n"
            "\tvar player=AudioStreamPlayer.new()\n\tvar stream=AudioStreamWAV.new()\n"
            "\tstream.mix_rate=48000\n\tstream.format=AudioStreamWAV.FORMAT_16_BITS\n"
            "\tvar data=PackedByteArray()\n\tdata.resize(96000)\n\tdata.fill(1)\n\tstream.data=data\n"
            "\tplayer.stream=stream\n\tadd_child(player)\n\tplayer.play()\n\theld_playback=player.get_stream_playback()\n"
            "func _input(event):\n\tif event is InputEventMouseMotion: motions.append([event.position.x,event.position.y,event.button_mask])\n"
            "\tif event is InputEventMouseButton and event.button_index >= 4:\n"
            "\t\twheels.append([event.button_index,event.factor,event.button_mask,event.pressed])\n",
            encoding="utf-8",
        )
        (project / "main.tscn").write_text(
            '[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://state.gd" id="1"]\n'
            '[node name="Root" type="Control"]\nlayout_mode=3\nanchors_preset=15\nanchor_right=1.0\nanchor_bottom=1.0\nscript=ExtResource("1")\n'
            '[node name="Button" type="Button" parent="."]\noffset_left=32.0\noffset_top=32.0\n'
            'offset_right=160.0\noffset_bottom=80.0\ntext="Native click"\n'
            '[node name="Scroll" type="ScrollContainer" parent="."]\noffset_left=180.0\noffset_top=20.0\n'
            "offset_right=310.0\noffset_bottom=160.0\n"
            '[node name="Content" type="Control" parent="Scroll"]\ncustom_minimum_size=Vector2(800,800)\n',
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
                call("pointer", x=64, y=40, pressed=True, button=1)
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
                for button in [1, 2, 3]:
                    call("pointer", x=240, y=120, pressed=True, button=button)
                    call("pointer", x=241, y=120)
                    call("step", steps=1)
                    motion = call("get", handle=root, properties=["motions"])["properties"]["motions"][-1]
                    assert motion[2] == {"$type": "Int64", "value": str(1 << (button - 1))}, motion
                    call("pointer", x=240, y=120, pressed=False, button=button)
                    call("pointer", x=241, y=120)
                    call("step", steps=1)
                    motion = call("get", handle=root, properties=["motions"])["properties"]["motions"][-1]
                    assert motion[2] == {"$type": "Int64", "value": "0"}, motion
                scroll = call("find", path="Scroll")["handle"]
                call("capture")
                for options in [
                    dict(wheel="bad"),
                    dict(wheel="down", pressed=True),
                    dict(wheel="down", button=1),
                    dict(factor=1),
                    dict(wheel="down", factor=True),
                    dict(wheel="down", factor=0),
                    dict(wheel="down", factor=11),
                ]:
                    rejected("pointer", x=220, y=80, **options)
                before_wheel = call("status")
                call("pointer", x=220, y=80, wheel="down", factor=2)
                assert call("get", handle=root, properties=["wheels"])["properties"]["wheels"] == []
                rejected("snapshot_create")
                assert call("status")["logical_tick"] == before_wheel["logical_tick"]
                call("step", steps=1)
                down = call("get", handle=scroll, properties=["scroll_vertical"])["properties"]["scroll_vertical"]
                assert down > 0, down
                call("pointer", x=220, y=80, wheel="up", factor=2)
                call("pointer", x=220, y=80, wheel="right", factor=0.5)
                call("step", steps=1)
                position = call("get", handle=scroll, properties=["scroll_vertical", "scroll_horizontal"])["properties"]
                assert position["scroll_vertical"] < down and position["scroll_horizontal"] > 0, position
                call("pointer", x=220, y=80, pressed=True, button=1)
                call("pointer", x=220, y=80, wheel="left")
                call("pointer", x=221, y=80)
                call("step", steps=1)
                wheels = call("get", handle=root, properties=["wheels"])["properties"]["wheels"]
                assert wheels == [
                    [{"$type": "Int64", "value": str(button)}, factor, {"$type": "Int64", "value": str(mask)}, pressed]
                    for button, factor, mask in [(5, 2, 0), (4, 2, 0), (7, 0.5, 0), (6, 1, 1)]
                    for pressed in [True, False]
                ], wheels
                assert call("get", handle=root, properties=["mouse_mask"])["properties"]["mouse_mask"] == 1
                call("pointer", x=220, y=80, pressed=False, button=1)
                call("pointer", x=221, y=80)
                call("step", steps=1)
                assert call("get", handle=root, properties=["wheels"])["properties"]["wheels"] == wheels
                motion = call("get", handle=root, properties=["motions"])["properties"]["motions"][-1]
                assert motion[2] == {"$type": "Int64", "value": "0"}, motion
                assert call("get", handle=root, properties=["mouse_mask"])["properties"]["mouse_mask"] == 0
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
        asyncio.run(verify_wheel_mcp(project))
        assert collect(project, False) == source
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
                "explicit JSON button indices 1..3 deliver integer masks and release without replay",
                "four-direction wheel factors, real ScrollContainer movement and held-mask preservation",
                "MCP wheel delivery, observe integration and shared queue capacity",
                "pointer snapshot boundary",
                "source isolation",
                "no visible/focused window",
            ],
        }
        (ROOT / "artifacts/session-input-verification.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report))


if __name__ == "__main__":
    verify()
