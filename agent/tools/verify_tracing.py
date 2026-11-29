"""Verify correlation, bounded cursors, metadata privacy and responsiveness during real validation."""

import asyncio
import json
import tempfile
import time
from pathlib import Path

from engine_workspace import EngineWorkspace
from project_files import digest
from runtime_projects import ROOT
from trace_journal import TraceJournal
from verify_mcp import session, tool
from verify_resource_transaction import SCENE


def check_cursors():
    journal = TraceJournal(8)
    with journal.scope("first", "1", "shared-workflow"):
        journal.emit("phase")
    first = journal.read(limit=1)
    assert len(first["events"]) == 1
    assert len(journal.read(first["next_cursor"])["events"]) == 2
    for number in range(5):
        with journal.scope("later", str(number)):
            pass
    assert journal.read()["retained"] == 8
    for cursor in [first["next_cursor"], "other:1", f"{journal.epoch}:9999"]:
        try:
            journal.read(cursor)
        except ValueError:
            pass
        else:
            raise AssertionError("Expired, foreign or future cursor was accepted")
    for limit in [True, 0, 201]:
        try:
            journal.read(limit=limit)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid trace bound accepted")


async def main():
    check_cursors()
    editor = ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe"
    original = digest(editor)
    with EngineWorkspace(editor) as first, EngineWorkspace(editor) as second:
        assert first.root != second.root and first.env["APPDATA"] != second.env["APPDATA"]
        assert digest(first.binary) == original and (first.binary.parent / "_sc_").is_file()
        private = first.root
    assert not private.exists() and digest(editor) == original
    try:
        EngineWorkspace(editor, ROOT.parent / "unowned-workers")
    except ValueError:
        pass
    else:
        raise AssertionError("Unowned worker directory accepted")
    assert not (ROOT.parent / "unowned-workers").exists()
    secret = "PRIVATE_RESOURCE_CONTENT_7c9e"
    async with session(diagnostics=True) as (client, _):
        trace = "project-workflow-42"
        created = await tool(client, "engine_objects", operation="create", params={"class": "Node2D"}, trace_id=trace)
        failed = await client.call_tool(
            "engine_objects",
            dict(
                operation="set",
                params={"handle": created["handle"], "property": "script", "value": secret},
                trace_id=trace,
            ),
        )
        assert failed.isError
        await tool(client, "engine_objects", operation="release", params={"handle": created["handle"]}, trace_id=trace)
        await asyncio.gather(*(tool(client, "engine_version", trace_id=f"parallel-{index}") for index in range(4)))
        events = await tool(client, "engine_trace_events", limit=200)
        records = events["events"]
        assert secret not in json.dumps(events)
        assert any(row["trace_id"] == trace and row["phase"] == "failed" for row in records)
        assert any(row["trace_id"] == trace and row["phase"] == "native" and row["error_code"] for row in records)
        native_ids = [row["native_request_id"] for row in records if row["phase"] == "native"]
        assert len(native_ids) == len(set(native_ids))
        for index in range(4):
            group = [row for row in records if row["trace_id"] == f"parallel-{index}"]
            assert {row["tool"] for row in group} == {"engine_version"}
            assert len({row["request_id"] for row in group}) == 1
            assert [row["phase"] for row in group] == ["queued", "started", "native", "completed"]
        cursor = events["next_cursor"]
        with tempfile.TemporaryDirectory(prefix="trace-source-", dir=ROOT / "artifacts") as directory:
            project = Path(directory)
            (project / "project.godot").write_text("config_version=5\n", encoding="utf-8")
            started = time.perf_counter()
            publishing = asyncio.create_task(
                client.call_tool(
                    "engine_publish_resource",
                    dict(
                        project_path=str(project),
                        resource="res://scene.tscn",
                        content=SCENE,
                        trace_id="real-validation",
                    ),
                )
            )
            deadline = time.monotonic() + 15
            while True:
                progress = await tool(client, "engine_trace_events", cursor=cursor, limit=200)
                if any(row["phase"] == "validate" for row in progress["events"]):
                    break
                assert time.monotonic() < deadline and not publishing.done(), (
                    "Validation finished before it was observed"
                )
                await asyncio.sleep(0.002)
            version = await tool(client, "engine_version", trace_id="during-validation")
            assert version["major"] == 4 and not publishing.done(), "A real engine validation blocked MCP queries"
            published = await publishing
            assert not published.isError and (project / "scene.tscn").is_file()
            elapsed = (time.perf_counter() - started) * 1000
        final = await tool(client, "engine_trace_events", cursor=cursor, limit=200)
        phases = {row["phase"] for row in final["events"] if row["trace_id"] == "real-validation"}
        assert {"copy", "validate", "publish", "committed", "completed"} <= phases
        first_cursor = final["next_cursor"]
    async with session(diagnostics=True) as (restarted, _):
        rejected = await restarted.call_tool("engine_trace_events", dict(cursor=first_cursor))
        assert rejected.isError
    report = dict(
        status="passed",
        checks=[
            "shared workflow IDs correlate tools, request IDs and unique native calls",
            "concurrent request contexts do not mix",
            "failures retain metadata without argument contents",
            "bounded cursors reject overwritten, foreign and restarted positions",
            "query completes while real ResourceLoader validation is still running",
        ],
        real_validation_ms=round(elapsed, 3),
        scope="Local metadata and one real resource workflow; not a performance SLA",
    )
    (ROOT / "artifacts/tracing-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
