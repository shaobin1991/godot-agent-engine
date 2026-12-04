"""Exercise bounded, read-only layout diagnostics through the default MCP adapter."""

import asyncio
import json
import tempfile
from pathlib import Path

from project_files import collect
from runtime_projects import ROOT
from verification_workers import isolated_workers
from verify_mcp import session, tool

SCRIPT = """extends Node
@export var callbacks = 0
@export var request_layout = false:
	set(value):
		request_layout = value
		if value and has_node("Box/A"):
			$Box/A.custom_minimum_size.x = 250
			call_deferred("count_callback")

func count_callback():
	callbacks += 1

func control(parent, label, pos, dimensions):
	var item = Control.new()
	item.name = label
	item.position = pos
	item.size = dimensions
	parent.add_child(item)
	return item

func viewport(parent, label, dimensions):
	var item = SubViewport.new()
	item.name = label
	item.size = dimensions
	item.render_target_update_mode = SubViewport.UPDATE_DISABLED
	parent.add_child(item)
	return item

func _ready():
	control(self, "Outside", Vector2(300, 160), Vector2(40, 40))
	var clip = control(self, "Clip", Vector2(10, 10), Vector2(100, 100))
	clip.clip_contents = true
	control(clip, "Full", Vector2(110, 10), Vector2(30, 30))
	control(clip, "Partial", Vector2(80, 10), Vector2(40, 30))
	var top = control(clip, "Top", Vector2(120, 20), Vector2(30, 30))
	top.top_level = true
	var plain = Node.new()
	plain.name = "Plain"
	clip.add_child(plain)
	control(plain, "Independent", Vector2(120, 20), Vector2(30, 30))
	var hidden = control(self, "Hidden", Vector2.ZERO, Vector2(30, 30))
	hidden.hide()
	control(hidden, "Child", Vector2.ZERO, Vector2(20, 20))
	control(self, "Culled", Vector2.ZERO, Vector2(20, 20)).visibility_layer = 2
	get_viewport().canvas_cull_mask = 1
	var rotated_clip = control(self, "RotatedClip", Vector2(100, 100), Vector2(100, 100))
	rotated_clip.clip_contents = true
	rotated_clip.rotation = PI / 4
	control(rotated_clip, "Child", Vector2(80, 10), Vector2(40, 30))
	var small = viewport(self, "Small", Vector2i(100, 100))
	control(small, "Rotated", Vector2(106, 96), Vector2(100, 10)).rotation = PI / 4
	var nested = viewport(self, "Nested", Vector2i(200, 100))
	control(nested, "Child", Vector2(190, 10), Vector2(30, 20))
	var mirror = control(self, "Mirror", Vector2(50, 20), Vector2(20, 30))
	mirror.scale.x = -1
	var box = HBoxContainer.new()
	box.name = "Box"
	box.size = Vector2(300, 40)
	add_child(box)
	control(box, "A", Vector2.ZERO, Vector2.ZERO).custom_minimum_size = Vector2(100, 30)
	control(box, "B", Vector2.ZERO, Vector2.ZERO).custom_minimum_size = Vector2(100, 30)
	var chain = self
	for i in 66:
		chain = control(chain, "Deep" + str(i), Vector2.ZERO, Vector2(10, 10))
	var bounded = control(self, "Bounded", Vector2.ZERO, Vector2(100, 100))
	for i in 16:
		bounded.clip_contents = true
		bounded = control(bounded, "Long" + str(i) + "x".repeat(100), Vector2.ZERO, Vector2(10, 10))
	bounded.name = "Leaf"
	var camera_view = viewport(self, "CameraView", Vector2i(1280, 720))
	var camera = Camera2D.new()
	camera.name = "Camera"
	camera.position = Vector2(640, 360)
	camera_view.add_child(camera)
	control(camera_view, "World", Vector2(1180, 650), Vector2(180, 100))
	var hud = CanvasLayer.new()
	hud.name = "HUD"
	camera_view.add_child(hud)
	control(hud, "UI", Vector2(1180, 650), Vector2(180, 100))
	camera.make_current()
	camera.force_update_scroll()
	var mask = control(self, "Mask", Vector2.ZERO, Vector2(50, 50))
	mask.clip_children = CanvasItem.CLIP_CHILDREN_ONLY
	control(mask, "Child", Vector2.ZERO, Vector2(20, 20))
	var routed = CanvasLayer.new()
	routed.name = "Routed"
	routed.custom_viewport = nested
	add_child(routed)
	control(routed, "Child", Vector2.ZERO, Vector2(20, 20))
	var shadow = control(self, "Shadow", Vector2.ZERO, Vector2(20, 30))
	shadow.set_script(load("res://shadow.gd"))
"""


