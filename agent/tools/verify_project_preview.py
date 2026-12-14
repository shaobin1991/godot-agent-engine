"""Verify scene previews using only the independent repository fixture."""

import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path

from runtime_projects import ARTIFACTS


def check_image(metadata, png, width, height):
    actual_width, actual_height, pixel = pixels(png)
    assert (actual_width, actual_height) == (width, height)
    assert metadata["scene"] == "res://preview.tscn"
    assert hashlib.sha256(png).hexdigest() == metadata["png_sha256"]
    assert pixel(1, 1) == (24, 34, 50)
    assert pixel(20, 20) == (61, 214, 160)
    assert not metadata["preview_status"]["snapshot_changes"]
    return metadata["png_sha256"]


async def main():
    source_before = collect(PROJECT_SOURCE)
    manifest = prepare(import_with_editor=True, verbose=False)
    assert manifest["default_scene"] == "res://preview.tscn"
    images = {}
    client = ProjectVisualClient()
    try:
        worker = client.worker_id
        for width, height in [(320, 180), (640, 360), (320, 180)]:
            metadata, png = client.preview(width=width, height=height)
            digest = check_image(metadata, png, width, height)
            if width in images:
                assert digest == images[width]
            images[width] = digest
            assert metadata["worker_id"] == worker
        for scene, width, height in [
            ("res://../outside.tscn", 320, 180),
            ("res://a/../preview.tscn", 320, 180),
            ("res://preview.tscn", True, 180),
            ("res://preview.tscn", 320, 4097),
            ("res://preview.tscn", 4097, 180),
            ("res://preview.tscn", 4096, 2049),
            ("C:/outside.tscn", 320, 180),
        ]:
            try:
                client.preview(scene, width, height)
            except ValueError:
                pass
            else:
                raise AssertionError("Invalid preview request accepted")
        try:
            prepare(verbose=False)
        except RuntimeError as error:
            assert "in use" in str(error)
        else:
            raise AssertionError("Refresh replaced an active leased snapshot")
    finally:
        client.close()
    assert client.process.poll() == 0
    with acquire_project():
        validate(STAGE, manifest)
    async with session() as (mcp, _):
        names = {t.name for t in (await mcp.list_tools()).tools}
        assert {
            "project_preview",
            "project_preview_close",
            "project_preview_status",
            "project_preview_refresh",
        } <= names
        first = await mcp.call_tool("project_preview", {"width": 320, "height": 180})
        assert not first.isError
        state = json.loads(first.content[0].text)
        check_image(state, base64.b64decode(first.content[1].data), 320, 180)
        rejected = await mcp.call_tool("project_preview", {"scene": "res://missing.tscn"})
        assert rejected.isError
        assert (await tool(mcp, "project_preview_close"))["process_id"] is None
        again = await mcp.call_tool("project_preview", {"width": 320, "height": 180})
        assert not again.isError
        next_state = json.loads(again.content[0].text)
        assert next_state["worker_id"] != state["worker_id"]
        check_image(next_state, base64.b64decode(again.content[1].data), 320, 180)
        await tool(mcp, "project_preview_close")
    assert collect(PROJECT_SOURCE) == source_before, "Preview modified the original fixture or its import cache"
    report = dict(
        status="passed",
        checks=[
            "real scene capture, two dimensions and stable repeated pixels",
            "path and dimension validation",
            "snapshot lease protects active workers",
            "MCP inline PNG and worker cleanup after a missing-scene error",
            "new worker renders after failure",
            "source files and caches unchanged",
        ],
        visual_executable_sha256=hashlib.sha256(VISUAL_BINARY.read_bytes()).hexdigest(),
        scene_sha256=hashlib.sha256((PROJECT_SOURCE / "preview.tscn").read_bytes()).hexdigest(),
        scope="Independent 2D scene fixture; no application-specific state construction",
    )
    (ARTIFACTS / "project-preview-verification.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print("Independent project scene, MCP, pixel, failure cleanup and source-isolation checks passed")


if __name__ == "__main__":
    ROOT = Path(__file__).resolve().parents[1]
    from verification_project import prepare as prepare_fixture

    os.environ["GODOT_AGENT_CONFIG"] = str(prepare_fixture())
    from paths import PROJECT_SOURCE
    from prepare_project_preview import STAGE, acquire_project, prepare
    from preview_snapshot import collect, validate
    from project_visual_client import ProjectVisualClient
    from verify_mcp import session, tool
    from verify_visual import pixels
    from visual_client import VISUAL_BINARY

    asyncio.run(main())
