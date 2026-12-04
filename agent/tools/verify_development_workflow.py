"""Exercise structured development, guarded edits, ordered observations and cropped pixels."""

import asyncio
import base64
import json
import tempfile
from pathlib import Path

from project_files import collect, digest
from runtime_projects import ROOT
from verification_workers import isolated_workers
from verify_mcp import session, tool
from verify_visual import pixels

SCRIPT = """extends Control
@export var ticks = 0
@export var shared: Gradient
@export var remove_target_at = -1
func _physics_process(_delta):
	ticks += 1
	if has_node("Panel/Target"):
		$Panel/Target.position.x += 1
		if ticks == remove_target_at:
			$Panel/Target.free()
"""
SCENE = """[gd_scene load_steps=4 format=3]
[ext_resource type="Script" path="res://main.gd" id="1"]
[ext_resource type="Script" path="res://shadow.gd" id="2"]
[sub_resource type="Gradient" id="Gradient"]
[node name="World" type="Control"]
layout_mode = 3
anchors_preset = 15
anchor_right = 1.0
anchor_bottom = 1.0
script = ExtResource("1")
shared = SubResource("Gradient")
[node name="Panel" type="Control" parent="."]
offset_left = 10.0
offset_top = 10.0
offset_right = 310.0
offset_bottom = 170.0
[node name="Target" type="ColorRect" parent="Panel"]
script = ExtResource("2")
offset_left = 20.0
offset_top = 20.0
offset_right = 100.0
offset_bottom = 60.0
color = Color(1, 0, 0, 1)
"""


def vector(kind, *values):
    return dict(**{"$type": kind}, values=list(values))