async def verify(project):
    source = collect(project, False)
    async with session(forbid_native=True) as (client, _):
        listed = (await client.list_tools()).tools
        call_schema = next(t.inputSchema for t in listed if t.name == "engine_session_call")
        assert len(listed) == 15 and "inspect_layout" in call_schema["properties"]["operation"]["enum"]
        opened = await tool(client, "engine_session_open", project_path=str(project), scene="res://layout.tscn")
        identity = opened["session_id"]

        async def call(operation, **params):
            return await tool(client, "engine_session_call", session_id=identity, operation=operation, params=params)

        async def rejected(operation, **params):
            response = await client.call_tool(
                "engine_session_call", dict(session_id=identity, operation=operation, params=params)
            )
            assert response.isError, response

        async def find(path):
            return (await call("find", path=path))["handle"]

        async def inspect(*handles, **params):
            return await call("inspect_layout", handles=list(handles), **params)

        async def descend(handle, count):
            for _ in range(count):
                handle = (await call("nodes", parent=handle, limit=1))["nodes"][0]["handle"]
            return handle

        try:
            names = [
                "Outside",
                "Clip/Full",
                "Clip/Partial",
                "Clip/Top",
                "Clip/Plain/Independent",
                "Hidden/Child",
                "Culled",
                "RotatedClip/Child",
                "Small/Rotated",
                "Nested/Child",
                "Mirror",
                "Box/B",
            ]
            handles = {name: await find(name) for name in names}
            root = await find(".")
            before = await call("status")
            first = await inspect(*[handles[name] for name in names[:8]])
            rows = dict(zip(names[:8], first["targets"], strict=True))
            assert first["layout_settlement"] == "not_certified" and first["pixel_visibility"] == "not_evaluated"
            assert rows["Outside"]["overflow"]["right"] == rows["Outside"]["overflow"]["bottom"] == 20
            assert rows["Clip/Full"]["viewport_intersection_area"] == 900
            assert rows["Clip/Full"]["remaining_geometry_area"] == 0
            assert rows["Clip/Partial"]["remaining_geometry_area"] == 600
            assert (
                rows["Clip/Top"]["remaining_geometry_area"]
                == rows["Clip/Plain/Independent"]["remaining_geometry_area"]
                == 900
            )
            assert not rows["Hidden/Child"]["tree_visible"]
            assert rows["Culled"]["tree_visible"] and rows["Culled"]["filtered_canvas_depths"] == [0]
            assert rows["RotatedClip/Child"]["remaining_geometry_area"] is None
            second = await inspect(*[handles[name] for name in names[8:]])
            assert second["targets"][0]["viewport_intersection_area"] == 0
            assert second["targets"][1]["overflow"]["right"] == 20
            assert second["targets"][2]["geometry_area"] == second["targets"][2]["remaining_geometry_area"] == 600
            world = await find("CameraView/World")
            hud = await find("CameraView/HUD/UI")
            camera_before = await inspect(world, hud)
            assert camera_before["targets"][0]["overflow"]["right"] == 80
            assert camera_before["targets"][1]["overflow"]["bottom"] == 30
            await call(
                "set",
                handle=await find("CameraView/Camera"),
                property="position",
                value={"$type": "Vector2", "values": [740, 360]},
            )
            await call("step", steps=1)
            camera_after = await inspect(world, hud)
            assert camera_after["targets"][0]["bounds"] != camera_before["targets"][0]["bounds"]
            assert camera_after["targets"][1] == camera_before["targets"][1]
            mask = (await inspect(await find("Mask/Child")))["targets"][0]
            assert mask["remaining_geometry_area"] is None and "canvas_item_clip_children" in mask["unknown"]
            await rejected("inspect_layout", handles=[await find("Routed/Child")])
            after = await call("status")
            for key in ["revision", "logical_tick", "physics_frames", "process_frames"]:
                assert before[key] == first[key] == second[key], (key, before, second)
                assert camera_after[key] == after[key], (key, camera_after, after)
            await call("set", handle=await find("RotatedClip"), property="rotation", value=0.000001)
            assert (await inspect(handles["RotatedClip/Child"]))["targets"][0]["remaining_geometry_area"] is None
            await call("set", handle=root, property="request_layout", value=True)
            pending = await call("status")
            layout = await inspect(handles["Box/B"])
            assert layout["targets"][0]["bounds"][0] == 104
            assert (await call("get", handle=root, properties=["callbacks"]))["properties"]["callbacks"] == 0
            assert (await call("status"))["physics_frames"] == pending["physics_frames"]
            await call("step", steps=1)
            assert (await call("get", handle=root, properties=["callbacks"]))["properties"]["callbacks"] == 1
            assert (await inspect(handles["Box/B"]))["targets"][0]["bounds"][0] == 254
            for params in [
                dict(handles=[]),
                dict(handles=[handles["Outside"]] * 9),
                dict(handles=[handles["Outside"]] * 2),
                dict(handles=[root]),
                dict(handles=["foreign:1:1"]),
                dict(handles=True),
                dict(handles=[True]),
                dict(handles=[handles["Outside"]], tolerance=True),
                dict(handles=[handles["Outside"]], tolerance=-1),
                dict(handles=[handles["Outside"]], tolerance=17),
                dict(handles=[handles["Outside"]], flush=True),
            ]:
                await rejected("inspect_layout", **params)
            await rejected("inspect_layout", handles=[await descend(await find("Deep0"), 65)])
            bounded = (await inspect(await descend(await find("Bounded"), 16)))["targets"][0]
            assert bounded["clip_ancestor_count"] == 16 and len(bounded["clip_ancestors"]) == 8
            assert bounded["clip_ancestors_truncated"]
            assert all(len(c["name"]) <= 64 for c in bounded["clip_ancestors"])
            await call("release_handle", handle=handles["Outside"])
            await rejected("inspect_layout", handles=[handles["Outside"]])
            resource = await call("create_resource", **{"class": "Gradient"})
            await rejected("inspect_layout", handles=[resource["handle"]])
            shadow = await find("Shadow")
            assert (await inspect(shadow))["targets"][0]["geometry_area"] == 600
            assert (await call("get", handle=shadow, properties=["calls"]))["properties"]["calls"] == 0
            await call("resume")
            await rejected("inspect_layout", handles=[handles["Mirror"]])
            await call("pause")
        finally:
            closed = await tool(client, "engine_session_control", operation="close", session_id=identity)
            assert closed["closed"]
        assert not (await tool(client, "engine_session_control", operation="list"))["sessions"]
    assert collect(project, False) == source
    return dict(
        status="passed",
        default_tools=15,
        diagnostic_service_started=False,
        checks=[
            "viewport overflow, ancestor clips and CanvasItem boundaries",
            "hidden and layer filters",
            "rotated target, negative scale and nested viewport",
            "unknown rotated ancestor clip",
            "read-only paused observation and deferred layout without implicit callbacks",
            "invalid, stale, duplicate and non-Control handles",
            "target, depth and output budgets",
            "source isolation and session cleanup",
        ],
        limits="Generic runtime scenes; no model-host, rendered-pixel or token acceptance.",
    )


def main():
    with tempfile.TemporaryDirectory(prefix="layout-check-", dir=ROOT / "artifacts") as folder:
        project = Path(folder)
        (project / "project.godot").write_text("config_version=5\n", encoding="utf-8")
        (project / "layout.gd").write_text(SCRIPT, encoding="utf-8")
        (project / "shadow.gd").write_text(
            'extends Control\n@export var calls = 0\n@warning_ignore("native_method_override")\n'
            "func get_size() -> Vector2:\n\tcalls += 1\n\treturn Vector2(999,999)\n",
            encoding="utf-8",
        )
        (project / "layout.tscn").write_text(
            '[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://layout.gd" id="1"]\n'
            '[node name="Layout" type="Node"]\nscript = ExtResource("1")\n',
            encoding="utf-8",
        )
        report = asyncio.run(verify(project))
    (ROOT / "artifacts/scene-layout-verification.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    with isolated_workers():
        main()
