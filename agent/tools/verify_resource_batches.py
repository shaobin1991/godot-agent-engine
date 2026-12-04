"""Draft batches, one combined engine transaction, dependency preview and failure isolation."""

import asyncio
import base64
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from job_scheduler import TERMINAL, JobScheduler
from project_files import collect
from resource_batches import ResourceBatches
from runtime_projects import ROOT
from verification_project import PROJECT, SCENE
from verification_workers import isolated_workers, worker_parent
from verify_mcp import session, tool
from verify_resource_transaction import RESOURCE
from verify_visual import pixels


def rejected(action):
    try:
        action()
    except (ValueError, RuntimeError):
        return
    raise AssertionError("Invalid batch operation accepted")


def bounds(project):
    pool = JobScheduler()
    batches = ResourceBatches(pool)
    try:
        identifier = batches.begin(str(project))["batch_id"]
        rejected(lambda: batches.flush(identifier))
        with ThreadPoolExecutor(max_workers=2) as threads:
            list(
                threads.map(
                    lambda n: batches.stage(
                        identifier, [dict(resource=f"res://draft-{n}.tscn", content=SCENE)], f"agent-{n}"
                    ),
                    range(2),
                )
            )
        status = batches.status(identifier)
        assert status["revision"] == 2 and len(status["dirty_resources"]) == 2 and not pool.overview()["jobs"]
        rejected(lambda: batches.stage(identifier, [dict(resource="res://DRAFT-0.tscn", content=SCENE)], "other"))
        rejected(
            lambda: batches.stage(identifier, [dict(resource=f"res://extra-{n}.tscn", content=SCENE) for n in range(7)])
        )
        assert batches.status(identifier)["revision"] == 2
        rejected(lambda: batches.stage(identifier, [dict(resource="res://other.tscn", content=SCENE)], "agent-0"))
        rejected(lambda: batches.release(identifier))
        assert batches.cancel(identifier)["state"] == "canceled"
        batches.release(identifier)
        rejected(lambda: batches.status(identifier))
        expired = batches.begin(str(project), 1)["batch_id"]
        time.sleep(1.05)
        assert batches.status(expired)["state"] == "expired"
        rejected(lambda: batches.flush(expired))
        batches.release(expired)
        identifiers = [batches.begin(str(project))["batch_id"] for _ in range(8)]
        rejected(lambda: batches.begin(str(project)))
        for identifier in identifiers:
            batches.cancel(identifier)
            batches.release(identifier)
    finally:
        pool.close()


