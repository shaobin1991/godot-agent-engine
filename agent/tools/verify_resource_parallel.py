"""Same-project resource jobs: real overlap, optimistic revalidation and conflict exclusion."""

import asyncio
import base64
import json
import tempfile
import threading
import time
from pathlib import Path

from engine_workspace import EngineWorkspace
from job_scheduler import TERMINAL, JobScheduler
from owned_process import run
from project_files import collect, digest
from runtime_projects import ARTIFACTS, ROOT
from verification_project import PROJECT, SCENE
from verification_workers import isolated_workers, worker_parent
from verify_mcp import session, tool
from verify_resource_transaction import RESOURCE
from verify_visual import pixels
from worker_control import checkpoint

EDITOR = ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe"


def scheduling():
    pool = JobScheduler(workers=2)
    started, finish = threading.Event(), threading.Event()

    def held():
        started.set()
        while not finish.wait(0.01):
            checkpoint()

    try:
        first = pool.submit("write", "project", held, writes=["a"])["job_id"]
        assert started.wait(5)
        blocked = pool.submit("write", "project", lambda: None, writes=["a"])["job_id"]
        independent = pool.submit("write", "project", lambda: None, writes=["b"])["job_id"]
        deadline = time.monotonic() + 5
        while pool.status(independent)["state"] not in TERMINAL:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert pool.status(independent)["state"] == "completed"
        assert pool.status(first)["state"] == "running" and pool.status(blocked)["state"] == "queued"
        read = pool.submit("read", "project", lambda: None, access="read")["job_id"]
        assert pool.status(read)["state"] == "queued"
        pool.cancel(blocked)
        finish.set()
    finally:
        finish.set()
        pool.close()


async def actual(project):
    async with session() as (client, _):

        async def submit(changes, **arguments):
            return (
                await tool(
                    client,
                    "engine_job_submit",
                    kind="resource_transaction",
                    project_path=str(project),
                    changes=changes,
                    timeout_seconds=180,
                    **arguments,
                )
            )["job_id"]

        async def status(identifier):
            return await tool(client, "engine_job_control", operation="status", job_id=identifier)

        async def wait(identifier):
            deadline = time.monotonic() + 180
            while (row := await status(identifier))["state"] not in TERMINAL:
                assert time.monotonic() < deadline, row
                await asyncio.sleep(0.1)
            return row

        async def pair(first, second):
            overlap = None
            deadline = time.monotonic() + 180
            while True:
                rows = await asyncio.gather(status(first), status(second))
                if all(row["active_pids"] for row in rows):
                    overlap = [row["active_pids"][0] for row in rows]
                if all(row["state"] in TERMINAL for row in rows):
                    break
                assert time.monotonic() < deadline, rows
                await asyncio.sleep(0.05)
            assert overlap and len(set(overlap)) == 2, rows
            assert all(row["state"] == "completed" for row in rows), rows
            return rows, overlap

        # Both scene edits start from one source revision; the later publication must revalidate.
        source = collect(project)
        first = await submit([dict(resource="res://a.tscn", content=SCENE)], package=True)
        second = await submit([dict(resource="res://b.tscn", content=SCENE)], package=True)
        rows, overlap = await pair(first, second)
        assert max(row["result"]["validation_attempts"] for row in rows) >= 2, rows
        assert all(Path(row["result"]["package"]["path"]).is_file() for row in rows)
        retried = next(row for row in rows if row["result"]["validation_attempts"] > 1)
        assert retried["result"]["candidate_preparation"][1]["reused_files"] > 0
        assert all(row["writes"] and len(row["writes"]) == 1 for row in rows)
        assert all(digest(project / name) == value for name, value in source.items())
        assert (project / "a.tscn").is_file() and (project / "b.tscn").is_file()

        # A queued writer cannot silently overwrite an earlier writer using a stale expected hash.
        first_conflict = await submit([dict(resource="res://same.tres", content=RESOURCE)])
        second_conflict = await submit([dict(resource="res://same.tres", content=RESOURCE)])
        assert (await wait(first_conflict))["state"] == "completed"
        stale = await wait(second_conflict)
        assert stale["state"] == "failed" and "Resource changed" in stale["error"] and not stale["processes"], stale

        # A dependency edit during scene validation requires a fresh import/load against that edit.
        scene = (
            "[gd_scene load_steps=2 format=3]\n"
            '[ext_resource type="Gradient" path="res://shared.tres" id="1"]\n'
            '[node name="Dependent" type="Node"]\nmetadata/gradient = ExtResource("1")\n'
        )
        dependent = await submit([dict(resource="res://dependent.tscn", content=scene)])
        dependency = await submit([
            dict(
                resource="res://shared.tres",
                content=RESOURCE.replace("= 1", "= 0"),
                expected_sha256=digest(project / "shared.tres"),
            )
        ])
        dependency_rows, dependency_overlap = await pair(dependent, dependency)
        assert max(row["result"]["validation_attempts"] for row in dependency_rows) >= 2

        canceled = await submit([dict(resource="res://canceled.tres", content=RESOURCE)])
        survivor = await submit([dict(resource="res://survivor.tscn", content=SCENE)])
        deadline = time.monotonic() + 30
        while True:
            cancel_row, survivor_row = await asyncio.gather(status(canceled), status(survivor))
            if cancel_row["active_pids"] and survivor_row["active_pids"]:
                break
            assert time.monotonic() < deadline and cancel_row["state"] not in TERMINAL, cancel_row
            await asyncio.sleep(0.02)
        await tool(client, "engine_job_control", operation="cancel", job_id=canceled)
        canceled_result = await wait(canceled)
        assert canceled_result["state"] == "canceled" and not canceled_result["active_pids"], canceled_result
        assert (await wait(survivor))["state"] == "completed" and (project / "survivor.tscn").is_file()
        assert not (project / "canceled.tres").exists()

        preview = (
            await tool(
                client,
                "engine_job_submit",
                kind="scene_preview",
                project_path=str(project),
                scene="res://a.tscn",
                after=[first, second],
            )
        )["job_id"]
        assert (await wait(preview))["state"] == "completed"
        image = await client.call_tool("engine_job_result", dict(job_id=preview))
        assert not image.isError
        assert pixels(base64.b64decode(image.content[1].data, validate=True))[2](20, 20) == (61, 214, 160)
        assert not (project / ".godot").exists()
        return dict(
            overlapping_scene_pids=overlap,
            overlapping_dependency_pids=dependency_overlap,
            scene_attempts=[row["result"]["validation_attempts"] for row in rows],
            dependency_attempts=[row["result"]["validation_attempts"] for row in dependency_rows],
        )


