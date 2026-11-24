"""Exercise real engine resource round-trips, conflicts and publication failures."""

import argparse
import asyncio
import hashlib
import json
import msvcrt
import os
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

import resource_transaction as transaction
from project_files import collect, digest
from runtime_projects import ROOT

SCENE = '[gd_scene format=3 uid="uid://b12345678abc"]\n\n[node name="World" type="Node2D"]\nrotation = 0.25\n'
RESOURCE = '[gd_resource type="Gradient" format=3]\n\n[resource]\ninterpolation_mode = 1\n'


def verify(editor):
    artifacts = ROOT / "artifacts/resource-transaction-check"
    artifacts.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=artifacts) as directory:
        project = Path(directory).resolve()
        (project / "project.godot").write_text(
            'config_version=5\n[application]\nconfig/name="Resource check"\n', encoding="utf-8"
        )
        cache = project / ".godot/global_script_class_cache.cfg"
        cache.parent.mkdir()
        cache.write_text("list=[]\n", encoding="utf-8")

        def publish(path="res://world.tscn", content=SCENE, expected=None):
            return transaction.publish(project, path, content, expected, editor)

        def rejected(action, exceptions=(ValueError, RuntimeError, OSError, subprocess.TimeoutExpired)):
            before = collect(project)
            try:
                action()
            except exceptions:
                pass
            else:
                raise AssertionError("Invalid transaction was accepted")
            assert collect(project) == before, "Rejected transaction changed project files"
            assert not list(project.glob(".agent-resource-*"))

        created = publish()
        assert created["validation"]["class"] == "PackedScene"
        assert Path(created["validation"]["user_data_dir"]).is_relative_to(ROOT / "artifacts/resource-transactions")
        assert digest(project / "world.tscn") == created["sha256"]
        updated = publish(
            content=SCENE.replace("0.25", "0.5").replace(' uid="uid://b12345678abc"', ""), expected=created["sha256"]
        )
        assert updated["sha256"] != created["sha256"]
        assert updated["validation"]["uid"] == created["validation"]["uid"]
        assert created["validation"]["uid"] in (project / "world.tscn").read_text(encoding="utf-8")
        resource = publish("res://colors.tres", RESOURCE)
        assert resource["validation"]["class"] == "Gradient"
        assert resource["validation"]["uid"] != created["validation"]["uid"]
        dependency = '[gd_scene load_steps=2 format=3]\n[ext_resource type="PackedScene" path="res://world.tscn" id="1"]\n[node name="Instance" instance=ExtResource("1")]\n'
        dependent = publish("res://child.tscn", dependency)
        assert "res://world.tscn" in dependent["validation"]["dependencies"]
        for path in [
            "res://../escape.tscn",
            "res://.git/test.tscn",
            "res://bad:stream.tscn",
            "res://missing/test.tscn",
            "res://NUL.tscn",
        ]:
            rejected(lambda: publish(path))
        rejected(lambda: publish(expected=created["sha256"]))
        rejected(lambda: publish(expected=None))
        rejected(lambda: publish("res://invalid.tscn", "broken scene"))
        missing = '[gd_scene load_steps=2 format=3]\n[ext_resource type="Texture2D" path="res://missing.png" id="1"]\n[node name="Sprite" type="Sprite2D"]\ntexture = ExtResource("1")\n'
        rejected(lambda: publish("res://dependency.tscn", missing))
        rejected(lambda: publish("res://too_large.tscn", "x" * (transaction.MAX_BYTES + 1)))
        key = hashlib.sha256(os.path.normcase(str(project / "world.tscn")).encode()).hexdigest()
        lease_path = ROOT / "artifacts/resource-transactions/locks" / (key + ".lock")
        with lease_path.open("r+b") as lease:
            msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
            rejected(lambda: publish(expected=updated["sha256"]))
        with patch("resource_transaction.os.replace", side_effect=OSError("injected publication failure")):
            rejected(lambda: publish(content=SCENE, expected=updated["sha256"]))
        with patch("resource_transaction.subprocess.run", side_effect=subprocess.TimeoutExpired("validator", 60)):
            rejected(lambda: publish(content=SCENE, expected=updated["sha256"]))
        original_run = subprocess.run

        def edit_during_validation(*args, **kwargs):
            result = original_run(*args, **kwargs)
            (project / "world.tscn").write_text(SCENE.replace("0.25", "0.75"), encoding="utf-8")
            return result

        with patch("resource_transaction.subprocess.run", edit_during_validation):
            try:
                publish(content=SCENE, expected=updated["sha256"])
            except RuntimeError:
                pass
            else:
                raise AssertionError("Concurrent source edit was overwritten")
        assert "0.75" in (project / "world.tscn").read_text(encoding="utf-8")
        script = project / "reload.gd"
        script.write_text(
            'extends SceneTree\nfunc _initialize():\n\tvar node = load("res://world.tscn").instantiate()\n\tassert(is_equal_approx(node.rotation, 0.75))\n\tassert(load("res://colors.tres").interpolation_mode == 1)\n\tnode.free()\n\tprint("RESOURCE_RELOAD_OK")\n\tquit()\n',
            encoding="utf-8",
        )
        checked = original_run(
            [str(editor), "--headless", "--path", str(project), "--script", str(script)],
            capture_output=True,
            timeout=30,
        )
        assert (
            checked.returncode == 0 and b"RESOURCE_RELOAD_OK" in checked.stdout and b"ERROR:" not in checked.stderr
        ), checked.stderr
        asyncio.run(verify_mcp(project))
    report = dict(
        status="passed",
        checks=[
            "scene/resource create and engine save/reload",
            "existing dependencies",
            "UID preservation and new-file uniqueness",
            "isolated user data",
            "expected-hash replacement",
            "invalid paths and missing dependencies",
            "lock conflicts and concurrent source edits",
            "publication failure preserves source",
            "validation timeout preserves source",
            "MCP create and existing-file rejection",
        ],
        editor_sha256=digest(editor),
        mcp_editor_sha256=digest(ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe"),
    )
    (artifacts / "verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


async def verify_mcp(project):
    from verify_mcp import session

    async with session() as (client, _):
        assert "engine_publish_resource" in {tool.name for tool in (await client.list_tools()).tools}
        arguments = dict(project_path=str(project), resource="res://mcp.tscn", content=SCENE)
        result = await client.call_tool("engine_publish_resource", arguments)
        assert not result.isError, result
        assert (project / "mcp.tscn").is_file()
        before = digest(project / "mcp.tscn")
        rejected = await client.call_tool("engine_publish_resource", arguments)
        assert rejected.isError and digest(project / "mcp.tscn") == before


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--editor", type=Path, required=True)
    verify(parser.parse_args().editor.resolve())
