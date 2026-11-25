"""Freshness, rollback injection, and MCP refresh using the independent preview fixture."""

import asyncio
import base64
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture_checks():
    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="freshness-fixture-") as folder:
        root = Path(folder)
        source = root / "source"
        stage = root / "published"
        (source / ".godot").mkdir(parents=True)
        (source / "project.godot").write_text("config_version=5\n")
        (source / "script.gd").write_text("extends Node\n")
        (source / ".godot/uid_cache.bin").write_bytes(b"original-cache")
        shutil.copytree(source, stage)
        manifest = dict(
            source=str(source),
            files_sha256=collect(source),
            runtime_files_sha256=collect(stage),
            content_sha256="fixture",
        )
        assert status(stage, manifest)["source_freshness"] == "fresh"
        (source / "script.gd").write_text("extends Control\n")
        changed = status(stage, manifest)
        assert changed["source_freshness"] == "stale" and changed["source_changes"][0]["path"] == "script.gd"
        assert changed["source_changes"][0]["expected_sha256"] != changed["source_changes"][0]["actual_sha256"]
        (source / "script.gd").write_text("extends Node\n")
        (source / ".godot/uid_cache.bin").write_bytes(b"editor-regenerated")
        assert status(stage, manifest)["source_freshness"] == "fresh", "Generated source cache is not a source edit"
        for name, category in [("script.gd", "source"), (".godot/uid_cache.bin", "runtime-cache")]:
            original = (stage / name).read_bytes()
            (stage / name).write_bytes(b"injected change")
            changes = status(stage, manifest)["snapshot_changes"]
            assert changes[0]["path"] == name and changes[0]["category"] == category
            try:
                validate(stage, manifest)
            except RuntimeError as error:
                assert name in str(error) and "sha256" in str(error)
            else:
                raise AssertionError("Tampered published content must fail closed")
            (stage / name).write_bytes(original)
        return dict(
            source_edit_detected=True,
            source_generated_cache_does_not_mark_stale=True,
            source_and_uid_corruption_diagnosed_with_hashes=True,
        )


def rollback_checks():
    old_manifest = (prep.STAGE.parent / "manifest.json").read_bytes()
    original = json.loads(old_manifest)
    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="refresh-source-fixture-") as folder:
        source = Path(folder)
        (source / "project.godot").write_text("config_version=5\n")
        (source / "fixture.txt").write_text("before")
        failures = []
        with patch.object(prep, "SOURCE", source):
            with prep.project_lease(source) as (_, lease_folder):
                try:
                    prep.prepare(False, verbose=False)
                except OSError:
                    pass
                else:
                    raise AssertionError("Refresh read during a resource transaction")
            journal_path = lease_folder / "journal.json"
            journal_path.write_text(json.dumps(dict(status="prepared")), encoding="utf-8")
            try:
                try:
                    prep.prepare(False, verbose=False)
                except RuntimeError as error:
                    assert "recover" in str(error)
                else:
                    raise AssertionError("Refresh read an unfinished resource set")
            finally:
                journal_path.unlink()
            assert (prep.STAGE.parent / "manifest.json").read_bytes() == old_manifest
            for phase in ["copy", "editor-import", "smoke", "publication", "source-race"]:

                def smoke(_):
                    if phase == "smoke":
                        raise RuntimeError("Injected scene failure")
                    if phase == "source-race":
                        (source / "fixture.txt").write_text("changed while preparing")

                with patch.object(prep, "_smoke", side_effect=smoke):
                    if phase == "copy":
                        with patch.object(prep.shutil, "copy2", side_effect=OSError("Injected copy failure")):
                            try:
                                prep.prepare(False, verbose=False)
                            except OSError:
                                pass
                            else:
                                raise AssertionError("Copy failure was ignored")
                    elif phase == "editor-import":
                        original_run = prep.run_owned

                        def fail_import(args, **kwargs):
                            if "--editor" in args:
                                return subprocess.CompletedProcess(args, 1, stdout=b"Injected import failure")
                            return original_run(args, **kwargs)

                        with patch.object(prep, "run_owned", side_effect=fail_import):
                            try:
                                prep.prepare(True, verbose=False)
                            except RuntimeError as error:
                                assert "import failed" in str(error)
                            else:
                                raise AssertionError("Import failure was ignored")
                    elif phase == "publication":
                        with patch.object(
                            Path, "replace", side_effect=PermissionError("Injected manifest replacement failure")
                        ):
                            try:
                                prep.prepare(False, verbose=False)
                            except PermissionError:
                                pass
                            else:
                                raise AssertionError("Publication failure was ignored")
                    else:
                        try:
                            prep.prepare(False, verbose=False)
                        except RuntimeError:
                            pass
                        else:
                            raise AssertionError("Candidate failure was ignored")
                assert (prep.STAGE.parent / "manifest.json").read_bytes() == old_manifest
                validate(prep.STAGE, original)
                assert not (prep.STAGE.parent / "previous/project").exists()
                failures.append(phase)
    return failures


