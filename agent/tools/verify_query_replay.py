"""Use a paired editor to verify local node queries, Timer replay and APNG frames."""
import asyncio
import base64
import hashlib
import json
import statistics
import tempfile
import time
import zlib
from pathlib import Path

from client_example_data import PROJECT, SCENE, SCRIPT
from companion import sources
from project_files import collect
from runtime_projects import ARTIFACTS
from verify_unified_mcp import connect, tool


async def verify(root):
    (root / "project.godot").write_text(PROJECT)
    (root / "example.gd").write_text(SCRIPT)
    scene = SCENE + """
[node name="Clock" type="Timer" parent="."]
wait_time = 0.5
autostart = true
process_callback = 0
[node name="Paused" type="Timer" parent="."]
autostart = true
[node name="Stopped" type="Timer" parent="."]
"""

    scene += "".join(f'[node name="Enemy{i}" type="Node2D" parent="." groups=["actors"]]\n' for i in range(96))
    (root / "example.tscn").write_text(scene)
    before = collect(root)
    async with connect(sources()["build/index.js"], extended=True) as (client, _):
        opened = await tool(client, "engine_session_open", project_path=str(root), scene="res://example.tscn", rendering=True)
        sid = opened["session_id"]

        async def call(op, **params):
            return await tool(client, "engine_session_call", session_id=sid, operation=op, params=params)

        async def reject(op, **params):
            response = await client.call_tool("engine_session_call", dict(session_id=sid, operation=op, params=params))
            assert response.isError

        async def clock(path="Clock"):
            handle = (await call("find", path=path))["handle"]
            return (await call("get", handle=handle, properties=["time_left", "wait_time"]))["properties"]

        async def record():
            response = await client.call_tool("engine_session_call", dict(session_id=sid, operation="record",
                                              params={"frames": 5, "stride": 2}))
            assert not response.isError, response
            info = json.loads(response.content[0].text)
            data = Path(info["path"]).read_bytes()
            assert info["advanced"] == 8 and info["ticks"] == [5, 7, 9, 11, 13]
            pos, chunks = 8, []
            while pos < len(data):
                length = int.from_bytes(data[pos:pos + 4], "big")
                chunk = data[pos+4:pos+8+length]
                assert zlib.crc32(chunk) == int.from_bytes(data[pos+8+length:pos+12+length], "big")
                chunks.append(chunk)
                pos += length + 12
            assert sum(c[:4] == b"fcTL" for c in chunks) == 5
            assert len(set(c[8:] for c in chunks if c[:4] == b"fdAT")) >= 4
            assert base64.b64decode(response.content[1].data).startswith(b"\x89PNG")
            return info

        filters = [{"name_contains": "Enemy"}, {"class": "Timer"}, {"group": "actors"}, {"class": "Control"}]
        expected = [96, 3, 96, 1]

        async def measure(mode):
            calls = size = 0

            async def request(op, **params):
                nonlocal calls, size
                response = await client.call_tool("engine_session_call", dict(session_id=sid, operation=op, params=params))
                assert not response.isError, response
                calls += 1
                payload = response.content[0].text
                size += len(payload.encode("utf-8"))
                return json.loads(payload)

            start = time.perf_counter()
            if mode == "pages":
                pages = [await request("nodes", offset=i, limit=32) for i in range(0, 100, 32)]
                totals = [sum("Enemy" in node["name"] for page in pages for node in page["nodes"])]
            elif mode == "batch":
                result = await request("query", counts=filters)
                totals = result["counts"]
                assert result["scanned"] == 101 and "nodes" not in result
            else:
                targets = filters[:1] if mode == "single" else filters
                totals = [(await request("query", limit=0, **f))["total"] for f in targets]
            elapsed = (time.perf_counter() - start) * 1000
            assert totals == (expected[:1] if mode in ("pages", "single") else expected), totals
            return dict(ms=elapsed, text_bytes=size, calls=calls)

        samples = {mode: [] for mode in ("pages", "single", "separate", "batch")}
        for mode in samples:
            await measure(mode)
        for index in range(10):
            for mode in (reversed(samples) if index % 2 else samples):
                samples[mode].append(await measure(mode))
        summary = {mode: {key: statistics.median(row[key] for row in rows) for key in rows[0]}
                   for mode, rows in samples.items()}
        async def image_call(op, **params):
            response = await client.call_tool("engine_session_call", dict(session_id=sid, operation=op, params=params))
            assert not response.isError, response
            info = json.loads(response.content[0].text)
            png = base64.b64decode(response.content[1].data) if len(response.content) > 1 else None
            image = info["image"] if op in ("observe", "snapshot_restore") else info
            if png is not None:
                assert hashlib.sha256(png).hexdigest() == image["sha256"]
            else:
                assert image["unchanged"] and "file" not in image
            return info, png

        first_frame, full = await image_call("capture")
        digest = first_frame["sha256"]
        assert full and (await image_call("capture", if_sha256=digest.upper()))[1] is None
        crop, cropped = await image_call("capture", region=[0, 0, 20, 20], if_sha256=digest)
        assert cropped and not crop["unchanged"] and cropped != full
        assert (await image_call("capture", if_sha256=digest))[1] is None
        await reject("observe", image={"if_sha256": "invalid"}, steps=1)
        await reject("observe", counts=[{"invalid": True}], steps=1)
        assert (await call("status"))["logical_tick"] == 0
        inspect = [dict(handle=opened["runtime"]["root"]["handle"], properties=["counter"])]
        visual = {"separate": [], "combined": []}
        for index in range(11):
            for mode in (reversed(visual) if index % 2 else visual):
                start = time.perf_counter()
                if mode == "separate":
                    observed, png = await image_call("observe", image={}, inspect=inspect)
                    counts = (await call("query", counts=filters))["counts"]
                else:
                    observed, png = await image_call("observe", image={"if_sha256": digest}, counts=filters, inspect=inspect)
                    counts = observed["counts"]
                ms = (time.perf_counter() - start) * 1000
                assert counts == expected and observed["state"][0]["properties"]["counter"] == 0
                assert observed["logical_tick"] == 0 and observed["image"]["sha256"] == digest
                assert png == (full if mode == "separate" else None)
                if index:
                    visual[mode].append(dict(ms=ms, image_bytes=len(png or b"")))
        static = await call("snapshot_create")
        still = await client.call_tool("engine_session_call", dict(session_id=sid, operation="record",
                                            params={"frames": 3, "stride": 1}))
        assert not still.isError and base64.b64decode(still.content[1].data) == full
        assert json.loads(still.content[0].text)["ticks"] == [0, 1, 2]
        new = await call("snapshot_restore", snapshot_id=static["snapshot_id"])
        inspect[0]["handle"] = new["root"]["handle"]
        advanced, png = await image_call("observe", steps=2, counts=filters, inspect=inspect, image={"if_sha256": digest})
        assert not png and advanced["state"][0]["properties"]["counter"] == 2 and advanced["counts"] == expected
        await call("input", action="move_right", pressed=True)
        changed, png = await image_call("observe", image={"if_sha256": digest}, steps=1)
        assert png and png != full and not changed["image"]["unchanged"]
        for invalid in [{"target": inspect[0]["handle"]}, {"region": [999, 999, 10, 10]}, {"if_sha256": "bad"}]:
            await reject("snapshot_restore", snapshot_id=static["snapshot_id"], image=invalid)
        assert (await call("status"))["logical_tick"] == 3
        reset, png = await image_call("snapshot_restore", snapshot_id=static["snapshot_id"], image={"if_sha256": digest})
        assert reset["restored"] and reset["logical_tick"] == 0 and png is None
        assert reset["generation"] == reset["image"]["generation"] and reset["root"]["handle"] != inspect[0]["handle"]
        reset, png = await image_call("snapshot_restore", snapshot_id=static["snapshot_id"], image={"region": [0, 0, 20, 20]})
        assert png == cropped and reset["restored"]
        assert (await image_call("capture", if_sha256=digest))[1] is None
        assert (await image_call("capture"))[1] == full
        await call("snapshot_release", snapshot_id=static["snapshot_id"])
        count = await call("query", counts=[{}, {"group": "actors", "class": "Timer"}] * 8)
        assert count["counts"] == [101, 0] * 8 and count["logical_tick"] == 0
        for invalid in [[], [{}] * 17, [{"limit": 5}], [None], [{"class": "NotAGodotClass"}]]:
            await reject("query", counts=invalid)
        await reject("query", counts=filters, limit=1)
        page = await call("query", **{"group": "actors", "class": "Node2D", "name_contains": "Enemy", "offset": 93, "limit": 3})
        assert [row["path"] for row in page["nodes"]] == ["Enemy93", "Enemy94", "Enemy95"]
        await reject("query", limit=65)
        await reject("record", frames=61)
        await call("step", steps=5)
        await reject("query", expected_revision=count["revision"])
        await reject("query", counts=filters, expected_revision=count["revision"])
        initial = await clock()
        assert 0 < initial["time_left"] < 0.5
        await call("input", action="move_right", pressed=True)
        timer = (await call("find", path="Paused"))["handle"]
        await call("set", handle=timer, property="paused", value=True)
        paused = await clock("Paused")
        snap = await call("snapshot_create")
        first = await record()
        later = await clock()
        assert later["time_left"] < initial["time_left"]
        await call("snapshot_restore", snapshot_id=snap["snapshot_id"])
        restored = await clock()
        assert abs(restored["time_left"] - initial["time_left"]) < 1e-6 and restored["wait_time"] == 0.5, restored
        replay = await record()
        assert abs((await clock("Paused"))["time_left"] - paused["time_left"]) < 1e-6
        assert (await clock("Stopped"))["time_left"] == 0
        assert replay["sha256"] == first["sha256"]
        assert abs((await clock())["time_left"] - later["time_left"]) < 1e-6
        await tool(client, "engine_session_control", session_id=sid, operation="close")
        assert collect(root) == before
        return dict(summary=summary, samples=samples, visual=visual, initial=initial, restored=restored, clip=first)


if __name__ == "__main__":
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ARTIFACTS) as folder:
        report = asyncio.run(verify(Path(folder)))
    (ARTIFACTS / "query-replay.json").write_text(json.dumps(report, indent=2))
    print(report["summary"])
