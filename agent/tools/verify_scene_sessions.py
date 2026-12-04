"""Exercise real scene lifetimes, resource export, declared rollback and offscreen pixels."""

import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from project_files import collect
from resource_batch import transact
from rpc_process import RPCProcess
from runtime_projects import ROOT
from scene_fixture import prepare
from scene_sessions import EDITOR, SceneSessions
from verification_workers import isolated_workers, worker_parent
from verify_mcp import session as mcp_session
from verify_mcp import tool
from verify_offscreen import WindowObserver
from verify_visual import pixels
from worker_control import JobCancelled


def rejected(function, message=None):
    try:
        function()
    except (ValueError, RuntimeError, TimeoutError) as error:
        if message:
            assert message in str(error), error
        return
    raise AssertionError("Invalid scene operation succeeded")


def tagged(kind, *values):
    return {"$type": kind, "values": list(values)}


def verify(editor):
    manager = SceneSessions()
    observers = []
    original = subprocess.Popen

    def observed(*args, **kwargs):
        process = original(*args, **kwargs)
        assert kwargs.get("creationflags", 0) & 4
        observers.append(WindowObserver(process.pid))
        return process

    measurements = {}
    with tempfile.TemporaryDirectory(prefix="scene-regression-", dir=ROOT / "artifacts") as folder:
        blocked = RPCProcess([sys.executable, "-c", "import time; time.sleep(10)"], Path(folder) / "blocked.log")
        started = time.monotonic()
        rejected(lambda: blocked.call("blocked", {"payload": "x" * 60000}, timeout=0.1), "timed out")
        assert time.monotonic() - started < 5 and blocked.process.poll() is not None
        assert all(not thread.is_alive() for thread in blocked.threads)
        project = prepare(Path(folder) / "project")
        source = collect(project, False)
        try:
            with patch("owned_process.subprocess.Popen", observed):
                started = time.perf_counter()
                opened = manager.open(project, "res://world.tscn", rendering=True, editor=editor)
                measurements["open_seconds"] = time.perf_counter() - started
                session = manager.get(opened["session_id"])

                def call(operation, **params):
                    return session.call(operation, params)[0]

                def find(path):
                    return call("find", path=path)["handle"]

                def get(handle, *names):
                    return call("get", handle=handle, properties=list(names))["properties"]

                root = find(".")
                added = session.project / "added.gd"
                added.write_text("extends RefCounted\n", encoding="utf-8")
                rejected(lambda: call("snapshot_create"), "code changed")
                added.unlink()
                assert get(root, "counter", "runtime_counter") == {"counter": 0, "runtime_counter": 0}
                assert get(root, "runtime_owner_null")["runtime_owner_null"]
                rejected(lambda: call("find", path="../"))
                rejected(lambda: call("step", steps=0))
                rejected(lambda: call("step", steps=601))
                rejected(lambda: call("step", steps=1, delta=1 / 30))
                rejected(lambda: call("set", handle=root, property="script", value=None))
                rejected(lambda: call("set", handle=root, property="point", value=tagged("Vector3", 1, 2, 1e7)))
                call("set", handle=root, property="point", value=tagged("Vector3", 4, 5, 6))
                assert get(root, "point")["point"] == tagged("Vector3", 4, 5, 6)
                call(
                    "set",
                    handle=root,
                    property="runtime_counter",
                    value={"$type": "Int64", "value": "9007199254740993"},
                )
                assert get(root, "runtime_counter")["runtime_counter"]["value"] == "9007199254740993"
                call("set", handle=root, property="runtime_counter", value=0)
                link = find("World2D/Ball2D")
                call("set", handle=root, property="links", value=[{"$type": "Object", "handle": link}])
                assert get(root, "links")["links"] == [{"$type": "Object", "handle": link}]
                created = call("create_node", **{"class": "Node2D", "name": "Created"})["handle"]
                child = call("create_node", **{"class": "Node2D", "name": "Child", "parent": created})["handle"]
                call("reparent", handle=child, parent=root)
                call("free_node", handle=created)
                rejected(lambda: get(created, "name"), "handle")
                call("release_handle", handle=child)
                rejected(lambda: get(child, "name"), "handle")
                assert find("Child") != child

                material = call("create_resource", **{"class": "StandardMaterial3D"})["handle"]
                call("set", handle=material, property="albedo_color", value=tagged("Color", 0, 1, 0, 1))
                exported = call("export_resource", handle=material, format="res")
                assert exported["encoding"] == "base64" and exported["class"] == "StandardMaterial3D"
                call("release_resource", handle=material)
                rejected(lambda: get(material, "albedo_color"), "handle")
                # Publish the actual in-memory binary export through the existing validated transaction.
                transaction = transact(
                    project,
                    [
                        dict(
                            resource="res://created.res",
                            content=exported["content"],
                            encoding="base64",
                            expected_sha256=None,
                        )
                    ],
                    editor=editor,
                )
                assert (project / "created.res").is_file(), transaction
                source = collect(project, False)

                first, png = session.call("capture", {"inspect": [{"handle": root, "properties": ["counter"]}]})
                width, height, pixel = pixels(png)
                assert (width, height) == (320, 180) and pixel(25, 25) == (61, 214, 160)
                assert first["physics_frames"] == 0
                call("input", action="move_right", pressed=True)
                call("step", steps=7)
                pressed = get(root, "counter", "presses")
                assert pressed == {"counter": 7, "presses": 1}, pressed
                marker = find("Overlay/Marker")
                moving = get(marker, "position")["position"]["values"][0]
                assert moving > 16
                fields = ["runtime_counter", "links", "presses", "releases", "ui_releases", "contacts", "guarded_value"]
                held = call("snapshot_create", properties=[dict(handle=root, properties=fields)])
                call("step", steps=3)
                held_expected = get(root, "counter", "presses", "releases", "ui_releases")
                assert held_expected == dict(counter=10, presses=1, releases=0, ui_releases=0)
                call("input", action="move_right", pressed=False)
                call("step", steps=1)
                root = call("snapshot_restore", snapshot_id=held["snapshot_id"])["root"]["handle"]
                call("step", steps=3)
                assert get(root, "counter", "presses", "releases", "ui_releases") == held_expected
                root = call("snapshot_restore", snapshot_id=held["snapshot_id"])["root"]["handle"]
                call("snapshot_release", snapshot_id=held["snapshot_id"])
                call("input", action="move_right", pressed=False)
                snapshot = call("snapshot_create", properties=[dict(handle=root, properties=fields)])
                call("set", handle=root, property="constructor_spawn", value=True)
                rejected(lambda: call("snapshot_restore", snapshot_id=snapshot["snapshot_id"]), "constructors")
                assert get(root, "counter")["counter"] == 7
                assert not get(root, "ui_held")["ui_held"], "Rejected constructor changed the old scene's input"
                call("set", handle=root, property="constructor_spawn", value=False)
                old_shared = get(root, "shared")["shared"]["handle"]
                call("set", handle=old_shared, property="interpolation_mode", value=2)
                call("step", steps=180)
                expected = get(root, "counter", "runtime_counter", "contacts")
                assert expected["contacts"] >= 1
                body2 = find("World2D/Ball2D")
                body3 = find("World3D/Ball3D")
                positions = [get(body2, "position")["position"], get(body3, "position")["position"]]
                restored = call("snapshot_restore", snapshot_id=snapshot["snapshot_id"])
                root = restored["root"]["handle"]
                assert get(root, "runtime_owner_null")["runtime_owner_null"], "Snapshot changed a dynamic node's owner"
                rejected(lambda: get(old_shared, "interpolation_mode"), "stale")
                assert get(root, "counter", "runtime_counter", "contacts") == {
                    "counter": 7,
                    "runtime_counter": 7,
                    "contacts": 0,
                }
                shared = get(root, "shared")["shared"]["handle"]
                assert get(shared, "interpolation_mode")["interpolation_mode"] == 1
                alias = get(find("Overlay/Marker"), "metadata/shared")["metadata/shared"]["handle"]
                assert alias == shared, "Snapshot broke a shared resource alias"
                assert len(get(root, "links")["links"]) == 1
                call("step", steps=180)
                assert get(root, "counter", "runtime_counter", "contacts") == expected
                for path, expected_position in zip(["World2D/Ball2D", "World3D/Ball3D"], positions):
                    actual = get(find(path), "position")["position"]
                    assert max(abs(a - b) for a, b in zip(actual["values"], expected_position["values"])) < 0.05
                assert session.rpc.logs()["events"]
                assert session.rpc.log_path.read_text().count("AGENT_FIXTURE_READY") == 1

                failed = call(
                    "apply",
                    changes=[
                        dict(handle=root, property="counter", value=999),
                        dict(handle=root, property="guarded_value", value=-1),
                    ],
                )
                assert failed["rolled_back"] and not failed["applied"]
                root = find(".")
                assert get(root, "counter")["counter"] == expected["counter"]
                call("snapshot_release", snapshot_id=snapshot["snapshot_id"])
                rejected(lambda: call("snapshot_restore", snapshot_id=snapshot["snapshot_id"]), "released")

                call("set", handle=find("Overlay"), property="visible", value=False)
                _, png = session.call("capture")
                assert pixels(png)[2](160, 90) == (255, 0, 0)
                mesh = find("World3D/Ball3D/Mesh")
                red = get(mesh, "material_override")["material_override"]["handle"]
                call("set", handle=red, property="albedo_color", value=tagged("Color", 0, 1, 0, 1))
                before = call("status")
                samples = []
                for _ in range(9):
                    started = time.perf_counter()
                    result, png = session.call("capture")
                    samples.append((time.perf_counter() - started) * 1000)
                    assert pixels(png)[2](160, 90) == (0, 255, 0)
                    assert result["physics_frames"] == before["physics_frames"]
                measurements["capture_ms"] = samples
                exported_scene = call("export_scene")
                assert exported_scene["encoding"] == "utf8" and "[gd_scene" in exported_scene["content"]
                transact(
                    project,
                    [
                        dict(
                            resource="res://exported.tscn",
                            content=exported_scene["content"],
                            encoding="utf8",
                            expected_sha256=None,
                        )
                    ],
                    editor=editor,
                    package=True,
                )
                source = collect(project, False)
                call("resume")
                time.sleep(0.1)
                paused = call("pause")
                time.sleep(0.05)
                assert call("status")["physics_frames"] == paused["physics_frames"] > before["physics_frames"]
                assert collect(project, False) == source
                independent = manager.open(project, "res://world.tscn", editor=editor)
                other = manager.get(independent["session_id"])
                other_root = independent["runtime"]["root"]["handle"]
                loaded = other.call("load_resource", dict(resource="res://created.res"))[0]["handle"]
                color = other.call("get", dict(handle=loaded, properties=["albedo_color"]))[0]["properties"]
                assert color["albedo_color"] == tagged("Color", 0, 1, 0, 1)
                rejected(lambda: other.call("get", dict(handle=root, properties=["counter"])), "foreign")
                rejected(lambda: manager.open(project, "res://world.tscn", editor=editor), "capacity")
                assert (
                    other.call("get", dict(handle=other_root, properties=["counter"]))[0]["properties"]["counter"] == 0
                )
                rejected(
                    lambda: other.call("set", dict(handle=other_root, property="blocking_value", value=1), timeout=0.1),
                    "timed out",
                )
                assert other.state == "failed" and not other.control.pids and not other.worker.root.exists()
                manager.close(independent["session_id"])
                assert call("status")["scene_available"]
                manager.close(opened["session_id"])
                assert not session.control.pids and not session.worker.root.exists()
                measurements["owned_processes"] = session.control.processes
                rejected(lambda: manager.get(opened["session_id"]))
                with ThreadPoolExecutor(max_workers=1) as pool:
                    opening = pool.submit(manager.open, project, "res://world.tscn", editor=editor)
                    deadline = time.monotonic() + 15
                    while not manager.list()["sessions"]:
                        assert time.monotonic() < deadline
                        time.sleep(0.01)
                    closing = manager.get(manager.list()["sessions"][0]["session_id"])
                    manager.close(closing.identity)
                    try:
                        opening.result(timeout=15)
                    except JobCancelled:
                        pass
                    else:
                        raise AssertionError("Canceled opening returned a live session")
                    assert not closing.control.pids
        finally:
            manager.close_all()
            for observer in observers:
                observer.close()
        assert all(
            not observer.visible and not any(event["event"] in {3, 0x8002, 0x8005} for event in observer.events)
            for observer in observers
        ), "Owned session showed or focused a window"
    return dict(
        measurements=measurements,
        observed_processes=len(observers),
        checks=[
            "scoped node/resource lifecycle and rich types",
            "binary resource export and real validated publication",
            "2D/3D physics, input, declared snapshot replay and setter rollback",
            "no repeated ready callback",
            "real 2D/3D pixels without physics advancement",
            "no visible/focused windows",
            "owned cleanup/source isolation",
        ],
    )


