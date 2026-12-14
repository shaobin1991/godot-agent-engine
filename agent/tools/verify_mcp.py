"""Exercise a real MCP SDK client against the adapter and native child."""

import asyncio
import hashlib
import importlib.metadata
import json
import os
import sys
from contextlib import asynccontextmanager

import verification_workers
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from runtime_projects import ARTIFACTS
from verify_native import DEFAULT_BINARY, ROOT


@asynccontextmanager
async def session(config=None, *, diagnostics=False, forbid_native=False):
    arguments = [str(ROOT / "tools/mcp_server.py"), *(["--diagnostics"] if diagnostics else [])]
    if forbid_native or verification_workers.active_parent is not None:
        assert not (forbid_native and diagnostics)
        bootstrap = "import sys; sys.path.insert(0, " + repr(str(ROOT / "tools")) + "); "
        if diagnostics:
            bootstrap += "sys.argv.append('--diagnostics'); "
        if verification_workers.active_parent is not None:
            bootstrap += (
                "from engine_workspace import EngineWorkspace; original_init = EngineWorkspace.__init__; "
                "EngineWorkspace.__init__ = lambda self, editor, parent=None: original_init(self, editor, "
                + repr(str(verification_workers.active_parent))
                + " if parent is None else parent); "
            )
        bootstrap += "import mcp_server as server; "
        if forbid_native:
            bootstrap += "server.StdioClient = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('Unexpected diagnostic service')); "
        bootstrap += "server.mcp.run(transport='stdio')"
        arguments = ["-c", bootstrap]
    parameters = StdioServerParameters(
        command=sys.executable,
        args=arguments,
        cwd=str(ROOT),
        env={**os.environ, **({"GODOT_AGENT_CONFIG": str(config)} if config else {})},
    )
    with (ARTIFACTS / "mcp-adapter.stderr.log").open("w", encoding="utf-8") as log:
        async with stdio_client(parameters, errlog=log) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                initialized = await client.initialize()
                yield client, initialized


async def tool(client, name, **arguments):
    response = await client.call_tool(name, arguments)
    assert not response.isError, response
    return json.loads(response.content[0].text)