def main():
    scheduling()
    artifacts = ARTIFACTS
    before = set(worker_parent().glob("worker-*"))
    with tempfile.TemporaryDirectory(prefix="resource-parallel-", dir=artifacts) as directory:
        project = Path(directory)
        (project / "project.godot").write_text(PROJECT, encoding="utf-8")
        (project / "preview.tscn").write_text(SCENE, encoding="utf-8")
        (project / "shared.tres").write_text(RESOURCE, encoding="utf-8")
        measured = asyncio.run(actual(project))
        # Check the merged dependency through a fresh real engine, not only source text.
        script = project / "check.gd"
        script.write_text(
            "extends SceneTree\nfunc _initialize():\n"
            '\tvar scene = load("res://dependent.tscn").instantiate()\n'
            '\tassert(scene.get_meta("gradient").interpolation_mode == 0)\n'
            '\tscene.free()\n\tprint("MERGED_DEPENDENCY_OK")\n\tquit()\n',
            encoding="utf-8",
        )
        with EngineWorkspace(EDITOR) as worker:
            result = run(
                [str(worker.binary), "--headless", "--path", str(project), "--script", str(script)],
                env=worker.env,
                timeout=30,
            )
            assert (
                result.returncode == 0 and b"MERGED_DEPENDENCY_OK" in result.stdout and b"ERROR:" not in result.stdout
            ), result
    assert set(worker_parent().glob("worker-*")) == before
    print(
        json.dumps(
            dict(
                status="passed",
                measurements=measured,
                checks=[
                    "disjoint scene writes overlap in one project",
                    "source revision changes trigger real revalidation",
                    "same-resource stale writes fail before engine work",
                    "canceling one resource job preserves its same-project peer",
                    "updated dependency survives merged reload",
                    "dependent preview returns correct pixels",
                    "source caches and owned workers preserved",
                ],
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    with isolated_workers():
        main()
