"""Real import/render/publication jobs, process cleanup, scheduling bounds and measured feedback."""

import asyncio
import base64
import ctypes
import json
import math
import shutil
import statistics
import struct
import subprocess
import tempfile
import threading
import time
import uuid
import zlib
from ctypes import wintypes
from pathlib import Path
from unittest.mock import patch

from engine_jobs import prepare_preview
from engine_workspace import EngineWorkspace
from job_scheduler import TERMINAL, JobScheduler
from owned_process import run
from project_files import collect
from runtime_projects import ROOT
from verification_project import PROJECT, SCENE
from verify_import import chunk
from verify_mcp import session, tool
from verify_offscreen import WindowObserver
from verify_visual import pixels
from worker_control import checkpoint, commit_fence

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel.OpenProcess.restype = wintypes.HANDLE
kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel.CloseHandle.argtypes = [wintypes.HANDLE]


def wait_job(pool, identifier):
    deadline = time.monotonic() + 20
    while (status := pool.status(identifier))["state"] not in TERMINAL:
        assert time.monotonic() < deadline, status
        time.sleep(0.01)
    return status


def rejected(action):
    try:
        action()
    except (ValueError, RuntimeError):
        return
    raise AssertionError("Invalid scheduler operation accepted")


def bounds():
    pool = JobScheduler(workers=1, queue_limit=1, record_limit=2)
    entered, gate = threading.Event(), threading.Event()

    def held():
        entered.set()
        while not gate.wait(0.01):
            checkpoint()

    try:
        first = pool.submit("held", "same", held)["job_id"]
        assert entered.wait(5)
        second = pool.submit("pending", "same", lambda: None)["job_id"]
        rejected(lambda: pool.submit("overflow", "other", lambda: None))
        rejected(lambda: pool.release(first))
        pool.cancel(second)
        assert wait_job(pool, second)["state"] == "canceled"
        pool.release(second)
        rejected(lambda: pool.status(second))
        pool.cancel(first)
        assert wait_job(pool, first)["state"] == "canceled"
        pool.release(first)
        rejected(lambda: pool.submit("bad", "other", lambda: None, dependencies=[first]))
        rejected(lambda: pool.submit("bad", "other", lambda: None, timeout=True))
    finally:
        gate.set()
        pool.close()
    rejected(lambda: pool.submit("closed", "other", lambda: None))
    # Cancellation inside publication cannot turn a completed write into a canceled result.
    pool = JobScheduler(workers=1)
    entered, gate = threading.Event(), threading.Event()

    def committing():
        with commit_fence():
            entered.set()
            assert gate.wait(5)
            checkpoint()
        return {"published": True}

    try:
        identifier = pool.submit("commit", "same", committing)["job_id"]
        assert entered.wait(5)
        assert pool.cancel(identifier)["late_cancel"]
        gate.set()
        final = wait_job(pool, identifier)
        assert final["state"] == "completed" and final["late_cancel"] and final["result"]["published"]
    finally:
        gate.set()
        pool.close()


def owned_descendants(project):
    editor = ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe"
    child = project / "child.gd"
    child.write_text("extends SceneTree\nfunc _process(_dt):\n\treturn false\n", encoding="utf-8")
    parent = project / "parent.gd"
    parent.write_text(
        """extends SceneTree
func _initialize():
	var pid = OS.create_process(OS.get_executable_path(), ["--headless", "--path", ProjectSettings.globalize_path("res://"), "--script", ProjectSettings.globalize_path("res://child.gd")])
	FileAccess.open("res://child.pid", FileAccess.WRITE).store_string(str(pid))
func _process(_dt):
	return false
""",
        encoding="utf-8",
    )
    pool = JobScheduler(workers=1)
    handles = []
    with EngineWorkspace(editor) as workspace:

        def execute():
            return run(
                [str(workspace.binary), "--headless", "--path", str(project), "--script", str(parent)],
                env=workspace.env,
                timeout=60,
            )

        try:
            identifier = pool.submit("engine-descendants", "owned", execute)["job_id"]
            deadline = time.monotonic() + 15
            while not (project / "child.pid").is_file() or not (project / "child.pid").read_text():
                assert time.monotonic() < deadline and pool.status(identifier)["state"] in {"queued", "running"}
                time.sleep(0.02)
            status = pool.status(identifier)
            pids = status["active_pids"] + [int((project / "child.pid").read_text())]
            assert len(pids) == 2
            for pid in pids:
                handle = kernel.OpenProcess(0x100000, False, pid)
                assert handle and kernel.WaitForSingleObject(handle, 0) == 258
                handles.append(handle)
            pool.close()
            assert pool.status(identifier)["state"] == "canceled"
            assert not pool.status(identifier)["active_pids"]
            assert all(kernel.WaitForSingleObject(handle, 5000) == 0 for handle in handles)
        finally:
            pool.close()
            for handle in handles:
                kernel.CloseHandle(handle)
    for name in ["child.gd", "parent.gd", "child.pid"]:
        (project / name).unlink(missing_ok=True)


