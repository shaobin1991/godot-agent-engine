"""Verify saved source context and explicitly scoped runtime property rollback."""

import asyncio
import json
import shutil
import tempfile
import time
from pathlib import Path

from engine_workspace import EngineWorkspace
from owned_process import run
from project_files import collect, digest
from runtime_projects import ROOT
from verification_workers import isolated_workers
from verify_mcp import session, tool

SCRIPT = """extends Control
@export var aliases: Array[Gradient] = []
var sealed = false
@export var guarded = 0:
	set(value):
		if not sealed:
			guarded = value
		if value == 3:
			sealed = true
@export var limited = 1:
	set(value):
		if value <= 10:
			limited = value
@export var sabotage = false:
	set(value):
		sabotage = value
		if value and has_node("Target"):
			$Target.free()
var opaque: RID
func _ready():
	var shared = Gradient.new()
	aliases.assign([shared, shared])
	opaque = RenderingServer.canvas_item_create()
	set_meta("opaque", opaque)
func reference_singleton():
	return Singleton.value
func _exit_tree():
	if opaque.is_valid():
		RenderingServer.free_rid(opaque)
"""
BASE = """[gd_scene load_steps=2 format=3]
[ext_resource type="Script" path="res://main.gd" id="1"]
[node name="Root" type="Control"]
script = ExtResource("1")
offset_right = 300.0
[node name="Target" type="Control" parent="."]
offset_left = 20.0
offset_top = 30.0
offset_right = 100.0
offset_bottom = 70.0
"""
CHILD = """[gd_scene load_steps=2 format=3]
[sub_resource type="Gradient" id="G"]
[node name="Child" type="Node"]
metadata/shared = SubResource("G")
[node name="Label" type="Label" parent="."]
text = "Saved child"
"""
SCENE = """[gd_scene load_steps=3 format=3]
[ext_resource type="PackedScene" path="res://base.tscn" id="1"]
[ext_resource type="PackedScene" path="res://child.tscn" id="2"]
[node name="Root" instance=ExtResource("1")]
offset_left = 12.0
[node name="Child" parent="." instance=ExtResource("2")]
[node name="Label" parent="Child" index="0"]
text = "Override child"
"""


