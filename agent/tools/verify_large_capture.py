"""Check bounded panoramic viewports through the existing scene MCP interface."""

import asyncio
import base64
import json
import tempfile
import time
from pathlib import Path

from paths import validate_preview
from project_files import collect
from runtime_projects import ARTIFACTS
from verification_workers import isolated_workers
from verify_mcp import session, tool
from verify_visual import pixels


async def verify(project):
    before = collect(project, False)
    async with session(forbid_native=True) as (client, _):
        job = await tool(
            client,
            "engine_job_submit",
            kind="scene_preview",
            project_path=str(project),
            scene="res://main.tscn",
            width=3840,
            height=1280,
        )
        job_id = job["job_id"]
        try:
            deadline = time.monotonic() + 150
            while True:
                status = await tool(client, "engine_job_control", operation="status", job_id=job_id)
                if status["state"] in {"completed", "failed", "canceled", "timed_out"}:
                    break
                assert time.monotonic() < deadline, status
                await asyncio.sleep(0.1)
            assert status["state"] == "completed", status
            preview = await client.call_tool("engine_job_result", dict(job_id=job_id))
            assert not preview.isError, preview
            image = base64.b64decode(next(item.data for item in preview.content if item.type == "image"))
            job_width, job_height, job_pixel = pixels(image)
            assert (job_width, job_height) == (3840, 1280)
            assert job_pixel(2580, 20) == (0, 0, 255)
        finally:
            await tool(client, "engine_job_control", operation="release", job_id=job_id)
        opened = await tool(
            client,
            "engine_session_open",
            project_path=str(project),
            scene="res://main.tscn",
            rendering=True,
            width=3840,
            height=1280,
        )
        identity = opened["session_id"]
        try:

            async def call(operation, **params):
                result = await client.call_tool(
                    "engine_session_call", dict(session_id=identity, operation=operation, params=params)
                )
                assert not result.isError, result
                return result

            state = json.loads((await call("status")).content[0].text)
            result = await call("capture")
            png = base64.b64decode(next(item.data for item in result.content if item.type == "image"))
            width, height, pixel = pixels(png)
            assert (width, height) == (3840, 1280)
            assert [pixel(x, 20) for x in [20, 1300, 2580]] == [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
            digest = json.loads(result.content[0].text)["sha256"]
            same = await call("capture", if_sha256=digest)
            assert len(same.content) == 1 and json.loads(same.content[0].text)["unchanged"]
            wrong = await call("capture", if_sha256="0" * 64)
            assert base64.b64decode(wrong.content[1].data) == png
            after = json.loads((await call("status")).content[0].text)
            assert state["physics_frames"] == after["physics_frames"]
            assert state["logical_tick"] == after["logical_tick"]
        finally:
            await tool(client, "engine_session_control", operation="close", session_id=identity)
    assert collect(project, False) == before
    return dict(
        status="passed",
        width=width,
        height=height,
        png_bytes=len(png),
        checks=[
            "MCP panoramic capture and scheduled preview dimensions and pixels",
            "no physics advancement",
            "source isolation",
        ],
    )


def main():
    for width, height in [(320, 180), (1920, 1080), (3840, 1280), (4096, 2048), (2048, 4096)]:
        validate_preview("res://main.tscn", width, height)
    for width, height in [(True, 180), (3840.0, 1280), (63, 180), (4097, 64), (64, 4097), (4096, 2049)]:
        try:
            validate_preview("res://main.tscn", width, height)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid viewport accepted")
    with isolated_workers(), tempfile.TemporaryDirectory(prefix="large-capture-", dir=ARTIFACTS) as folder:
        project = Path(folder)
        (project / "project.godot").write_text(
            'config_version=5\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n'
        )
        scene = '[gd_scene format=3]\n[node name="Root" type="Node"]\n'
        for index, color in enumerate(["1,0,0,1", "0,1,0,1", "0,0,1,1"]):
            scene += (
                f'[node name="Band{index}" type="ColorRect" parent="."]\noffset_left={index * 1280}.0\n'
                f"offset_right={(index + 1) * 1280}.0\noffset_bottom=1280.0\ncolor=Color({color})\n"
            )
        (project / "main.tscn").write_text(scene)
        result = asyncio.run(verify(project))
    (ARTIFACTS / "large-capture-verification.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
