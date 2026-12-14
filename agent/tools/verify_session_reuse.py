"""Compare fresh and reused imports through the paired MCP entry with a real texture."""

import asyncio
import json
import statistics
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from session_imports import SessionImports, capture

from client_example_data import PROJECT, SCENE, SCRIPT
from companion import sources
from project_files import collect
from runtime_projects import ARTIFACTS
from verify_unified_mcp import connect, tool


def check_boundaries(tmp):
    source = tmp / "source"
    source.mkdir()
    (source / "empty").mkdir()
    (source / "script.gd").write_bytes(b"initial")
    with patch("session_imports.MAX_BYTES", 6):
        assert capture(source) is None
    with patch("session_imports.MAX_ENTRIES", 1):
        assert capture(source) is None
    cache = SessionImports()
    key = (source, "rev", "editor")
    image = capture(source)
    cache.remember(key, image)
    signature = (False, "1", ("Node",), "script")
    assert not cache.checked(key, signature)
    cache.remember_check(key, signature)
    assert cache.checked(key, signature)
    for index, value in enumerate((True, "0", ("Node3D",), "changed")):
        assert not cache.checked(key, signature[:index] + (value,) + signature[index + 1:])
    for other in [(tmp, "rev", "editor"), (source, "changed", "editor"), (source, "rev", "new")]:
        assert not cache.checked(other, signature)
        assert not cache.restore(other, tmp / "miss")
    assert not (tmp / "miss").exists()
    assert cache.restore(key, tmp / "first")
    (tmp / "first/script.gd").write_bytes(b"runtime change")
    assert cache.restore(key, tmp / "second")
    assert (tmp / "second/script.gd").read_bytes() == b"initial"
    assert (tmp / "second/empty").is_dir()
    cache.discard(source)
    assert not cache.checked(key, signature)
    assert not cache.restore(key, tmp / "discarded")
    cache.remember(key, image)
    cache.close()
    cache.remember(key, image)
    assert not cache.restore(key, tmp / "closed")


async def verify(project):
    (project / "project.godot").write_text(PROJECT, encoding="utf-8")
    (project / "example.gd").write_text(SCRIPT, encoding="utf-8")
    scene = SCENE.replace("load_steps=2", "load_steps=3").replace(
        '[node name="Example"', '[ext_resource type="Texture2D" path="res://icon.svg" id="2"]\n[node name="Example"'
    )
    scene += '\n[node name="Icon" type="Sprite2D" parent="."]\nposition = Vector2(200, 90)\ntexture = ExtResource("2")\n'
    (project / "example.tscn").write_text(scene, encoding="utf-8")
    icon = project / "icon.svg"
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="red"/></svg>'
    icon.write_text(svg, encoding="utf-8")
    rows = []
    async with connect(sources()["build/index.js"], extended=True) as (client, _):
        async def run(status):
            before = collect(project)
            start = time.perf_counter()
            opened = await tool(client, "engine_session_open", project_path=str(project), scene="res://example.tscn",
                                rendering=True, reuse_import=status != "disabled")
            elapsed = time.perf_counter() - start
            identity = opened["session_id"]
            try:
                assert opened["import_status"] == status, opened
                assert (Path(opened["log_path"]).parent / "import.log").exists() == (status != "hit")
                result = await client.call_tool("engine_session_call", dict(
                    session_id=identity, operation="observe", params=dict(
                        steps=12, image={}, inspect=[dict(handle=opened["runtime"]["root"]["handle"], properties=["counter"])]
                    )))
                assert not result.isError and any(item.type == "image" for item in result.content)
                data = json.loads(result.content[0].text)
                assert data["advanced"] == data["image"]["physics_frames"] == 12
                assert data["state"][0]["properties"]["counter"] == 12, data["state"]
                assert opened["capabilities_reused"] == (status == "hit")
                timings = opened["startup_ms"]
                assert all(value >= 0 for value in timings.values())
                assert {"workspace", "source_scan", "verify_source", "configure", "capabilities",
                        "spawn", "ready", "total"} <= timings.keys()
                assert ("restore" in timings) == (status == "hit")
                assert ("import" in timings) == ("copy" in timings) == (status != "hit")
                assert ("cache_capture" in timings) == (status == "stored")
                assert abs(sum(timings.values()) - 2 * timings["total"]) < 0.01
                assert 0 < timings["total"] <= elapsed * 1000
                row = dict(status=status, startup_ms=timings, open_seconds=round(elapsed, 3),
                           png=data["image"]["sha256"])
                print(json.dumps(row), flush=True)
                rows.append(row)
            finally:
                await tool(client, "engine_session_control", session_id=identity, operation="close")
            assert collect(project) == before

        for state in ("disabled", "stored", "hit", "hit", "hit"):
            await run(state)
        assert len({row["png"] for row in rows}) == 1
        icon.write_text(svg.replace("red", "blue"), encoding="utf-8")
        await run("stored")
        await run("hit")
        assert rows[-1]["png"] == rows[-2]["png"] != rows[0]["png"]
        await run("disabled")
        assert rows[-1]["png"] == rows[-2]["png"]
    return dict(samples=rows, median_seconds={
        status: statistics.median(row["open_seconds"] for row in rows if row["status"] == status)
        for status in ("disabled", "stored", "hit")
    })


if __name__ == "__main__":
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ARTIFACTS) as folder:
        check_boundaries(Path(folder))
    with tempfile.TemporaryDirectory(dir=ARTIFACTS) as folder:
        report = asyncio.run(verify(Path(folder)))
    (ARTIFACTS / "session-reuse.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(report["median_seconds"])