def percentile(values, percent):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * percent) - 1))]


def job_visibility(project):
    original = subprocess.Popen
    observers = []

    def observed(*args, **kwargs):
        process = original(*args, **kwargs)
        assert kwargs.get("creationflags", 0) & 4, "Engine worker must be suspended before observation"
        observer = WindowObserver(process.pid)
        observers.append(observer)
        return process

    try:
        with patch("owned_process.subprocess.Popen", observed):
            result = prepare_preview(project, "res://preview.tscn", 320, 180, True)
    finally:
        for observer in observers:
            observer.close()
    assert len(observers) == 3
    assert any(event["event"] == 0x8000 for observer in observers for event in observer.events)
    assert all(
        not observer.visible and not any(event["event"] in {3, 0x8002, 0x8005} for event in observer.events)
        for observer in observers
    ), "Job import/probe/render showed or focused an owned window"
    assert pixels(Path(result["image_path"]).read_bytes())[2](20, 20) == (61, 214, 160)
    return dict(processes=len(observers), native_create_observed=True, show_focus_visible_events=0)


async def actual(projects, config):
    samples, query_ms, overlaps = [], [], []
    async with session(config) as (client, _):
        overview = await tool(client, "engine_job_control", operation="list")
        assert overview["workers"] == 2 and overview["jobs"] == []

        async def submit(kind="project_import", project=projects[0], **arguments):
            return (await tool(client, "engine_job_submit", kind=kind, project_path=str(project), **arguments))[
                "job_id"
            ]

        async def status(identifier):
            return await tool(client, "engine_job_control", operation="status", job_id=identifier)

        async def wait(identifier):
            deadline = time.monotonic() + 120
            while (row := await status(identifier))["state"] not in TERMINAL:
                assert time.monotonic() < deadline, row
                await asyncio.sleep(0.05)
            return row

        serial_start = time.perf_counter()
        for _ in range(3):
            identifier = await submit()
            row = await wait(identifier)
            assert row["state"] == "completed" and row["result"]["imported_files"]["count"] > 0, row
            samples.append(row)
            await tool(client, "engine_job_control", operation="release", job_id=identifier)
        serial_ms = (time.perf_counter() - serial_start) * 1000
        parallel_start = time.perf_counter()
        for _ in range(3):
            pair = [await submit(project=project) for project in projects]
            overlap = None
            while True:
                rows = await asyncio.gather(*(status(identifier) for identifier in pair))
                if all(row["active_pids"] for row in rows):
                    overlap = [row["active_pids"][0] for row in rows]
                    started = time.perf_counter()
                    assert (await tool(client, "engine_version"))["major"] == 4
                    query_ms.append((time.perf_counter() - started) * 1000)
                if all(row["state"] in TERMINAL for row in rows):
                    break
                await asyncio.sleep(0.05)
            assert overlap is not None and len(set(overlap)) == 2, "No simultaneous real engine processes observed"
            assert all(row["state"] == "completed" and row["result"]["imported_files"]["count"] > 0 for row in rows), (
                rows
            )
            overlaps.append(overlap)
            samples.extend(rows)
            for identifier in pair:
                await tool(client, "engine_job_control", operation="release", job_id=identifier)
        parallel_ms = (time.perf_counter() - parallel_start) * 1000
        # Explicit dependency: the rendered scene does not exist until the resource job commits.
        created = await submit(
            "resource_transaction",
            changes=[dict(resource="res://late.tscn", content=SCENE)],
            trace_id="scheduled-resource-flow",
        )
        rendered = await submit("scene_preview", after=[created], scene="res://late.tscn")
        result = await wait(rendered)
        assert result["state"] == "completed" and (await status(created))["state"] == "completed", result
        response = await client.call_tool("engine_job_result", dict(job_id=rendered))
        assert not response.isError and response.content[1].type == "image", response
        width, height, pixel = pixels(base64.b64decode(response.content[1].data, validate=True))
        assert (width, height) == (320, 180) and pixel(20, 20) == (61, 214, 160)
        traces, cursor = [], None
        while True:
            page = await tool(client, "engine_trace_events", cursor=cursor, limit=200)
            traces.extend(page["events"])
            cursor = page["next_cursor"]
            if len(page["events"]) < 200:
                break
        assert any(
            row["phase"] == "job_completed"
            and row.get("job_id") == created
            and row["trace_id"] == "scheduled-resource-flow"
            for row in traces
        )
        for identifier in [rendered, created]:
            await tool(client, "engine_job_control", operation="release", job_id=identifier)
        # Failed dependencies never run their engine workload.
        invalid = await submit("resource_transaction", changes=[dict(resource="res://invalid.tres", content="invalid")])
        dependent = await submit(after=[invalid])
        assert (await wait(invalid))["state"] == "failed"
        assert (await wait(dependent))["state"] == "dependency_failed"
        assert not (await status(dependent))["processes"]
        for identifier in [dependent, invalid]:
            await tool(client, "engine_job_control", operation="release", job_id=identifier)
        # Cancel actual import work and exercise a deadline; no publication or source cache writes.
        unchanged = collect(projects[0])
        identifier = await submit()
        deadline = time.monotonic() + 15
        while not (row := await status(identifier))["active_pids"]:
            assert time.monotonic() < deadline and row["state"] not in TERMINAL, row
            await asyncio.sleep(0.01)
        handle = kernel.OpenProcess(0x100000, False, row["active_pids"][0])
        assert handle
        try:
            await tool(client, "engine_job_control", operation="cancel", job_id=identifier)
            canceled = await wait(identifier)
            assert canceled["state"] == "canceled" and not canceled["active_pids"], canceled
            assert kernel.WaitForSingleObject(handle, 5000) == 0
        finally:
            kernel.CloseHandle(handle)
        expired = await submit(timeout_seconds=1)
        timed = await wait(expired)
        assert timed["state"] == "timed_out" and not timed["active_pids"], timed
        assert collect(projects[0]) == unchanged
        for identifier in [identifier, expired]:
            await tool(client, "engine_job_control", operation="release", job_id=identifier)
        # A resource constructor doing real work is stopped inside its private engine process.
        heavy = projects[0] / "heavy.gd"
        heavy.write_text(
            """extends Resource
var value: int = 0
func _init():
	FileAccess.open("user://heavy-started.flag", FileAccess.WRITE).store_string("started")
	for index in range(1000000000):
		value = (value + index) % 100003
""",
            encoding="utf-8",
        )
        before = collect(projects[0])
        identifier = await submit(
            "resource_transaction",
            changes=[
                dict(
                    resource="res://heavy.tres",
                    content="""[gd_resource type="Resource" load_steps=2 format=3]
[ext_resource type="Script" path="res://heavy.gd" id="1"]
[resource]
script = ExtResource("1")
""",
                )
            ],
        )
        deadline = time.monotonic() + 25
        while not list((ROOT / "artifacts/engine-workers").glob("worker-*/user-data/**/heavy-started.flag")):
            row = await status(identifier)
            assert time.monotonic() < deadline and row["state"] not in TERMINAL, row
            await asyncio.sleep(0.02)
        await tool(client, "engine_job_control", operation="cancel", job_id=identifier)
        assert (await wait(identifier))["state"] == "canceled"
        assert collect(projects[0]) == before and not (projects[0] / "heavy.tres").exists()
        assert not list((ROOT / "artifacts/engine-workers").glob("worker-*/user-data/**/heavy-started.flag"))
        await tool(client, "engine_job_control", operation="release", job_id=identifier)
        heavy.unlink()
        started = time.perf_counter()
        await tool(client, "project_preview_refresh")
        refresh_ms = (time.perf_counter() - started) * 1000
        render_ms, worker_ids = [], set()
        for _ in range(9):
            started = time.perf_counter()
            response = await client.call_tool("project_preview", dict(width=320, height=180))
            render_ms.append((time.perf_counter() - started) * 1000)
            assert not response.isError
            worker_ids.add(json.loads(response.content[0].text)["worker_id"])
            assert pixels(base64.b64decode(response.content[1].data, validate=True))[2](20, 20) == (61, 214, 160)
        assert len(worker_ids) == 1
        await tool(client, "project_preview_close")
    return dict(
        import_samples=samples,
        observed_parallel_pids=overlaps,
        import_latency_ms=dict(
            samples=len(samples),
            p50=statistics.median(row["elapsed_ms"] for row in samples),
            p95=percentile([row["elapsed_ms"] for row in samples], 0.95),
        ),
        throughput=dict(serial_jobs_per_second=3000 / serial_ms, parallel_jobs_per_second=6000 / parallel_ms),
        query_ms=dict(samples=len(query_ms), p50=statistics.median(query_ms), p95=percentile(query_ms, 0.95)),
        preview=dict(
            fresh_import_ms=refresh_ms,
            first_worker_render_ms=render_ms[0],
            warm_samples=8,
            warm_p50_ms=statistics.median(render_ms[1:]),
            warm_p95_ms=percentile(render_ms[1:], 0.95),
        ),
        benchmark_errors=0,
        benchmark_jobs=len(samples),
        scope="Tiny independent texture-import fixtures, fresh private editor caches per import; warm capture reuses one renderer. Local samples, not a project-wide SLA.",
    )


