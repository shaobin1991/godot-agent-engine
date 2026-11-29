"""Run the shipped edit, simulate, capture and rollback example through real MCP clients."""

import asyncio
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from verify_mcp import session, tool
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from project_files import collect
from verify_external_mcp import EDITOR, PACKAGE

ROOT = Path(__file__).resolve().parents[1]

PROJECT = '''config_version=5
[application]
config/name="Agent Release Example"
run/main_scene="res://example.tscn"
[rendering]
renderer/rendering_method="gl_compatibility"
[input]
move_right={"deadzone":0.5,"events":[]}
'''
SCENE = '''[gd_scene load_steps=2 format=3]
[ext_resource type="Script" path="res://example.gd" id="1"]
[node name="Example" type="Node2D"]
script = ExtResource("1")
[node name="Color" type="ColorRect" parent="."]
offset_left = 20.0
offset_top = 20.0
offset_right = 140.0
offset_bottom = 100.0
color = Color(0.2,0.8,0.4,1)
'''
SCRIPT = '''extends Node2D
@export var counter := 0
@export var rejected_value: int = 0:
    set(_value): rejected_value = 0
func _physics_process(_delta: float) -> void:
    counter += 1
    if Input.is_action_pressed("move_right"): $Color.position.x += 4
'''


async def native_example(project, output):
    config = output / "smoke-config.json"
    config.write_text(json.dumps(dict(preview_project=str(project), preview_scene="res://edited.tscn",
                                     preview_workspace="release-smoke")), encoding="utf-8")
    async with session(config) as (client, initialized):
        opened = await tool(client, "engine_session_open", project_path=str(project), scene="res://edited.tscn",
                            rendering=True, width=320, height=180)
        identity = opened["session_id"]
        handle = opened["runtime"]["root"]["handle"]
        try:
            async def call(operation, **params):
                return await tool(client, "engine_session_call", session_id=identity, operation=operation, params=params)
            marker = await call("find", path="UpstreamMarker")
            marker_state = await call("get", handle=marker["handle"], properties=["rotation"])
            assert abs(marker_state["properties"]["rotation"] - 0.25) < 0.00001
            before_image = await client.call_tool("engine_session_call", dict(session_id=identity, operation="capture"))
            assert not before_image.isError
            before_png = base64.b64decode(before_image.content[1].data, validate=True)
            snapshot = await call("snapshot_create")
            await call("input", action="move_right", pressed=True)
            advanced = await tool(client, "engine_session_call", session_id=identity, operation="step", params={"steps":3})
            assert advanced["advanced"] == 3
            state = await tool(client, "engine_session_call", session_id=identity, operation="get",
                               params={"handle":handle,"properties":["counter"]})
            assert state["properties"]["counter"] == 3, state
            await call("input", action="move_right", pressed=False)
            await call("step", steps=1)
            moved = await client.call_tool("engine_session_call", dict(session_id=identity, operation="capture"))
            assert not moved.isError
            png = base64.b64decode(moved.content[1].data, validate=True)
            metadata = json.loads(moved.content[0].text)
            assert png != before_png
            assert hashlib.sha256(png).hexdigest() == metadata["sha256"]
            (output / "smoke-before.png").write_bytes(before_png)
            (output / "smoke.png").write_bytes(png)
            restored_state = await call("snapshot_restore", snapshot_id=snapshot["snapshot_id"])
            restored = await client.call_tool("engine_session_call", dict(session_id=identity, operation="capture"))
            assert not restored.isError and base64.b64decode(restored.content[1].data) == before_png
            handle = restored_state["root"]["handle"]
            failed = await call("apply", changes=[
                {"handle":handle,"property":"counter","value":99},
                {"handle":handle,"property":"rejected_value","value":1},
            ])
            assert not failed["applied"] and failed["rolled_back"], failed
            current = await call("status")
            checked = await call("get", handle=current["root"]["handle"], properties=["counter"])
            assert checked["properties"]["counter"] == 0
        finally:
            await tool(client, "engine_session_control", operation="close", session_id=identity)
        return dict(editor_sha256=opened["editor_sha256"], protocol=initialized.protocolVersion, steps=4, png_sha256=metadata["sha256"], rollback=True)


async def upstream_edit(project, output):
    params = StdioServerParameters(command=shutil.which("node"), args=[str(PACKAGE / "build/index.js")],
                                   env={**os.environ, "GODOT_PATH":str(EDITOR), "DEBUG":"false"})
    with (output / "upstream-edit.stderr.log").open("w", encoding="utf-8") as log:
        async with stdio_client(params, errlog=log) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                added = await client.call_tool("add_node", dict(projectPath=str(project), scenePath="example.tscn",
                    parentNodePath="root", nodeType="Node2D", nodeName="UpstreamMarker", properties={"rotation":0.25}))
                assert not added.isError, added
                saved = await client.call_tool("save_scene", dict(projectPath=str(project), scenePath="example.tscn",newPath="edited.tscn"))
                assert not saved.isError and (project / "edited.tscn").is_file(), saved


def main():
    output = ROOT / "artifacts/release"
    output.mkdir(parents=True, exist_ok=True)
    # Source and extracted-package workflows use the same public MCP integration checks.
    subprocess.run([sys.executable, str(ROOT / "tools/verify_external_mcp.py")], check=True, timeout=180)
    with tempfile.TemporaryDirectory(prefix="release-example-", dir=output) as folder:
        project = Path(folder)
        for name, text in {"project.godot":PROJECT,"example.tscn":SCENE,"example.gd":SCRIPT}.items():
            (project / name).write_text(text, encoding="utf-8")
        asyncio.run(upstream_edit(project, output))
        original = collect(project)
        result = asyncio.run(native_example(project, output))
        assert collect(project) == original
    report = dict(status="passed", checks=["upstream edit/save consumed by native session in the same project", "action input and exact physics steps",
                                          "MCP changed pixels and digest", "snapshot image restoration",
                                          "failed compound edit rollback", "source preservation"],
                  result=result, scope="Real SDK clients, not an LLM-host or second-machine acceptance")
    (output / "smoke.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
