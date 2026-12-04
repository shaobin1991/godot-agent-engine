"""Check shared saved-scene reads and reject importer/loader changes to source inputs."""

import asyncio
import json
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import engine_jobs
from project_files import collect
from runtime_projects import ROOT
from verification_workers import isolated_workers
from verify_mcp import session, tool

SCENE = '[gd_scene format=3]\n[node name="Root" type="Control"]\noffset_left = 12.0\n[node name="\u8282\u70b9" type="Control" parent="."]\n'


def invalid_selections(nonfinite=True):
    for target in [
        None,
        {},
        {"path": 3},
        {"path": "../"},
        {"path": "/Root"},
        {"path": "A//B"},
        {"path": "A/./B"},
        {"path": "A\\B"},
        {"path": "A:B"},
        {"path": "x" * 257},
        {"path": ".", "unknown": True},
        {"path": ".", "properties": "name"},
        {"path": ".", "properties": ["name"] * 2},
        {"path": ".", "properties": [[]]},
        {"path": ".", "properties": ["x" * 257]},
        {"path": ".", "properties": [str(i) for i in range(17)]},
    ]:
        yield dict(targets=[target])
    yield dict(targets=[dict(path=".")] * 2)
    for key in ["ancestors", "children"]:
        for value in [True, None, "1", -1, 1.5, 9] + ([float("nan"), float("inf")] if nonfinite else []):
            yield dict(targets=[dict(path=".")], **{key: value})


def preflight(project):
    with patch.object(engine_jobs, "EngineWorkspace", side_effect=AssertionError("Invalid query prepared a worker")):
        for selection in invalid_selections():
            for options in [
                selection,
                dict(
                    scenes=[
                        dict(scene="res://first.tscn", targets=[dict(path=".")]),
                        dict(scene="res://second.tscn", **selection),
                    ]
                ),
            ]:
                try:
                    engine_jobs.prepare_preview(project, "res://first.tscn", 320, 180, context=options)
                except ValueError:
                    pass
                else:
                    raise AssertionError("Invalid source context accepted: " + repr(options))
    for properties in [None, [], ["name"], ["\u540d\u79f0" * 128]]:
        engine_jobs.context_queries(
            "res://first.tscn",
            dict(targets=[dict(path="\u8282\u70b9", properties=properties)], ancestors=4.0, children=8.0),
        )


def fidelity(project):
    before = collect(project, False)
    original = engine_jobs.run_engine
    for phase in ["import", "inspect"]:
        ran_inspection = []

        def altered(*args, **kwargs):
            result = original(*args, **kwargs)
            importing = len(args) > 5 and args[5] is True
            if not importing:
                ran_inspection.append(True)
            if importing == (phase == "import"):
                target = args[1] / "first.tscn"
                target.write_text(target.read_text(encoding="utf-8").replace("12.0", "99.0"), encoding="utf-8")
            return result

        with patch.object(engine_jobs, "run_engine", altered):
            try:
                engine_jobs.prepare_preview(
                    project,
                    "res://first.tscn",
                    320,
                    180,
                    context={"targets": [{"path": ".", "properties": ["offset_left"]}]},
                )
            except RuntimeError as error:
                assert "Saved source input changed" in str(error), error
            else:
                raise AssertionError("Modified candidate was presented as saved source")
        assert bool(ran_inspection) == (phase == "inspect")
        assert collect(project, False) == before