def main():
    bounds()
    output = ROOT / "artifacts"
    workspace = "job-check-" + uuid.uuid4().hex[:12]
    before_workers = set((output / "engine-workers").glob("worker-*"))
    try:
        with tempfile.TemporaryDirectory(prefix="engine-jobs-check-", dir=output) as directory:
            root = Path(directory)
            projects = [root / "first", root / "second"]
            png = (
                b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff"))
                + chunk(b"IEND", b"")
            )
            for project in projects:
                project.mkdir()
                (project / "project.godot").write_text(PROJECT, encoding="utf-8")
                (project / "preview.tscn").write_text(SCENE, encoding="utf-8")
                (project / "probe.png").write_bytes(png)
            owned_descendants(projects[0])
            visibility = job_visibility(projects[0])
            configuration = root / "configuration.json"
            configuration.write_text(
                json.dumps(
                    dict(
                        preview_project=str(projects[0]),
                        preview_scene="res://preview.tscn",
                        preview_workspace=workspace,
                    )
                ),
                encoding="utf-8",
            )
            measurements = asyncio.run(actual(projects, configuration))
    finally:
        target = output / workspace
        if target.exists():
            assert target.resolve().parent == output.resolve() and target.name == workspace
            shutil.rmtree(target)
    assert set((output / "engine-workers").glob("worker-*")) == before_workers
    report = dict(
        status="passed",
        checks=[
            "bounded queue/records and stale dependencies",
            "late commit cancellation semantics",
            "actual engine parent and child terminated on shutdown",
            "independent actual imports overlap",
            "queries respond during engine work",
            "dependent rendering observes resource publication",
            "MCP result pixels",
            "failed dependency does not execute",
            "cancel/timeout preserve source and clean owned workers",
            "job import/probe/render remain hidden from startup through shutdown",
        ],
        visibility=visibility,
        measurements=measurements,
    )
    (output / "engine-jobs-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