async def verify(project):
    before = collect(project, False)
    calls = 0
    async with session(forbid_native=True) as (client, _):
        listed = (await client.list_tools()).tools
        assert len(listed) == 15
        schema = next(t.inputSchema for t in listed if t.name == "engine_session_call")
        assert {"context", "observe"} <= set(schema["properties"]["operation"]["enum"])
        opened = await tool(
            client, "engine_session_open", project_path=str(project), scene="res://main.tscn", rendering=True
        )
        identity = opened["session_id"]

        async def raw(operation, **params):
            nonlocal calls
            calls += 1
            return await client.call_tool(
                "engine_session_call", dict(session_id=identity, operation=operation, params=params)
            )

        async def call(operation, **params):
            response = await raw(operation, **params)
            assert not response.isError, response
            return json.loads(response.content[0].text), response

        async def rejected(operation, **params):
            response = await raw(operation, **params)
            assert response.isError, response

        def png(response):
            images = [block for block in response.content if block.type == "image"]
            assert len(images) == 1
            return base64.b64decode(images[0].data)

        try:
            context, _ = await call("context", targets=[dict(path="Panel"), dict(path="Panel/Target")], children=2)
            assert context["scope"] == "isolated_runtime" and not context["saved_to_source"]
            assert context["source_snapshot_sha256"] == opened["source_content_sha256"]
            panel = context["targets"][0]["object"]["handle"]
            target = context["targets"][1]["object"]["handle"]
            assert any(
                p["name"] == "position" and p["type"] == "Vector2" and p["editable"]
                for p in context["targets"][1]["metadata"]
            )
            assert context["targets"][1]["layout"]["bounds"] == [30, 30, 80, 40]
            assert context["targets"][1]["ancestors_truncated"]
            created, _ = await call("create_node", **{"class": "ColorRect", "name": "Created", "parent": panel})
            changes = [
                dict(handle=created["handle"], property=name, value=value)
                for name, value in [
                    ("position", vector("Vector2", 120, 70)),
                    ("size", vector("Vector2", 50, 30)),
                    ("color", vector("Color", 0, 1, 0, 1)),
                ]
            ]
            await rejected("apply", changes=changes, expected_revision=context["revision"])
            fresh, _ = await call("context", targets=[dict(handle=created["handle"])])
            applied, _ = await call(
                "apply", changes=changes, expected_revision=fresh["revision"], expected_generation=fresh["generation"]
            )
            assert applied["applied"]
            after, _ = await call("context", targets=[dict(path="Panel/Created")])
            assert after["targets"][0]["layout"]["bounds"] == [130, 80, 50, 30]
            await rejected(
                "set",
                handle=created["handle"],
                property="color",
                value=vector("Color", 0, 0, 1, 1),
                expected_generation=999,
            )
            await call(
                "set",
                handle=created["handle"],
                property="color",
                value=vector("Color", 0, 1, 0, 1),
                expected_generation=after["generation"],
                expected_revision=after["revision"],
            )
            await rejected(
                "set",
                handle=created["handle"],
                property="color",
                value=vector("Color", 0, 0, 1, 1),
                expected_revision=after["revision"],
            )
            unchanged, _ = await call("get", handle=created["handle"], properties=["color"])
            assert unchanged["properties"]["color"]["values"] == [0, 1, 0, 1]
            root, _ = await call("context", targets=[dict(path=".", properties=["ticks", "shared"])], ancestors=0)
            root_handle = root["targets"][0]["object"]["handle"]
            resource = root["targets"][0]["properties"]["shared"]["handle"]
            resource_context, _ = await call("context", targets=[dict(handle=resource)])
            assert resource_context["targets"][0]["object"]["class"] == "Gradient"
            observed, response = await call(
                "observe", steps=3, inspect=[dict(handle=root_handle, properties=["ticks"])], layout_handles=[target]
            )
            assert observed["advanced"] == observed["logical_tick"] == 3
            assert observed["state"][0]["properties"]["ticks"] == 3
            assert observed["layout"]["targets"][0]["bounds"][0] == 33
            assert not observed["deferred_flushed"] and not any(c.type == "image" for c in response.content)
            image_observation, response = await call(
                "observe",
                steps=2,
                inspect=[dict(handle=root_handle, properties=["ticks"])],
                layout_handles=[target],
                image=dict(target=target),
            )
            assert image_observation["state"][0]["properties"]["ticks"] == image_observation["logical_tick"] == 5
            assert image_observation["image"]["region"] == [35, 30, 80, 40]
            width, height, pixel = pixels(png(response))
            assert (width, height) == (80, 40) and pixel(20, 20) == (255, 0, 0), (width, height, pixel(20, 20))
            full_meta, full_response = await call("capture")
            _, _, full_pixel = pixels(png(full_response))
            assert all(pixel(x, y) == full_pixel(x + 35, y + 30) for x in range(width) for y in range(height))
            partial, partial_response = await call("capture", region=[-5, -5, 20, 20])
            assert partial["region"] == [0, 0, 15, 15] and pixels(png(partial_response))[:2] == (15, 15)
            padded, _ = await call("capture", target=created["handle"], padding=4)
            assert padded["region"] == [126, 76, 58, 38]
            await call("set", handle=created["handle"], property="scale", value=vector("Vector2", 2, 2))
            scaled, _ = await call("capture", target=created["handle"])
            assert scaled["region"] == [130, 80, 100, 60]
            state_before, _ = await call("status")
            for params in [
                dict(steps=1, image={"region": [0, 0, 0, 1]}),
                dict(steps=1, inspect=[dict(handle=target, properties=["missing_property"])]),
                dict(steps=True),
                dict(steps=601),
                dict(image=True),
                dict(steps=1, expected_revision=-1),
                dict(steps=1, layout_handles=["foreign:1:1"]),
            ]:
                await rejected("observe", **params)
            for params in [
                dict(target=target, region=[0, 0, 1, 1]),
                dict(padding=1),
                dict(region=[0, 0, True, 1]),
                dict(region=[1000, 1000, 1, 1]),
                dict(target=root_handle, padding=300),
            ]:
                await rejected("capture", **params)
            for params in [
                dict(targets=[]),
                dict(targets=[dict(path=".")] * 9),
                dict(targets=[dict(path=".", handle=target)]),
                dict(targets=[dict(path="../")]),
                dict(targets=[dict(path=".")], ancestors=5),
                dict(targets=[dict(path=".")], expected_generation=999),
            ]:
                await rejected("context", **params)
            state_after, _ = await call("status")
            assert state_after["logical_tick"] == state_before["logical_tick"] == 5
            assert state_after["physics_frames"] == full_meta["physics_frames"]
            assert collect(project, False) == before
            await call("set", handle=root_handle, property="remove_target_at", value=6)
            failed = await raw("observe", steps=1, layout_handles=[target])
            assert failed.isError and "after 1 frames" in failed.content[0].text, failed
            advanced, _ = await call("status")
            assert advanced["logical_tick"] == 6
            exported, _ = await call("export_scene")
            saved = await tool(
                client,
                "engine_publish_resource",
                project_path=str(project),
                resource="res://saved.tscn",
                content=exported["content"],
            )
            assert saved["resource"] == "res://saved.tscn" and (project / "saved.tscn").is_file()
            assert "Created" in (project / "saved.tscn").read_text(encoding="utf-8")
            assert all(digest(project / name) == value for name, value in before.items())
            assert not (project / ".godot").exists()
        finally:
            await tool(client, "engine_session_control", operation="close", session_id=identity)
        headless = await tool(client, "engine_session_open", project_path=str(project), scene="res://main.tscn")
        try:
            identity = headless["session_id"]
            await rejected("observe", steps=1, image={})
            status, _ = await call("status")
            assert status["logical_tick"] == 0
        finally:
            await tool(client, "engine_session_control", operation="close", session_id=identity)
    return dict(
        status="passed",
        default_tools=15,
        runtime_calls=calls,
        checks=[
            "typed development context and related layout",
            "guarded edits and explicit resource publication",
            "ordered exact steps, property/layout samples and optional image",
            "target/region/padding/scaled crops match full pixels",
            "invalid inputs do not advance simulation",
            "headless image rejection",
            "source isolation and cleanup",
        ],
        limitations="SDK client, not native model-host or token acceptance; crops reduce returned pixels, not full rendering work.",
    )


def main():
    with isolated_workers(), tempfile.TemporaryDirectory(prefix="development-check-", dir=ROOT / "artifacts") as tmp:
        project = Path(tmp)
        (project / "project.godot").write_text(
            'config_version=5\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n', encoding="utf-8"
        )
        (project / "main.gd").write_text(SCRIPT, encoding="utf-8")
        (project / "shadow.gd").write_text(
            'extends ColorRect\n@warning_ignore("native_method_override")\n'
            "func get_viewport() -> Viewport:\n\treturn null\n",
            encoding="utf-8",
        )
        (project / "main.tscn").write_text(SCENE, encoding="utf-8")
        report = asyncio.run(verify(project))
    (ROOT / "artifacts/development-workflow-verification.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
