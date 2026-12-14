"""Real binary/imported dependencies, coherent resource sets, PCK reload and crash recovery."""

import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import resource_batch as batch
from engine_workspace import EngineWorkspace
from project_files import collect, digest
from runtime_projects import ARTIFACTS, ROOT
from verify_mcp import session, tool
from verify_resource_transaction import RESOURCE

EDITOR = ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe"
SCENE = """[gd_scene load_steps=3 format=3]
[ext_resource type="Texture2D" path="res://pixel.png" id="1"]
[ext_resource type="Gradient" path="res://gradient.res" id="2"]
[node name="World" type="Node2D"]
[node name="Sprite" type="Sprite2D" parent="."]
texture = ExtResource("1")
[node name="Metadata" type="Node" parent="."]
metadata/gradient = ExtResource("2")
"""


def engine(project, script):
    path = project / "verify.gd"
    path.write_text(script, encoding="utf-8")
    with EngineWorkspace(EDITOR) as worker:
        result = subprocess.run(
            [str(worker.binary), "--headless", "--path", str(project), "--script", str(path)],
            capture_output=True,
            timeout=60,
            env=worker.env,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert result.returncode == 0 and b"ERROR:" not in result.stdout + result.stderr, result.stdout + result.stderr
    path.unlink()


def rejected(project, action):
    before = collect(project)
    try:
        action()
    except (ValueError, RuntimeError, OSError):
        pass
    else:
        raise AssertionError("Invalid resource set accepted")
    assert collect(project) == before, "Rejected transaction changed its source"


async def mcp_check(project):
    async with session() as (client, _):
        result = await tool(
            client,
            "engine_resource_transaction",
            project_path=str(project),
            changes=[dict(resource="res://mcp.tres", content=RESOURCE)],
            package=True,
        )
        assert result["status"] == "committed" and Path(result["package"]["path"]).is_file()
        recovered = await tool(client, "engine_resource_recover", project_path=str(project))
        assert recovered["status"] == "committed"


def main():
    output = ARTIFACTS / "resource-batch-check"
    output.mkdir(exist_ok=True)
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=output) as directory:
        project = Path(directory)
        (project / "project.godot").write_text("config_version=5\n", encoding="utf-8")
        engine(
            project,
            """extends SceneTree
func _initialize():
	var resource = Gradient.new()
	resource.interpolation_mode = 1
	assert(ResourceSaver.save(resource, "res://seed.res") == OK)
	var image = Image.create(4, 4, false, Image.FORMAT_RGBA8)
	image.fill(Color.GREEN)
	assert(image.save_png("res://pixel.png") == OK)
	quit()
""",
        )
        binary = base64.b64encode((project / "seed.res").read_bytes()).decode()
        changes = [
            dict(resource="res://world.tscn", content=SCENE),
            dict(resource="res://gradient.res", content=binary, encoding="base64"),
        ]
        result = batch.transact(project, changes, EDITOR, True)
        assert result["status"] == "committed"
        assert "res://pixel.png.import" in result["package"]["files"]
        assert any(name.startswith("res://.godot/imported/") for name in result["package"]["files"])
        assert digest(Path(result["package"]["path"])) == result["package"]["sha256"]
        assert not (project / ".godot").exists(), "Candidate import modified source cache"
        assert (project / "gradient.res").read_bytes().startswith(b"RSRC")
        hashes = {row["resource"]: row["sha256"] for row in result["resources"]}
        uids = {row["resource"]: row["uid"] for row in result["validation"]["resources"]}
        updates = [dict(row, expected_sha256=hashes[row["resource"]]) for row in changes]
        updated = batch.transact(project, updates, EDITOR)
        assert {row["resource"]: row["uid"] for row in updated["validation"]["resources"]} == uids
        # Verify values/references from only the PCK in an otherwise empty project.
        isolated = project / "empty"
        isolated.mkdir()
        (isolated / "project.godot").write_text("config_version=5\n", encoding="utf-8")
        package_literal = json.dumps(result["package"]["path"].replace("\\", "/"))
        engine(
            isolated,
            f"""extends SceneTree
func _initialize():
	assert(ProjectSettings.load_resource_pack({package_literal}))
	var node = load("res://world.tscn").instantiate()
	assert(node.get_node("Sprite").texture.get_width() == 4)
	assert(node.get_node("Sprite").texture.get_image().get_pixel(0, 0) == Color.GREEN)
	assert(node.get_node("Metadata").get_meta("gradient").interpolation_mode == 1)
	node.free()
	quit()
""",
        )
        for invalid in [
            [],
            changes + [changes[0]],
            [dict(resource="res://bad.res", content="text")],
            [dict(resource="res://bad.res", content="@", encoding="base64")],
            [dict(resource="res://../bad.tres", content=RESOURCE)],
            [dict(resource="res://gradient.res", content=binary, encoding="base64")],
        ]:
            rejected(project, lambda: batch.transact(project, invalid, EDITOR))
        rejected(
            project,
            lambda: batch.transact(
                project, [dict(resource="res://broken.tscn", content=SCENE.replace("pixel.png", "missing.png"))], EDITOR
            ),
        )
        (project / "a.tres").write_text(RESOURCE, encoding="utf-8")
        original_a = (project / "a.tres").read_bytes()
        updates = [
            dict(
                resource="res://a.tres",
                content=RESOURCE.replace("= 1", "= 0"),
                expected_sha256=digest(project / "a.tres"),
            ),
            dict(resource="res://b.tres", content=RESOURCE),
        ]
        original_replace = os.replace
        injected = False

        def fail_second(source, target):
            nonlocal injected
            if Path(target) == project / "b.tres" and not injected:
                injected = True
                raise OSError("Injected second source publication failure")
            return original_replace(source, target)

        with patch("resource_batch.os.replace", fail_second):
            rejected(project, lambda: batch.transact(project, updates, EDITOR))
        assert injected and batch.recover(project)["status"] == "rolled_back"
        # A real process exit bypasses Python cleanup and leaves one new file plus a prepared journal.
        crash = """import os,sys,json
from pathlib import Path
import resource_batch as b
original=os.replace
def replace(source,target):
    if Path(target).name == "b.tres":
        os._exit(23)
    return original(source,target)
b.os.replace=replace
b.transact(Path(sys.argv[1]),json.loads(sys.argv[2]),Path(sys.argv[3]))
"""
        exited = subprocess.run(
            [
                sys.executable,
                "-c",
                crash,
                str(project),
                json.dumps(updates),
                str(EDITOR),
            ],
            env={**os.environ, "PYTHONPATH": str(ROOT / "tools")},
            capture_output=True,
            timeout=120,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert exited.returncode == 23, exited.stdout + exited.stderr
        with batch.project_lease(project) as (_, folder):
            journal = batch.read_journal(project, folder)
        owned_candidate = Path(journal["candidate_workspace"])
        owned_worker = Path(journal["engine_workspace"])
        assert owned_candidate.is_dir() and owned_worker.is_dir()
        assert (project / "a.tres").is_file() and not (project / "b.tres").exists()
        rejected(project, lambda: batch.transact(project, updates, EDITOR))
        # External edits must not be overwritten by recovery.
        before = (project / "a.tres").read_bytes()
        (project / "a.tres").write_text("external writer\n", encoding="utf-8")
        rejected(project, lambda: batch.recover(project))
        (project / "a.tres").write_bytes(before)
        invalid_owner = {**journal, "engine_owner": "0" * 32}
        batch.write_journal(folder, invalid_owner)
        try:
            batch.recover(project)
        except RuntimeError:
            assert owned_worker.exists()
            assert (project / "a.tres").read_bytes() == original_a
        else:
            raise AssertionError("Recovery deleted a worker with mismatched ownership")
        batch.write_journal(folder, journal)
        assert batch.recover(project)["status"] == "rolled_back"
        assert (project / "a.tres").read_bytes() == original_a and not (project / "b.tres").exists()
        assert not list(project.glob(".agent-resource-*"))
        assert not owned_candidate.exists() and not owned_worker.exists()
        with batch.project_lease(project):
            rejected(project, lambda: batch.transact(project, updates, EDITOR))
        asyncio.run(mcp_check(project))
    report = dict(
        status="passed",
        elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
        editor_sha256=digest(EDITOR),
        checks=[
            "binary .res round-trip and UID preservation",
            "same-batch scene/resource dependency",
            "isolated import and imported texture payload in PCK",
            "independent PCK properties/references reload",
            "invalid input, missing dependency, expected-hash and lease conflicts",
            "second publication failure rolls back",
            "actual process exit blocks writers until recovery",
            "recovery rejects external edits and cleans staged files",
            "MCP transaction/recovery",
        ],
    )
    (output / "verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
