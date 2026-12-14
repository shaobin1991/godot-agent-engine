"""Verify a real rendered UI arrives inline through one MCP response per change."""

import asyncio
import base64
import hashlib
import json
import struct
import subprocess
import time
import zlib

from runtime_projects import ARTIFACTS
from paths import ENGINE_ROOT
from verify_mcp import session
from verify_native import ROOT
from visual_client import VISUAL_BINARY


def pixels(png):
    """Decode Godot PNG scanlines independently, without a screenshot/image dependency."""
    offset, compressed = 8, bytearray()
    while offset < len(png):
        size = struct.unpack(">I", png[offset : offset + 4])[0]
        kind, payload = png[offset + 4 : offset + 8], png[offset + 8 : offset + 8 + size]
        assert (
            zlib.crc32(kind + payload) & 0xFFFFFFFF
            == struct.unpack(">I", png[offset + 8 + size : offset + 12 + size])[0]
        )
        if kind == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", payload)
            assert depth == 8 and color in (2, 6) and interlace == 0
        if kind == b"IDAT":
            compressed.extend(payload)
        offset += size + 12
    channels = 4 if color == 6 else 3
    stride = width * channels
    raw = zlib.decompress(compressed)
    rows, previous = [], bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        mode, row = raw[start], bytearray(raw[start + 1 : start + 1 + stride])
        for x in range(stride):
            left = row[x - channels] if x >= channels else 0
            above = previous[x]
            upper_left = previous[x - channels] if x >= channels else 0
            if mode == 1:
                predict = left
            elif mode == 2:
                predict = above
            elif mode == 3:
                predict = (left + above) // 2
            elif mode == 4:
                p = left + above - upper_left
                distances = [abs(p - left), abs(p - above), abs(p - upper_left)]
                predict = [left, above, upper_left][distances.index(min(distances))]
            else:
                assert mode == 0
                predict = 0
            row[x] = (row[x] + predict) & 255
        rows.append(row)
        previous = row
    return width, height, lambda x, y: tuple(rows[y][x * channels : x * channels + 3])


async def main():
    results = []
    async with session(diagnostics=True) as (client, initialized):
        assert "ui_preview" in {t.name for t in (await client.list_tools()).tools}
        previous = None
        worker_id = None
        for index, value in enumerate([25, 75, 25], 1):
            started = time.perf_counter()
            response = await client.call_tool("ui_preview", dict(title="Agent UI Preview", value=value))
            elapsed = (time.perf_counter() - started) * 1000
            assert not response.isError, response
            assert [entry.type for entry in response.content] == ["text", "image"]
            state = json.loads(response.content[0].text)
            assert state["revision"] == index and state["value"] == value
            assert state["rendering_method"] == "gl_compatibility"
            assert state["font_has_ascii"], "Preview font must have actual ASCII glyphs"
            worker_id = worker_id or state["worker_id"]
            assert state["worker_id"] == worker_id, "Consecutive captures must reuse one worker"
            image = response.content[1]
            assert image.mimeType == "image/png"
            png = base64.b64decode(image.data, validate=True)
            width, height, pixel = pixels(png)
            assert (width, height) == (480, 270)
            # The middle of the bar changes only after the requested value changes.
            assert pixel(240, 200) == ((61, 214, 160) if value == 75 else (53, 70, 92)), pixel(240, 200)
            digest = hashlib.sha256(png).hexdigest()
            assert digest != previous
            previous = digest
            (ARTIFACTS / f"preview-{value}.png").write_bytes(png)
            results.append(
                dict(
                    revision=index,
                    value=value,
                    png_bytes=len(png),
                    png_sha256=digest,
                    mcp_roundtrip_ms=round(elapsed, 3),
                )
            )
        assert results[0]["png_sha256"] == results[2]["png_sha256"], "Restored UI must render identically"
        rejected = await client.call_tool("ui_preview", dict(value=True))
        assert rejected.isError
        rejected = await client.call_tool("ui_preview", dict(value=101))
        assert rejected.isError
    report = dict(
        status="passed",
        protocol_version=initialized.protocolVersion,
        visual_executable_sha256=hashlib.sha256(VISUAL_BINARY.read_bytes()).hexdigest(),
        visual_executable_bytes=VISUAL_BINARY.stat().st_size,
        engine_commit=subprocess.check_output(["git", "-C", str(ENGINE_ROOT), "rev-parse", "HEAD"], text=True).strip(),
        engine_hooks_sha256={
            name: hashlib.sha256((ENGINE_ROOT / name).read_bytes()).hexdigest()
            for name in ["core/os/main_loop.h", "platform/windows/os_windows.cpp"]
        },
        inputs_sha256={
            name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in [
                "tools/build_visual.py",
                "tools/build_native.py",
                "tools/visual_client.py",
                "tools/mcp_server.py",
                "tools/verify_visual.py",
                "workers/preview.gd",
                "tools/runtime_projects.py",
                "requirements-agent-lock.txt",
            ]
        },
        build_log_sha256=hashlib.sha256((ARTIFACTS / "editor/build.log").read_bytes()).hexdigest(),
        captures=results,
        checks=[
            "inline text and PNG in same MCP response",
            "real OpenGL renderer",
            "25/75/25 pixel checks and stable restored image",
            "strict input rejection",
        ],
        scope="Fixed UI only; Agent-hidden Windows OpenGL drawable; no headless GPU or arbitrary project acceptance",
    )
    report["native_sources_sha256"] = {
        str(p.relative_to(ENGINE_ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted((ENGINE_ROOT / "modules/agent_runtime").rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }
    report["renderer_log"] = [
        line
        for line in (ARTIFACTS / "visual-worker.stderr.log")
        .read_text(encoding="utf-8", errors="replace")
        .splitlines()
        if "OpenGL API" in line
    ]
    renderer_log = (ARTIFACTS / "visual-worker.stderr.log").read_text(encoding="utf-8", errors="replace")
    assert "ERROR:" not in renderer_log, "Renderer logged errors; inspect artifacts/visual-worker.stderr.log"
    report["checks"].append("renderer log contains no errors, including missing FreeType support")
    (ARTIFACTS / "visual-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