async def integration():
    from paths import PREVIEW_SCENE
    from verify_visual import pixels

    images = {}
    async with session() as (client, initialized):
        listed = {t.name for t in (await client.list_tools()).tools}
        assert {"project_preview_status", "project_preview_refresh"} <= listed
        rejected = await client.call_tool("project_preview_refresh", dict(import_with_editor=False))
        assert rejected.isError
        old = await client.call_tool("project_preview", {"width": 320, "height": 180})
        assert not old.isError, old
        refresh = await tool(client, "project_preview_refresh", import_with_editor=True)
        assert refresh["refreshed"] and refresh["preview_status"]["source_freshness"] == "fresh"
        worker = None
        for repeat in range(2):
            for width, height in [(320, 180), (640, 360)]:
                response = await client.call_tool("project_preview", dict(width=width, height=height))
                assert not response.isError, response
                metadata = json.loads(response.content[0].text)
                assert metadata["scene"] == PREVIEW_SCENE and not metadata["preview_status"]["snapshot_changes"]
                worker = worker or metadata["worker_id"]
                assert metadata["worker_id"] == worker
                png = base64.b64decode(response.content[1].data, validate=True)
                assert hashlib.sha256(png).hexdigest() == metadata["png_sha256"]
                actual_width, actual_height, pixel = pixels(png)
                assert (actual_width, actual_height) == (width, height)
                assert pixel(1, 1) == (24, 34, 50) and pixel(20, 20) == (61, 214, 160)
                if repeat:
                    assert metadata["png_sha256"] == images[width]
                else:
                    images[width] = metadata["png_sha256"]
        assert images[320] != images[640]
        await tool(client, "project_preview_close")
        from preview_snapshot import RUNTIME

        (RUNTIME / ".godot/uid_cache.bin").write_bytes(b"injected disposable cache change")
        again = await client.call_tool("project_preview", {"width": 320, "height": 180})
        assert not again.isError, again
        relaunched = json.loads(again.content[0].text)
        assert relaunched["png_sha256"] == images[320], relaunched
        await tool(client, "project_preview_close")
        assert not (await tool(client, "project_preview_status"))["snapshot_changes"]
    return dict(
        protocol=initialized.protocolVersion,
        refresh=refresh,
        fixture_images=images,
        old_snapshot_rendered_after_failed_publication=True,
        discarded_runtime_cache_corruption=True,
    )


async def main():
    report = dict(
        status="passed",
        fixture=fixture_checks(),
        rollback_injected_phases=rollback_checks(),
        integration=await integration(),
    )
    report["scope"] = "Reliable full refresh on an independent fixture; not incremental import or crash-atomic recovery"
    report["inputs_sha256"] = {
        n: sha(ROOT / n)
        for n in [
            "tools/prepare_project_preview.py",
            "tools/preview_snapshot.py",
            "tools/project_files.py",
            "tools/project_visual_client.py",
            "tools/mcp_server.py",
            "tools/project_capabilities.py",
            "tools/verify_preview_workflow.py",
            "workers/scene_preview.gd",
            "workers/capabilities.gd",
            "api/project-requirements.json",
        ]
    }
    (ROOT / "artifacts/preview-workflow.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("Freshness, five rollback phases, MCP scene refresh, pixel checks and disposable cache relaunch passed")


if __name__ == "__main__":
    ROOT = Path(__file__).resolve().parents[1]
    from verification_project import prepare as prepare_fixture

    os.environ["GODOT_AGENT_CONFIG"] = str(prepare_fixture())
    import prepare_project_preview as prep
    from preview_snapshot import collect, status, validate
    from verify_mcp import session, tool

    if not (prep.STAGE.parent / "manifest.json").exists():
        prep.prepare(import_with_editor=True)
    asyncio.run(main())
