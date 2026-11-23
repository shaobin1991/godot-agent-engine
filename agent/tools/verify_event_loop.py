"""Compare the same native binary's event-driven and polling loop modes."""

import ctypes
import hashlib
import json
import platform
import statistics
import subprocess
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

from verify_native import DEFAULT_BINARY, ROOT, Connection, available_port, command


def cpu_seconds(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        values = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in values)):
            raise ctypes.WinError(ctypes.get_last_error())
        return sum((value.dwHighDateTime << 32) | value.dwLowDateTime for value in values[2:]) / 10_000_000
    finally:
        kernel.CloseHandle(handle)


def measure(polling):
    port = available_port()
    args = ["--port", str(port)] + (["--polling"] if polling else [])
    path = ROOT / ("artifacts/polling-loop.log" if polling else "artifacts/event-loop.log")
    with path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(command(DEFAULT_BINARY, *args), stdout=log, stderr=log)
        connection = None
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("Native process exited; see " + str(path))
                try:
                    connection = Connection(port)
                    break
                except OSError:
                    time.sleep(0.05)
            assert connection is not None, "Startup timed out"
            info = connection.call("engine.info")["result"]
            capabilities = connection.call("engine.capabilities")["result"]
            assert capabilities["event_driven"] == (not polling)
            before = connection.call("server.stats")["result"]
            cpu_before = cpu_seconds(info["process_id"])
            started = time.perf_counter()
            time.sleep(2)
            cpu_delta = cpu_seconds(info["process_id"]) - cpu_before
            wall = time.perf_counter() - started
            after = connection.call("server.stats")["result"]
            deltas = {key: after[key] - before[key] for key in before}
            if polling:
                assert deltas["engine_process_frames"] > 0
            else:
                assert deltas["engine_process_frames"] == 0 and deltas["engine_physics_frames"] == 0
                assert deltas["service_iterations"] < 10, deltas
            latencies = []
            for index in range(50):
                sample_start = time.perf_counter()
                connection.call("engine.info", index)
                latencies.append((time.perf_counter() - sample_start) * 1000)
            # A pre-existing idle socket must wake, not only a new accept event.
            connection.socket.sendall(b'{"jsonrpc":"2.0","id":99,"method":"engine.info"')
            time.sleep(0.1)
            connection.socket.sendall(b"}\n")
            assert connection.read()["id"] == 99
            # Exercise buffered work after EOF and beyond the per-turn line budget.
            half_closed = Connection(port)
            try:
                for request_id in range(40):
                    half_closed.send(dict(jsonrpc="2.0", id=request_id, method="engine.info"))
                half_closed.socket.shutdown(1)
                assert {half_closed.read()["id"] for _ in range(40)} == set(range(40))
                assert half_closed.reader.read(1) == b""
            finally:
                half_closed.close()
            # EOF with an incomplete line must also release the slot promptly.
            incomplete = Connection(port)
            try:
                incomplete.socket.sendall(b'{"jsonrpc":')
                incomplete.socket.shutdown(1)
                assert incomplete.reader.read(1) == b""
            finally:
                incomplete.close()
            # An idle RPC shutdown must wake the waiter and flush its acknowledgment.
            time.sleep(0.1)
            assert connection.call("server.shutdown")["result"]["stopping"]
            assert process.wait(timeout=5) == 0
            return dict(
                mode="polling" if polling else "events",
                wall_seconds=round(wall, 3),
                cpu_seconds=round(cpu_delta, 6),
                one_core_percent=round(cpu_delta / wall * 100, 3),
                counters_delta=deltas,
                query_latency_ms=dict(
                    samples=50, p50=round(statistics.median(latencies), 3), p95=round(sorted(latencies)[47], 3)
                ),
            )
        finally:
            if connection:
                connection.close()
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


if __name__ == "__main__":
    (ROOT / "artifacts").mkdir(exist_ok=True)
    measurements = [measure(False), measure(True)]
    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="ordinary-scene-") as folder:
        project = Path(folder)
        (project / ".godot").mkdir()
        (project / ".godot/global_script_class_cache.cfg").write_text("list=[]\n", encoding="utf-8")
        (project / "project.godot").write_text(
            'config_version=5\n[application]\nrun/main_scene="res://main.tscn"\n[physics]\n2d/physics_engine="Dummy"\n',
            encoding="utf-8",
        )
        (project / "main.tscn").write_text(
            '[gd_scene format=3]\n[node name="Ordinary" type="Node"]\n', encoding="utf-8"
        )
        ordinary = subprocess.run(
            [
                str(DEFAULT_BINARY),
                "--headless",
                "--path",
                str(project),
                "--main-loop",
                "SceneTree",
                "--quit-after",
                "2",
            ],
            capture_output=True,
            timeout=10,
        )
    assert ordinary.returncode == 0 and b"AgentMainLoop listening" not in ordinary.stdout
    assert b"ERROR:" not in ordinary.stderr and b"ERROR:" not in ordinary.stdout, ordinary.stderr
    actual = DEFAULT_BINARY.with_name(DEFAULT_BINARY.name.replace(".console.exe", ".exe"))
    report = dict(
        status="passed",
        platform=platform.platform(),
        processor=platform.processor(),
        executable_sha256=hashlib.sha256(actual.read_bytes()).hexdigest(),
        measurements=measurements,
        checks=[
            "idle network wait",
            "existing connection wakes on data",
            "partial line waits for remaining bytes",
            "buffered requests drain after half-close",
            "incomplete line closes at EOF",
            "idle shutdown wakes and flushes",
            "event mode bypasses automatic render/physics frame iteration",
            "same binary polling control exercises normal engine frames",
            "ordinary SceneTree still exits through normal --quit-after frame path",
        ],
        note="Two-second idle windows; CPU timer resolution may round small values to zero. "
        "Single machine smoke evidence, not a load or long-task benchmark.",
    )
    (ROOT / "artifacts/event-loop-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