async def verify(project):
    before = collect(project, False)
    marker = project.parent / (project.name + ".flag")
    autoload_marker = project.parent / (project.name + ".autoload.flag")
    async with session(forbid_native=True) as (client, _):
        assert len((await client.list_tools()).tools) == 15

        async def saved(**context):
            job = await tool(
                client,
                "engine_job_submit",
                kind="saved_scene_context",
                project_path=str(project),
                scene="res://main.tscn",
                context=context,
            )
            try:
                deadline = time.monotonic() + 120
                while True:
                    row = await tool(client, "engine_job_control", operation="status", job_id=job["job_id"])
                    if row["state"] in {"completed", "failed", "canceled", "timed_out"}:
                        return row
                    assert time.monotonic() < deadline, row
                    await asyncio.sleep(0.1)
            finally:
                await tool(client, "engine_job_control", operation="release", job_id=job["job_id"])

        targets = [
            dict(path=".", properties=["offset_left", "offset_right", "mouse_filter", "script", "limited"]),
            dict(path="Child/Label", properties=["text"]),
            dict(path="Child", properties=["metadata/shared"]),
        ]
        result = await saved(targets=targets, children=2)
        assert result["state"] == "completed", result
        result = result["result"]
        context = result["context"]
        assert context["scope"] == "saved_source" and not context["scene_instantiated"]
        assert context["scene_sha256"] == digest(project / "main.tscn")
        root, label, child = context["targets"]
        assert root["properties"]["offset_left"]["value"] == 12
        assert root["properties"]["offset_left"]["origin_scene"] == "res://main.tscn"
        assert root["properties"]["offset_right"]["value"] == 300
        assert root["properties"]["offset_right"]["origin_scene"] == "res://base.tscn"
        assert root["properties"]["mouse_filter"]["value_state"] == "default_not_materialized"
        assert root["properties"]["limited"]["type"] == "int"
        assert root["properties"]["script"]["value"]["$type"] == "SavedResource"
        assert label["properties"]["text"]["value"] == "Override child"
        assert child["properties"]["metadata/shared"]["value"]["class"] == "Gradient"
        assert child["children_truncated"] is False
        assert not marker.exists()
        assert not autoload_marker.exists()
        source_version = result["source_content_sha256"]
        for options in [dict(targets=[dict(path="../")]), dict(targets=targets, expected_source_sha256="0" * 64)]:
            assert (await saved(**options))["state"] == "failed"
        # Publish one source override, then consume the newly saved version rather than a runtime edit.
        await tool(
            client,
            "engine_publish_resource",
            project_path=str(project),
            resource="res://main.tscn",
            content=SCENE.replace("12.0", "18.0"),
            expected_sha256=context["scene_sha256"],
        )
        marker.unlink(missing_ok=True)
        autoload_marker.unlink(missing_ok=True)
        refreshed = await saved(targets=[dict(path=".", properties=["offset_left"])])
        assert refreshed["state"] == "completed", refreshed
        assert refreshed["result"]["source_content_sha256"] != source_version
        assert refreshed["result"]["context"]["targets"][0]["properties"]["offset_left"]["value"] == 18
        assert not marker.exists() and not autoload_marker.exists()
        assert (await saved(targets=targets, expected_source_sha256=source_version))["state"] == "failed"

        opened = await tool(client, "engine_session_open", project_path=str(project), scene="res://main.tscn")
        identity = opened["session_id"]
        assert marker.read_text() == "instantiated"
        assert autoload_marker.read_text() == "autoload"
        marker.unlink()
        autoload_marker.unlink()

        async def raw(operation, **params):
            return await client.call_tool(
                "engine_session_call", dict(session_id=identity, operation=operation, params=params)
            )

        async def call(operation, **params):
            response = await raw(operation, **params)
            assert not response.isError, response
            return json.loads(response.content[0].text)

        def vector(x, y):
            return {"$type": "Vector2", "values": [x, y]}

        try:
            root = (await call("find", path="."))["handle"]
            target = (await call("find", path="Target"))["handle"]
            change = dict(handle=target, property="position", value=vector(50, 60))
            assert (await raw("apply", changes=[change])).isError
            updated = await call("apply", changes=[change], rollback_scope="properties")
            assert updated["applied"] and updated["rollback_scope"] == "properties"
            assert (await call("get", handle=target, properties=["position"]))["properties"]["position"]["values"] == [
                50,
                60,
            ]
            failed = await call(
                "apply",
                rollback_scope="properties",
                changes=[
                    dict(handle=target, property="position", value=vector(90, 100)),
                    dict(handle=root, property="limited", value=999),
                ],
            )
            assert not failed["applied"] and failed["rolled_back"] and failed["rollback_scope"] == "properties"
            assert (await call("get", handle=target, properties=["position"]))["properties"]["position"]["values"] == [
                50,
                60,
            ]
            assert (await call("get", handle=root, properties=["limited"]))["properties"]["limited"] == 1
            assert (await raw("apply", changes=[change, change], rollback_scope="properties")).isError
            assert (await raw("apply", changes=[change], rollback_scope="properties", expected_revision=0)).isError
            aliases = (await call("get", handle=root, properties=["aliases"]))["properties"]["aliases"]
            assert aliases[0] == aliases[1]
            replacement = await call("create_resource", **{"class": "Gradient"})
            replacement = {"$type": "Object", "handle": replacement["handle"]}
            failed_alias = await call(
                "apply",
                rollback_scope="properties",
                changes=[
                    dict(handle=root, property="aliases", value=[replacement, replacement]),
                    dict(handle=root, property="limited", value=999),
                ],
            )
            assert failed_alias["rolled_back"] and not failed_alias["applied"]
            assert (await call("get", handle=root, properties=["aliases"]))["properties"]["aliases"] == aliases
            resource = aliases[0]["handle"]
            colors = (await call("get", handle=resource, properties=["colors"]))["properties"]["colors"]
            changed_colors = {"$type": "PackedColorArray", "items": [{"$type": "Color", "values": [1, 0, 0, 1]}]}
            failed_colors = await call(
                "apply",
                rollback_scope="properties",
                changes=[
                    dict(handle=resource, property="colors", value=changed_colors),
                    dict(handle=root, property="limited", value=999),
                ],
            )
            assert failed_colors["rolled_back"] and not failed_colors["applied"]
            assert (await call("get", handle=resource, properties=["colors"]))["properties"]["colors"] == colors
            failed_restore = await call(
                "apply",
                rollback_scope="properties",
                changes=[
                    dict(handle=root, property="guarded", value=3),
                    dict(handle=root, property="limited", value=999),
                ],
            )
            assert (
                not failed_restore["applied"]
                and not failed_restore["rolled_back"]
                and "guarded" in failed_restore["restore_error"]
            )
            destroyed = await call(
                "apply",
                rollback_scope="properties",
                changes=[
                    change,
                    dict(handle=root, property="sabotage", value=True),
                ],
            )
            assert not destroyed["applied"] and not destroyed["rolled_back"] and destroyed["restore_error"]
        finally:
            await tool(client, "engine_session_control", operation="close", session_id=identity)
        after = collect(project, False)
        assert all(after[name] == value for name, value in before.items() if name != "main.tscn")
        assert not (project / ".godot").exists() and not marker.exists()
    return dict(
        status="passed",
        checks=[
            "saved inheritance, instance overrides, typed properties and resource references without target instantiation",
            "source version, stale rejection, explicit publication and reread",
            "explicit property-only apply bypasses unrelated opaque state; default scene scope remains strict",
            "failed setters restore selected values without changing surviving handles; freed targets report failed recovery",
            "source isolation and owned worker cleanup",
        ],
    )