async def verify(project):
    before = collect(project, False)
    selections = [
        dict(scene="res://first.tscn", targets=[dict(path=".", properties=["offset_left"])], ancestors=0),
        dict(
            scene="res://second.tscn",
            targets=[dict(path=".", properties=["offset_left"]), dict(path="\u8282\u70b9", properties=None)],
            ancestors=4.0,
            children=8.0,
        ),
    ]
    async with session(forbid_native=True) as (client, _):
        assert len((await client.list_tools()).tools) == 15

        async def query(context, scene="res://first.tscn"):
            started = await tool(
                client,
                "engine_job_submit",
                kind="saved_scene_context",
                project_path=str(project),
                scene=scene,
                context=context,
            )
            identity = started["job_id"]
            try:
                deadline = time.monotonic() + 180
                while True:
                    row = await tool(client, "engine_job_control", operation="status", job_id=identity)
                    if row["state"] in ["completed", "failed", "canceled", "timed_out"]:
                        return row
                    assert time.monotonic() < deadline, row
                    await asyncio.sleep(0.1)
            finally:
                await tool(client, "engine_job_control", operation="release", job_id=identity)

        singles = []
        for selection in selections:
            row = await query({k: v for k, v in selection.items() if k != "scene"}, selection["scene"])
            assert row["state"] == "completed", row
            singles.append(row["result"]["context"])
        version = singles[0]["source_content_sha256"]
        combined = await query(dict(scenes=selections, expected_source_sha256=version))
        assert combined["state"] == "completed", combined
        result = combined["result"]["context"]
        assert result["scenes"] == singles
        assert result["source_content_sha256"] == version and result["scope"] == "saved_source"
        assert len(combined["processes"]) == 2
        assert result["scenes"][0]["scene_sha256"] != result["scenes"][1]["scene_sha256"]
        assert result["scenes"][0]["targets"][0]["properties"]["offset_left"]["value"] == 12
        assert result["scenes"][1]["targets"][0]["properties"]["offset_left"]["value"] == 24
        for options in [
            dict(scenes=[]),
            dict(scenes=selections * 5),
            dict(scenes=selections, targets=[]),
            dict(scenes=[selections[0], selections[0]]),
            dict(scenes=[dict(scene="res://../first.tscn", targets=[dict(path=".")])]),
            dict(scenes=[dict(scene="res://first.tscn", targets=[dict(path=".")] * 8), selections[1]]),
            dict(scenes=[dict(scene="res://missing.tscn", targets=[dict(path=".")])]),
            dict(scenes=selections, expected_source_sha256="0" * 64),
            *invalid_selections(nonfinite=False),
            dict(scenes=[selections[0], dict(scene="res://second.tscn", targets=[dict(path="../")])]),
        ]:
            failed = await query(options)
            assert failed["state"] == "failed" and not failed["processes"] and failed["result"] is None, failed
        failed = await query(
            dict(scenes=[selections[0], dict(scene="res://second.tscn", targets=[dict(path="Missing")])])
        )
        assert failed["state"] == "failed" and failed["result"] is None
        huge = await query(
            dict(
                scenes=[
                    dict(scene=f"res://large{i}.tscn", targets=[dict(path=".", properties=["text"])]) for i in range(5)
                ]
            )
        )
        assert huge["state"] == "failed" and huge["result"] is None and "40000" in huge["error"], huge
    assert collect(project, False) == before and not (project / ".godot").exists()
    return dict(
        status="passed",
        checks=[
            "batch and single saved values, provenance and source hashes match",
            "one shared import/read, source isolation and no partial results",
            "aggregate target/reply budgets, scene/path/source version rejection",
            "importer and inspection-side candidate rewrites reject saved-source results",
            "invalid single/batch structures reject before worker creation; content checks remain native",
        ],
    )


def main():
    with isolated_workers(), tempfile.TemporaryDirectory(prefix="saved-batch-check-", dir=ROOT / "artifacts") as folder:
        project = Path(folder)
        (project / "project.godot").write_text("config_version=5\n")
        (project / "first.tscn").write_text(SCENE, encoding="utf-8")
        (project / "second.tscn").write_text(SCENE.replace("12.0", "24.0"), encoding="utf-8")
        preflight(project)
        for index in range(5):
            (project / f"large{index}.tscn").write_text(
                '[gd_scene format=3]\n[node name="Long" type="Label"]\ntext = "' + "a" * 8192 + '"\n'
            )
        fidelity(project)
        report = asyncio.run(verify(project))
    (ROOT / "artifacts/saved-context-batch-verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
