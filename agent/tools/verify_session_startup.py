"""Real delayed startup, bounded readiness waits, cancellation and MCP propagation."""

import asyncio
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from project_files import collect
from runtime_projects import ARTIFACTS
from scene_sessions import SceneSessions
from verification_workers import isolated_workers, worker_parent
from verify_mcp import session, tool
from worker_control import JobCancelled


async def check_mcp(project):
    async with session(forbid_native=True) as (client, _):
        schema = next(t.inputSchema for t in (await client.list_tools()).tools if t.name == "engine_session_open")
        assert schema["properties"]["startup_timeout_seconds"]["default"] == 30
        for invalid in [True, "5", 0, 121]:
            response = await client.call_tool(
                "engine_session_open",
                dict(project_path=str(project), scene="res://fast.tscn", startup_timeout_seconds=invalid),
            )
            assert response.isError
        opened = await tool(
            client,
            "engine_session_open",
            project_path=str(project),
            scene="res://fast.tscn",
            startup_timeout_seconds=5.0,
        )
        assert opened["startup_timeout_seconds"] == 5
        await tool(client, "engine_session_control", operation="close", session_id=opened["session_id"])


def main():
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    with isolated_workers(), tempfile.TemporaryDirectory(prefix="startup-check-", dir=ARTIFACTS) as temporary:
        project = Path(temporary)
        (project / "project.godot").write_text("config_version=5\n", encoding="utf-8")
        for name, delay in [("slow", 32000), ("fast", 600)]:
            (project / (name + ".gd")).write_text(
                "extends Node\nfunc _ready():\n\tOS.delay_msec(" + str(delay) + ")\n", encoding="utf-8"
            )
            (project / (name + ".tscn")).write_text(
                '[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://'
                + name
                + '.gd" id="1"]\n[node name="Root" type="Node"]\nscript = ExtResource("1")\n',
                encoding="utf-8",
            )
        before = collect(project, False)
        manager = SceneSessions()
        try:
            for invalid in [True, "30", None, 0, 121, float("nan"), float("inf")]:
                try:
                    manager.open(project, "res://fast.tscn", startup_timeout=invalid)
                except ValueError:
                    assert not manager.list()["sessions"]
                else:
                    raise AssertionError("Invalid startup timeout accepted")
            for scene, options in [("slow", {}), ("fast", {"startup_timeout": 0.1})]:
                try:
                    manager.open(project, "res://" + scene + ".tscn", **options)
                except TimeoutError:
                    assert not manager.list()["sessions"]
                    assert not list(worker_parent().glob("worker-*"))
                else:
                    raise AssertionError("Delayed initialization exceeded its readiness budget")
            opened = manager.open(project, "res://slow.tscn", startup_timeout=45)
            assert opened["state"] == "ready" and opened["startup_timeout_seconds"] == 45
            manager.close(opened["session_id"])
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(manager.open, project, "res://slow.tscn", startup_timeout=120)
                deadline = time.monotonic() + 60
                while True:
                    pending = manager.list()["sessions"]
                    if pending and pending[0]["phase"] == "session_start" and pending[0]["active_pids"]:
                        break
                    assert time.monotonic() < deadline and not future.done()
                    time.sleep(0.02)
                start = time.monotonic()
                manager.close(pending[0]["session_id"])
                try:
                    future.result(timeout=10)
                except (RuntimeError, JobCancelled):
                    pass
                else:
                    raise AssertionError("Cancelled startup reported success")
                assert time.monotonic() - start < 15
        finally:
            manager.close_all()
        asyncio.run(check_mcp(project))
        assert collect(project, False) == before
        assert not list(worker_parent().glob("worker-*"))
    print(
        json.dumps(dict(status="passed", checks=["default timeout", "long startup", "cancellation", "MCP", "cleanup"]))
    )


if __name__ == "__main__":
    main()