async def actual(project):
    async with session() as (client, _):

        async def batch(operation, **arguments):
            return await tool(client, "engine_resource_batch", operation=operation, **arguments)

        async def begin():
            return (await batch("begin", project_path=str(project), timeout_seconds=180))["batch_id"]

        async def wait(identifier):
            deadline = time.monotonic() + 180
            while (row := await tool(client, "engine_job_control", operation="status", job_id=identifier))[
                "state"
            ] not in TERMINAL:
                assert time.monotonic() < deadline, row
                await asyncio.sleep(0.05)
            return row

        async def invalid(**arguments):
            result = await client.call_tool("engine_resource_batch", arguments)
            assert result.isError, result

        identifier = await begin()
        original = collect(project)
        scene = SCENE.replace(
            "[gd_scene format=3]",
            '[gd_scene load_steps=2 format=3]\n[ext_resource type="Gradient" path="res://shared.tres" id="1"]',
        )
        scene = scene.replace(
            '[node name="Preview" type="Control"]',
            '[node name="Preview" type="Control"]\nmetadata/gradient = ExtResource("1")',
        )
        await asyncio.gather(
            batch(
                "stage",
                batch_id=identifier,
                member_id="scene-agent",
                changes=[dict(resource="res://a.tscn", content=scene)],
            ),
            batch(
                "stage",
                batch_id=identifier,
                member_id="resource-agent",
                changes=[dict(resource="res://shared.tres", content=RESOURCE)],
            ),
        )
        assert collect(project) == original and not (await tool(client, "engine_job_control", operation="list"))["jobs"]
        await invalid(operation="stage", batch_id=identifier, changes=[dict(resource="res://a.tscn", content=SCENE)])
        await invalid(operation="status", batch_id=identifier, package=True)
        # A separate unflushed generation must keep its drafts when this generation publishes.
        next_batch = await begin()
        await batch("stage", batch_id=next_batch, changes=[dict(resource="res://next.tscn", content=SCENE)])
        started = time.perf_counter()
        flushed = await batch("flush", batch_id=identifier)
        job_id = flushed["job_id"]
        await invalid(operation="stage", batch_id=identifier, changes=[dict(resource="res://late.tscn", content=SCENE)])
        pinned = await client.call_tool("engine_job_control", dict(operation="release", job_id=job_id))
        assert pinned.isError
        preview = (
            await tool(
                client,
                "engine_job_submit",
                kind="scene_preview",
                project_path=str(project),
                scene="res://a.tscn",
                after=[job_id],
            )
        )["job_id"]
        completed = await wait(job_id)
        elapsed = time.perf_counter() - started
        assert completed["state"] == "completed", completed
        assert completed["result"]["validation_attempts"] == 1 and len(completed["processes"]) == 2, completed
        assert (await batch("status", batch_id=identifier))["dirty_resources"] == []
        assert (await batch("status", batch_id=next_batch))["dirty_resources"] == ["res://next.tscn"]
        assert (await wait(preview))["state"] == "completed"
        image = await client.call_tool("engine_job_result", dict(job_id=preview))
        assert not image.isError and pixels(base64.b64decode(image.content[1].data, validate=True))[2](20, 20) == (
            61,
            214,
            160,
        )
        await tool(client, "engine_job_control", operation="release", job_id=preview)
        await batch("release", batch_id=identifier)
        # Its source revision changed while the earlier generation published: reject a stale base.
        stale = await batch("flush", batch_id=next_batch)
        failed = await wait(stale["job_id"])
        assert failed["state"] == "failed" and "base revision changed" in failed["error"] and not failed["processes"], (
            failed
        )
        assert not (project / "next.tscn").exists()
        await batch("release", batch_id=next_batch)

        failed_batch = await begin()
        before = collect(project)
        await batch("stage", batch_id=failed_batch, changes=[dict(resource="res://good.tscn", content=SCENE)])
        await batch("stage", batch_id=failed_batch, changes=[dict(resource="res://broken.tres", content="invalid")])
        failed_job = await batch("flush", batch_id=failed_batch)
        assert (await wait(failed_job["job_id"]))["state"] == "failed"
        assert (
            collect(project) == before and len((await batch("status", batch_id=failed_batch))["dirty_resources"]) == 2
        )
        await batch("release", batch_id=failed_batch)

        changed_batch = await begin()
        await batch("stage", batch_id=changed_batch, changes=[dict(resource="res://stale.tscn", content=SCENE)])
        changed_job = (await batch("flush", batch_id=changed_batch))["job_id"]
        deadline = time.monotonic() + 30
        while not (row := await tool(client, "engine_job_control", operation="status", job_id=changed_job))[
            "active_pids"
        ]:
            assert time.monotonic() < deadline and row["state"] not in TERMINAL, row
            await asyncio.sleep(0.02)
        (project / "external.txt").write_text("external edit during validation", encoding="utf-8")
        changed = await wait(changed_job)
        assert changed["state"] == "failed" and "base revision changed" in changed["error"], changed
        assert not (project / "stale.tscn").exists()
        assert (project / "external.txt").read_text(encoding="utf-8") == "external edit during validation"
        await batch("release", batch_id=changed_batch)

        # A real resource constructor makes cancellation deterministic before publication.
        (project / "slow.gd").write_text(
            "extends Resource\nvar value = 0\nfunc _init():\n\tfor i in range(1000000000):\n\t\tvalue = (value + i) % 100003\n",
            encoding="utf-8",
        )
        canceled = await begin()
        before = collect(project)
        content = '[gd_resource type="Resource" load_steps=2 format=3]\n[ext_resource type="Script" path="res://slow.gd" id="1"]\n[resource]\nscript = ExtResource("1")\n'
        await batch("stage", batch_id=canceled, changes=[dict(resource="res://slow.tres", content=content)])
        cancel_job = (await batch("flush", batch_id=canceled))["job_id"]
        deadline = time.monotonic() + 60
        while True:
            row = await tool(client, "engine_job_control", operation="status", job_id=cancel_job)
            if row["phase"] == "validate" and row["active_pids"]:
                break
            assert time.monotonic() < deadline and row["state"] not in TERMINAL, row
            await asyncio.sleep(0.02)
        await batch("cancel", batch_id=canceled)
        canceled_result = await wait(cancel_job)
        assert canceled_result["state"] == "canceled" and not canceled_result["active_pids"], canceled_result
        assert collect(project) == before
        await batch("release", batch_id=canceled)
        assert (await batch("list"))["batches"] == []
        assert not (project / ".godot").exists()
        return dict(two_member_batch_seconds=elapsed, validation_attempts=1, worker_launches=2)


def main():
    artifacts = ROOT / "artifacts"
    before_workers = set(worker_parent().glob("worker-*"))
    with tempfile.TemporaryDirectory(prefix="resource-batches-check-", dir=artifacts) as directory:
        project = Path(directory)
        (project / "project.godot").write_text(PROJECT, encoding="utf-8")
        (project / "preview.tscn").write_text(SCENE, encoding="utf-8")
        bounds(project)
        measurements = asyncio.run(actual(project))
    assert set(worker_parent().glob("worker-*")) == before_workers
    print(
        json.dumps(
            dict(
                status="passed",
                measurements=measurements,
                checks=[
                    "concurrent staging does not publish or occupy workers",
                    "bounded drafts, conflicts and open deadline",
                    "one combined import/validation resolves intra-batch dependencies",
                    "sealed drafts reject late edits",
                    "preview waits for the published batch and returns correct pixels",
                    "new generation keeps dirty paths",
                    "stale base fails without starting engine work",
                    "external changes during validation prevent stale publication",
                    "one invalid member publishes none",
                    "whole-batch cancellation stops owned validation without publication",
                    "job retention and batch release",
                    "source cache isolation and worker cleanup",
                ],
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    with isolated_workers():
        main()