def main():
    with isolated_workers(), tempfile.TemporaryDirectory(prefix="authoring-check-", dir=ROOT / "artifacts") as folder:
        project = Path(folder)
        (project / "project.godot").write_text(
            'config_version=5\n[autoload]\nSingleton="*res://singleton.gd"\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n'
        )
        marker = project.parent / (project.name + ".flag")
        autoload_marker = project.parent / (project.name + ".autoload.flag")
        (project / "singleton.gd").write_text(
            "extends Node\nvar value = 1\nfunc _init():\n\tFileAccess.open("
            + json.dumps(autoload_marker.as_posix())
            + ', FileAccess.WRITE).store_string("autoload")\n',
            encoding="utf-8",
        )
        script = (
            SCRIPT
            + "\nfunc _init():\n\tFileAccess.open("
            + json.dumps(marker.as_posix())
            + ', FileAccess.WRITE).store_string("instantiated")\n'
        )
        for name, content in {"main.gd": script, "base.tscn": BASE, "child.tscn": CHILD, "main.tscn": SCENE}.items():
            (project / name).write_text(content, encoding="utf-8")
        try:
            report = asyncio.run(verify(project))
            with EngineWorkspace(ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe") as worker:
                guard_project = worker.root / "guard-project"
                shutil.copytree(project, guard_project)
                guard = worker.root / "guard.gd"
                (guard_project / "reader.gd").write_text(
                    "extends RefCounted\nfunc value():\n\treturn Singleton.value\n"
                )
                guard.write_text(
                    'extends SceneTree\nfunc _initialize():\n\tget_root().get_node("Singleton").value = 42\n'
                    '\tvar reader = load("res://reader.gd").new()\n'
                    '\tvar prepared = ClassDB.class_call_static("AgentResourceInfo", "prepare_autoload_metadata")\n'
                    "\tif prepared or reader.value() != 42:\n\t\tquit(1)\n\t\treturn\n"
                    '\tprint("AUTOLOAD_GUARD_PASSED")\n\tquit()\n'
                )
                result = run(
                    [str(worker.binary), "--headless", "--path", str(guard_project), "--script", str(guard)],
                    env=worker.env,
                    timeout=30,
                )
                assert result.returncode == 0 and b"AUTOLOAD_GUARD_PASSED" in result.stdout, result.stdout
                assert b"tree-free MainLoop" in result.stdout
                report["checks"].append(
                    "native metadata preparation rejects SceneTree without replacing live singleton values"
                )
        finally:
            marker.unlink(missing_ok=True)
            autoload_marker.unlink(missing_ok=True)
    (ROOT / "artifacts/authoring-verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