async def verify_mcp():
    workers = worker_parent()
    previous = {path.name for path in workers.iterdir()}
    with tempfile.TemporaryDirectory(prefix="scene-mcp-", dir=ROOT / "artifacts") as folder:
        project = prepare(Path(folder) / "project")
        async with mcp_session() as (client, _):
            opened = await tool(client, "engine_session_open", project_path=str(project), scene="res://world.tscn")
            identity = opened["session_id"]
            root = opened["runtime"]["root"]["handle"]
            result = await tool(
                client, "engine_session_call", session_id=identity, operation="step", params={"steps": 3}
            )
            assert result["advanced"] == 3
            result = await tool(
                client,
                "engine_session_call",
                session_id=identity,
                operation="get",
                params={"handle": root, "properties": ["counter"]},
            )
            assert result["properties"]["counter"] == 3
            invalid = await client.call_tool(
                "engine_session_call", dict(session_id=identity, operation="step", params={"steps": True})
            )
            assert invalid.isError
            invalid_timeout = await client.call_tool(
                "engine_session_call", dict(session_id=identity, operation="status", timeout_seconds=True)
            )
            assert invalid_timeout.isError
            assert (await tool(client, "engine_session_control", operation="logs", session_id=identity))["events"]
            # Leave the real worker open: adapter lifespan must own cleanup too.
        assert {path.name for path in workers.iterdir()} == previous


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--editor", type=Path, default=EDITOR)
    args = parser.parse_args()
    with isolated_workers():
        result = verify(args.editor)
        asyncio.run(verify_mcp())
    output = ROOT / "artifacts/scene-session-verification.json"
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
