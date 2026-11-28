"""Run the shipped edit, simulate, capture and rollback example through real MCP clients."""

import asyncio
import base64
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from verify_mcp import session, tool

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
func _physics_process(_delta: float) -> void:
    counter += 1
    if Input.is_action_pressed("move_right"): $Color.position.x += 4
'''


async def native_example(project, output):
    config = output / "smoke-config.json"
    config.write_text(json.dumps(dict(preview_project=str(project), preview_scene="res://example.tscn",
                                     preview_workspace="release-smoke")), encoding="utf-8")
    async with session(config) as (client, initialized):
        version = await tool(client, "engine_version")
        opened = await tool(client, "engine_session_open", project_path=str(project), scene="res://example.tscn",
                            rendering=True, width=320, height=180)
        identity = opened["session_id"]
        handle = opened["runtime"]["root"]["handle"]
        try:
            async def call(operation, **params):
                return await tool(client, "engine_session_call", session_id=identity, operation=operation, params=params)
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
            await call("snapshot_restore", snapshot_id=snapshot["snapshot_id"])
            restored = await client.call_tool("engine_session_call", dict(session_id=identity, operation="capture"))
            assert not restored.isError and base64.b64decode(restored.content[1].data) == before_png
        finally:
            await tool(client, "engine_session_control", operation="close", session_id=identity)
        before = await tool(client, "fixture_state")
        failed = await tool(client, "apply_change", value=99, fail_after_change=True)
        assert failed["rolled_back"] and failed["state"]["value"] == before["value"]
        return dict(engine=version, protocol=initialized.protocolVersion, steps=4, png_sha256=metadata["sha256"], rollback=True)


def main():
    output = ROOT / "artifacts/release"
    output.mkdir(parents=True, exist_ok=True)
    # Source and extracted-package workflows use the same public MCP integration checks.
    subprocess.run([sys.executable, str(ROOT / "tools/verify_external_mcp.py")], check=True, timeout=180)
    with tempfile.TemporaryDirectory(prefix="release-example-", dir=output) as folder:
        project = Path(folder)
        for name, text in {"project.godot":PROJECT,"example.tscn":SCENE,"example.gd":SCRIPT}.items():
            (project / name).write_text(text, encoding="utf-8")
        original = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in project.iterdir()}
        result = asyncio.run(native_example(project, output))
        assert {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in project.iterdir()} == original
    report = dict(status="passed", checks=["upstream MCP edit/save/reload", "action input and exact physics steps",
                                          "MCP changed pixels and digest", "snapshot image restoration",
                                          "failed compound edit rollback", "source preservation"],
                  result=result, scope="Real SDK clients, not an LLM-host or second-machine acceptance")
    (output / "smoke.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