async def check_default():
    expected = {
        "engine_trace_events",
        "engine_publish_resource",
        "engine_resource_transaction",
        "engine_resource_recover",
        "engine_resource_batch",
        "engine_job_submit",
        "engine_job_control",
        "engine_job_result",
        "engine_session_open",
        "engine_session_call",
        "engine_session_control",
        "project_preview",
        "project_preview_close",
        "project_preview_status",
        "project_preview_refresh",
    }
    async with session(forbid_native=True) as (client, _):
        assert {t.name for t in (await client.list_tools()).tools} == expected
        for name in [
            "engine_version",
            "engine_objects",
            "fixture_state",
            "fixture_set",
            "snapshot_create",
            "snapshot_restore",
            "snapshot_release",
            "apply_change",
            "ui_preview",
        ]:
            assert (await client.call_tool(name, {})).isError, name
        assert (await tool(client, "engine_session_control", operation="list"))["sessions"] == []
    (ARTIFACTS / "mcp-default-verification.json").write_text(
        json.dumps(
            dict(
                status="passed",
                tools=sorted(expected),
                diagnostics_rejected=True,
                separate_native_service_started=False,
            ),
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


async def main():
    (ARTIFACTS).mkdir(exist_ok=True)
    await check_default()
    async with session(diagnostics=True) as (client, initialized):
        listed = await client.list_tools()
        names = {entry.name for entry in listed.tools}
        assert names == {
            "engine_publish_resource",
            "engine_trace_events",
            "engine_resource_transaction",
            "engine_resource_recover",
            "engine_resource_batch",
            "engine_job_submit",
            "engine_job_control",
            "engine_job_result",
            "engine_session_open",
            "engine_session_call",
            "engine_session_control",
            "engine_version",
            "engine_objects",
            "fixture_state",
            "fixture_set",
            "snapshot_create",
            "snapshot_restore",
            "snapshot_release",
            "apply_change",
            "ui_preview",
            "project_preview",
            "project_preview_close",
            "project_preview_status",
            "project_preview_refresh",
        }
        version = await tool(client, "engine_version")
        assert version["major"] == 4
        policy = await tool(client, "engine_objects", operation="describe")
        assert policy["live_objects"] == 0
        parent = (await tool(client, "engine_objects", operation="create", params={"class": "Node"}))["handle"]
        child = (await tool(client, "engine_objects", operation="create", params={"class": "Node2D"}))["handle"]
        await tool(client, "engine_objects", operation="attach", params={"handle": child, "parent": parent})
        changed = await tool(
            client,
            "engine_objects",
            operation="set",
            params={"handle": child, "property": "position", "value": {"x": 5, "y": -3}},
        )
        assert changed["properties"]["position"] == {"x": 5, "y": -3}
        invalid = await client.call_tool(
            "engine_objects",
            {"operation": "set", "params": {"handle": child, "property": "script", "value": "res://bad.gd"}},
        )
        assert invalid.isError
        state = await tool(client, "engine_objects", operation="inspect", params={"handle": child})
        assert state == changed
        released = await tool(client, "engine_objects", operation="release", params={"handle": parent})
        assert set(released["released"]) == {parent, child} and released["live_objects"] == 0
        stale = await client.call_tool("engine_objects", {"operation": "inspect", "params": {"handle": child}})
        assert stale.isError
        invalid = await client.call_tool("engine_objects", {"operation": "call", "params": {}})
        assert invalid.isError
        invalid = await client.call_tool(
            "engine_objects", {"operation": "create", "params": {"class": "Node", "method": "server.shutdown"}}
        )
        assert invalid.isError and "-32602" in invalid.content[0].text
        assert (await tool(client, "engine_objects", operation="describe"))["live_objects"] == 0
        before = await tool(client, "fixture_state")
        assert before["value"] == 0
        created = await tool(client, "snapshot_create")
        await tool(client, "fixture_set", value=19)
        assert (await tool(client, "snapshot_restore", snapshot_id=created["snapshot_id"]))["value"] == 0
        await tool(client, "snapshot_release", snapshot_id=created["snapshot_id"])
        applied = await tool(client, "apply_change", value=42)
        assert applied["success"] and applied["state"]["value"] == 42 and applied["state"]["snapshots"] == 0
        failed = await tool(client, "apply_change", value=99, fail_after_change=True)
        assert (
            not failed["success"]
            and failed["rolled_back"]
            and failed["state"]["value"] == 42
            and failed["state"]["snapshots"] == 0
        )
        rejected = await client.call_tool("fixture_set", {"value": True})
        assert rejected.isError
        assert (await tool(client, "fixture_state"))["value"] == 42
        report = dict(
            status="passed",
            protocol_version=initialized.protocolVersion,
            tools=sorted(names),
            executable_sha256=hashlib.sha256(
                DEFAULT_BINARY.with_name(DEFAULT_BINARY.name.replace(".console.exe", ".exe")).read_bytes()
            ).hexdigest(),
            dependencies={name: importlib.metadata.version(name) for name in ["mcp", "pydantic", "pydantic-settings"]},
            checks=[
                "MCP initialize, initialized notification and tool discovery via SDK",
                "native owned objects: create, attach, set, inspect, subtree release and policy/stale-handle errors",
                "MCP tool reaches generated Godot binding",
                "snapshot/mutate/restore/release through real MCP calls",
                "composite success and simulated failure rollback leave no snapshot leak",
                "strict argument rejection preserves fixture",
            ],
            limitation="Real protocol client; no model planner or remote/mobile client acceptance. Single owned native child.",
        )
    (ARTIFACTS / "mcp-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
