"""Compare both legacy catalogs and run a full edit/observe cycle on one connection."""
import asyncio
import json
import os
import shutil
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import McpError
from project_files import collect
from release_smoke import PROJECT, SCENE, SCRIPT, native_example
from runtime_projects import ARTIFACTS, ROOT
from verify_external_mcp import EDITOR, PACKAGE
from verify_mcp import session, tool
from companion import sources


@asynccontextmanager
async def connect(entry, *, extended=False, diagnostics=False, editor=None):
    env = dict(os.environ, GODOT_PATH=str(editor or EDITOR))
    env.pop("GODOT_AGENT_ROOT", None)
    if extended:
        env["GODOT_AGENT_ROOT"] = str(ROOT.parent)
    params = StdioServerParameters(command=shutil.which("node"), env=env,
                                   args=[str(entry)] + (["--diagnostics"] if diagnostics else []))
    async with stdio_client(params) as streams:
        async with ClientSession(*streams) as client:
            initialized = await client.initialize()
            yield client, initialized


async def catalog(client):
    entries = (await client.list_tools()).tools
    result = {t.name: (t.inputSchema, t.outputSchema) for t in entries}
    assert len(result) == len(entries)
    return result


async def verify(entry, output, install=False):
    if not install:
        async with connect(PACKAGE / "build/index.js") as (client, _):
            original = await catalog(client)
        assert len(original) == 14
        async with connect(entry) as (client, _):
            project_tools = await catalog(client)
            assert project_tools.keys() == original.keys() | {"list_project_files", "editor_log", "attach_csharp_script"}
            assert all(project_tools[name] == schema for name, schema in original.items())
            assert not (await client.call_tool("get_godot_version", {})).isError
    for diagnostics in ((False,) if install else (True, False)):
        if not install:
            async with session(diagnostics=diagnostics) as (legacy, _):
                expected = await catalog(legacy)
            assert len(expected) == (24 if diagnostics else 15)
        async with connect(entry, extended=True, diagnostics=diagnostics) as (client, initialized):
            actual = await catalog(client)
            if not install:
                assert project_tools.keys().isdisjoint(expected)
                assert actual == project_tools | expected, [k for k in project_tools | expected if actual.get(k) != (project_tools | expected)[k]]
            assert len(actual) == (41 if diagnostics else 32)
            assert not (await client.call_tool("get_godot_version", {})).isError
            print("Tool count:", len(actual), flush=True)
            if diagnostics:
                assert (await tool(client, "engine_version"))["major"] == 4
                await tool(client, "fixture_set", value=42)
                assert (await client.call_tool("fixture_set", {"value": True})).isError
                assert (await tool(client, "fixture_state"))["value"] == 42
                continue
            for name, args in [
                ("engine_job_control", {"operation": "list"}),
                ("engine_resource_batch", {"operation": "list"}),
                ("engine_trace_events", {"limit": 5}),
            ]:
                assert isinstance(await tool(client, name, **args), dict)
            try:
                await client.call_tool("fixture_state", {})
            except McpError as error:
                assert error.error.code == -32601
            else:
                raise AssertionError("Diagnostic tool unexpectedly available")
            results = await asyncio.gather(*(tool(client, "engine_session_control", operation="list") for _ in range(4)))
            assert all(r["sessions"] == [] for r in results)
            with tempfile.TemporaryDirectory(dir=output) as folder:
                project = Path(folder)
                for name, text in {"project.godot": PROJECT, "example.tscn": SCENE, "example.gd": SCRIPT}.items():
                    (project / name).write_text(text, encoding="utf-8")
                for name, args in [
                    ("add_node", dict(parentNodePath="root", nodeType="Node2D", nodeName="UpstreamMarker",
                                      properties={"rotation": 0.25})),
                    ("save_scene", dict(newPath="edited.tscn")),
                ]:
                    response = await client.call_tool(name, dict(projectPath=str(project), scenePath="example.tscn", **args))
                    assert not response.isError, response
                listing = await tool(client, "list_project_files", projectPath=str(project), kind="scene")
                assert listing == {"files": ["res://edited.tscn", "res://example.tscn"], "total": 2, "nextCursor": None}
                before = collect(project)
                result = await native_example(project, output, connected=(client, initialized))
                assert before == collect(project)
                assert (await tool(client, "engine_session_control", operation="list"))["sessions"] == []
                return result


if __name__ == "__main__":
    install = sys.argv[1:] == ["--install"]
    output = ARTIFACTS / ("release" if install else "unified-mcp")
    output.mkdir(parents=True, exist_ok=True)
    entry = sources()["build/index.js"]
    result = asyncio.run(verify(entry, output, install))
    (output / "smoke.json").write_text(json.dumps(dict(status="passed", result=result), indent=2) + "\n")
    print(json.dumps(result))
