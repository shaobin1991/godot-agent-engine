"""Exercise upstream project edits, native freshness/refresh, real pixels and failure retention."""

import asyncio
import base64
import hashlib
import json
import os
import shutil
import tempfile
import time
import uuid
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from runtime_projects import ROOT
from verification_project import PROJECT, SCENE
from verify_external_mcp import EDITOR, PACKAGE
from verify_mcp import session, tool
from verify_visual import pixels


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


async def workflow(project, config):
    correlation = "project-" + uuid.uuid4().hex
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Install Node.js and the pinned upstream MCP dependency")
    parameters = StdioServerParameters(
        command=node,
        args=[str(PACKAGE / "build/index.js")],
        cwd=str(ROOT / "mcp"),
        env={**os.environ, "GODOT_PATH": str(EDITOR), "DEBUG": "false"},
    )
    timings = {}
    scene = project / "preview.tscn"
    original_hash = digest(scene)
    images = []
    with (ROOT / "artifacts/project-workflow.stderr.log").open("w", encoding="utf-8") as log:
        async with stdio_client(parameters, errlog=log) as (reader, writer):
            async with ClientSession(reader, writer) as upstream:
                await upstream.initialize()
                async with session(config) as (native, _):

                    async def call(name, **arguments):
                        return await tool(native, name, trace_id=correlation, **arguments)

                    async def image(expected):
                        result = await native.call_tool(
                            "project_preview", dict(width=320, height=180, trace_id=correlation)
                        )
                        assert not result.isError, result
                        metadata = json.loads(result.content[0].text)
                        png = base64.b64decode(result.content[1].data, validate=True)
                        width, height, pixel = pixels(png)
                        assert (width, height) == (320, 180) and pixel(20, 20) == expected
                        assert hashlib.sha256(png).hexdigest() == metadata["png_sha256"]
                        images.append(metadata["png_sha256"])
                        return metadata

                    started = time.perf_counter()
                    await call("project_preview_refresh")
                    initial = await image((61, 214, 160))
                    timings["initial_import_preview_ms"] = (time.perf_counter() - started) * 1000
                    started = time.perf_counter()
                    added = await upstream.call_tool(
                        "add_node",
                        dict(
                            projectPath=str(project),
                            scenePath="preview.tscn",
                            nodeType="ColorRect",
                            nodeName="Overlay",
                            parentNodePath="root",
                            properties={"offset_left": 16, "offset_top": 16, "offset_right": 64, "offset_bottom": 64},
                        ),
                    )
                    assert not added.isError, added
                    saved = await upstream.call_tool(
                        "save_scene", dict(projectPath=str(project), scenePath="preview.tscn", newPath="saved.tscn")
                    )
                    assert not saved.isError and (project / "saved.tscn").is_file(), saved
                    assert digest(scene) != original_hash
                    timings["upstream_edit_save_ms"] = (time.perf_counter() - started) * 1000
                    stale = await call("project_preview_status")
                    assert stale["source_freshness"] == "stale"
                    old = await image((61, 214, 160))
                    assert old["worker_id"] == initial["worker_id"] and images[0] == images[1]
                    started = time.perf_counter()
                    await call("project_preview_refresh")
                    refreshed = await image((255, 255, 255))
                    assert refreshed["worker_id"] != initial["worker_id"]
                    assert images[2] != images[0] and refreshed["preview_status"]["source_freshness"] == "fresh"
                    timings["refresh_import_preview_ms"] = (time.perf_counter() - started) * 1000
                    valid = scene.read_bytes()
                    valid_hash = digest(scene)
                    conflict = await native.call_tool(
                        "engine_publish_resource",
                        dict(
                            project_path=str(project),
                            resource="res://preview.tscn",
                            content=SCENE,
                            expected_sha256=original_hash,
                            trace_id=correlation,
                        ),
                    )
                    assert conflict.isError and digest(scene) == valid_hash
                    scene.write_text("invalid scene fixture\n", encoding="utf-8")
                    failed = await native.call_tool("project_preview_refresh", dict(trace_id=correlation))
                    assert failed.isError, "Broken source must not replace the published scene"
                    retained = await image((255, 255, 255))
                    assert retained["png_sha256"] == refreshed["png_sha256"]
                    assert retained["preview_status"]["source_freshness"] == "stale"
                    scene.write_bytes(valid)
                    await call("project_preview_refresh")
                    final = await image((255, 255, 255))
                    assert final["preview_status"]["source_freshness"] == "fresh"
                    await call("project_preview_close")
                    assert digest(scene) == valid_hash
                    traces = await tool(native, "engine_trace_events", limit=200)
                    assert traces["events"] and {row["trace_id"] for row in traces["events"]} == {correlation}
                    assert {"import", "render_validation", "render", "committed", "failed"} <= {
                        row["phase"] for row in traces["events"]
                    }
    return dict(
        status="passed",
        checks=[
            "pinned upstream MCP edits and saves an actual scene",
            "native adapter detects external source changes",
            "old published scene remains readable until refresh",
            "refresh returns matching new scene pixels",
            "stale resource hash rejects publication",
            "failed import preserves the last published scene",
            "valid recovery is fresh and owned workers close",
        ],
        images=images,
        trace_id=correlation,
        timings_ms={key: round(value, 3) for key, value in timings.items()},
        scope="Independent trusted project, offline CLI editor operations, no attached GUI session acceptance",
    )


def main():
    output = ROOT / "artifacts"
    output.mkdir(exist_ok=True)
    workspace = "workflow-" + uuid.uuid4().hex[:12]
    try:
        with tempfile.TemporaryDirectory(prefix="workflow-source-", dir=output) as directory:
            folder = Path(directory)
            project = folder / "project"
            project.mkdir()
            (project / "project.godot").write_text(PROJECT, encoding="utf-8")
            (project / "preview.tscn").write_text(SCENE, encoding="utf-8")
            cache = project / ".godot/global_script_class_cache.cfg"
            cache.parent.mkdir()
            cache.write_text("list=[]\n", encoding="utf-8")
            config = folder / "config.json"
            config.write_text(
                json.dumps(
                    dict(preview_project=str(project), preview_scene="res://preview.tscn", preview_workspace=workspace)
                ),
                encoding="utf-8",
            )
            report = asyncio.run(workflow(project, config))
    finally:
        target = output / workspace
        if target.exists():
            assert target.resolve().parent == output.resolve() and target.name == workspace
            shutil.rmtree(target)
    (output / "project-workflow.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
