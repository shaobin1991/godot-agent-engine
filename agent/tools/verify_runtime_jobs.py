"""Verify publication, a dependent preview and live cancellation through the paired MCP server."""

import asyncio
import base64
import tempfile
from pathlib import Path

from companion import sources
from job_scheduler import TERMINAL
from runtime_projects import ARTIFACTS
from verification_project import PROJECT, SCENE
from verify_unified_mcp import connect, tool


async def verify(project):
    (project / "project.godot").write_text(PROJECT)
    (project / "preview.tscn").write_text(SCENE)
    async with connect(sources()["build/index.js"], extended=True) as (client, _):
        async def submit(kind, **args):
            row = await tool(client, "engine_job_submit", project_path=str(project), kind=kind, **args)
            return row["job_id"]

        async def control(job_id, operation="status"):
            return await tool(client, "engine_job_control", operation=operation, job_id=job_id)

        async def wait(job_id, expected):
            async with asyncio.timeout(125):
                while (row := await control(job_id))["state"] not in TERMINAL:
                    await asyncio.sleep(0.1)
            assert row["state"] == expected and not row["active_pids"], row

        publish = await submit("resource_transaction", changes=[dict(resource="res://new.tscn", content=SCENE)])
        preview = await submit("scene_preview", after=[publish], scene="res://new.tscn")
        await wait(publish, "completed")
        assert (project / "new.tscn").is_file()
        await wait(preview, "completed")
        reply = await client.call_tool("engine_job_result", {"job_id": preview})
        images = [part for part in reply.content if part.type == "image"]
        assert not reply.isError and len(images) == 1, reply
        assert base64.b64decode(images[0].data, validate=True).startswith(b"\x89PNG")
        await control(preview, "release")
        await control(publish, "release")
        job = await submit("project_import")
        async with asyncio.timeout(60):
            while not (row := await control(job))["active_pids"]:
                assert row["state"] not in TERMINAL, row
                await asyncio.sleep(0.02)
        await control(job, "cancel")
        await wait(job, "canceled")
        await control(job, "release")
        assert (await tool(client, "engine_job_control", operation="list"))["jobs"] == []
        print("Resource publication, dependent PNG preview and cancellation passed")


if __name__ == "__main__":
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ARTIFACTS) as root:
        asyncio.run(verify(Path(root)))
