"""Broader fixed-UI cases; prove engine PNG == MCP image, not visible/headless equivalence."""

import asyncio
import base64
import hashlib
import json
import time

from runtime_projects import ARTIFACTS
from verify_mcp import session
from verify_native import ROOT
from verify_visual import pixels
from visual_client import VISUAL_BINARY


async def main():
    results = []
    worker = None
    revision = 0
    baseline = None
    cases = [("progress-" + str(v), "Agent UI Preview", v) for v in [0, 1, 25, 50, 75, 99, 100]]
    cases += [
        ("empty-title", "", 50),
        ("symbols", 'A "quote" / path \\ & <tag>', 50),
        ("max-title", "1234567890" * 4, 50),
        ("unicode-title", "引擎视觉预览", 50),
        ("restore", "Agent UI Preview", 25),
    ]
    async with session(diagnostics=True) as (client, initialized):
        for name, title, value in cases:
            start = time.perf_counter()
            response = await client.call_tool("ui_preview", dict(title=title, value=value))
            elapsed = round((time.perf_counter() - start) * 1000, 3)
            assert not response.isError, response
            assert [part.type for part in response.content] == ["text", "image"]
            state = json.loads(response.content[0].text)
            png = base64.b64decode(response.content[1].data, validate=True)
            assert response.content[1].mimeType == "image/png"
            digest = hashlib.sha256(png).hexdigest()
            assert digest == state["png_sha256"], "Engine bytes must equal MCP-delivered PNG bytes"
            worker = worker or state["worker_id"]
            revision += 1
            assert state["worker_id"] == worker and state["revision"] == revision
            assert state["title"] == title and state["value"] == value
            assert state["font_has_ascii"] and state["rendering_method"] == "gl_compatibility"
            width, height, pixel = pixels(png)
            assert (width, height) == (480, 270)
            green = sum(pixel(x, 200) == (61, 214, 160) for x in range(28, 452))
            assert abs(green - 424 * value / 100) <= 1, (name, green)
            assert pixel(0, 0) == (24, 34, 50)
            if name == "progress-25":
                baseline = digest
            if name == "restore":
                assert digest == baseline
            (ARTIFACTS / f"case-{name}.png").write_bytes(png)
            results.append(
                dict(
                    case=name,
                    title=title,
                    value=value,
                    revision=revision,
                    png_sha256=digest,
                    green_pixels=green,
                    mcp_roundtrip_ms=elapsed,
                )
            )
        rejected = []
        for arguments in [
            dict(value=True),
            dict(value=1.5),
            dict(value=-1),
            dict(value=101),
            dict(title="x" * 41),
            dict(title="line\nbreak"),
        ]:
            response = await client.call_tool("ui_preview", arguments)
            assert response.isError
            rejected.append(arguments)
        response = await client.call_tool("ui_preview", dict(title="Agent UI Preview", value=25))
        assert not response.isError
        state = json.loads(response.content[0].text)
        assert state["revision"] == revision + 1 and state["worker_id"] == worker
        png = base64.b64decode(response.content[1].data)
        assert hashlib.sha256(png).hexdigest() == baseline == state["png_sha256"]
    log = (ARTIFACTS / "visual-worker.stderr.log").read_text(encoding="utf-8")
    assert "ERROR:" not in log
    report = dict(
        status="passed",
        protocol_version=initialized.protocolVersion,
        visual_executable_sha256=hashlib.sha256(VISUAL_BINARY.read_bytes()).hexdigest(),
        cases=results,
        rejected=rejected,
        post_rejection_state_and_image="unchanged",
        png_transport="engine SHA256 equals MCP-decoded image SHA256 for every successful call",
        limitation="fixed 480x270 SubViewport on an Agent-hidden Windows drawable; no headless GPU or LLM host acceptance",
        inputs_sha256={
            name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in [
                "workers/preview.gd",
                "tools/visual_client.py",
                "tools/mcp_server.py",
                "tools/verify_visual_cases.py",
                "tools/verify_visual.py",
            ]
        },
    )
    (ARTIFACTS / "visual-cases.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("Passed:", len(cases) + 1, "image responses,", len(rejected), "rejected inputs; engine/MCP PNG hashes match")


if __name__ == "__main__":
    asyncio.run(main())
