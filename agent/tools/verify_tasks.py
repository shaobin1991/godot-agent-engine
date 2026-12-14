"""Exercise bounded background jobs against the actual native process."""

import hashlib
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from runtime_projects import ARTIFACTS
from verify_native import DEFAULT_BINARY, ROOT, Connection, daemon


def result(connection, method, **params):
    response = connection.call(method, params=params)
    assert "result" in response, response
    return response["result"]


def submit(connection, duration):
    return result(connection, "tasks.submit", operation="diagnostics.delay", duration_ms=duration)["task_id"]


def wait_state(connection, task_id, states, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = result(connection, "tasks.get", task_id=task_id)["state"]
        if state in states:
            return state
        time.sleep(0.01)
    raise AssertionError(("Task did not reach expected state", task_id, state, states))


def release(connection, task_id):
    assert result(connection, "tasks.release", task_id=task_id)["released"]


if __name__ == "__main__":
    (ARTIFACTS).mkdir(exist_ok=True)
    checks = []
    with daemon(DEFAULT_BINARY) as (process, connection, port):
        info = result(connection, "engine.info")
        assert info["implementation"] == "native-agent-runtime"
        for params in [
            dict(operation="missing", duration_ms=1),
            dict(operation="diagnostics.delay", duration_ms=True),
            dict(operation="diagnostics.delay", duration_ms=0.5),
            dict(operation="diagnostics.delay", duration_ms=30001),
            dict(operation="diagnostics.delay", duration_ms=1, extra=1),
        ]:
            assert connection.call("tasks.submit", params=params)["error"]["code"] == -32602
        assert connection.call("tasks.get", params={"task_id": 3})["error"]["code"] == -32602
        assert connection.call("tasks.get", params={"task_id": "missing"})["error"]["code"] == -32012
        checks.append("strict operation, argument, ID and duration validation")

        task = submit(connection, 600)
        wait_state(connection, task, {"running"})
        before = result(connection, "server.stats")
        time.sleep(0.8)  # No network traffic until the worker should have finished.
        after = result(connection, "server.stats")
        idle_delta = {key: after[key] - before[key] for key in before}
        assert idle_delta["task_notifications"] >= 1 and idle_delta["service_iterations"] >= 2, idle_delta
        assert result(connection, "tasks.get", task_id=task)["state"] == "succeeded"
        release(connection, task)
        checks.append("worker completion wakes otherwise idle main loop")

        running = submit(connection, 30000)
        wait_state(connection, running, {"running"})

        def query_worker(worker_id):
            client = Connection(port)
            samples = []
            try:
                for index in range(10):
                    started = time.perf_counter()
                    assert client.call("engine.info", f"{worker_id}-{index}")["result"]
                    samples.append((time.perf_counter() - started) * 1000)
                return samples
            finally:
                client.close()

        with ThreadPoolExecutor(max_workers=3) as executor:
            query_samples: list[float] = sum(executor.map(query_worker, range(3)), [])
        assert result(connection, "tasks.get", task_id=running)["state"] == "running"
        pending = [submit(connection, 30000) for _ in range(8)]
        full = connection.call("tasks.submit", params=dict(operation="diagnostics.delay", duration_ms=1))
        assert full["error"]["code"] == -32010
        assert connection.call("tasks.release", params={"task_id": running})["error"]["code"] == -32013
        assert result(connection, "tasks.cancel", task_id=pending[0])["state"] == "cancelled"
        release(connection, pending.pop(0))
        pending.append(submit(connection, 30000))
        assert result(connection, "tasks.stats")["pending"] == 8
        for task_id in pending:
            assert result(connection, "tasks.cancel", task_id=task_id)["state"] == "cancelled"
            release(connection, task_id)
        started = time.perf_counter()
        assert result(connection, "tasks.cancel", task_id=running)["state"] in {"cancelling", "cancelled"}
        assert wait_state(connection, running, {"cancelled"}) == "cancelled"
        cancel_ms = (time.perf_counter() - started) * 1000
        assert result(connection, "tasks.cancel", task_id=running)["state"] == "cancelled"
        release(connection, running)
        checks.append("30s job leaves queries responsive on three other clients")
        checks.append("eight pending jobs, overflow rejection and slot recovery")
        checks.append("queued cancellation, running cooperative cancellation and idempotent cancel")
        checks.append("active task release rejected; terminal release frees records")

        detached = Connection(port)
        task = submit(detached, 100)
        detached.close()
        assert wait_state(connection, task, {"succeeded"}) == "succeeded"
        release(connection, task)
        checks.append("task lifetime is process-scoped, not cancelled by client disconnect")

        cli = subprocess.run(
            [
                sys.executable,
                str(ROOT / "tools/rpc_client.py"),
                "--port",
                str(port),
                "--method",
                "tasks.submit",
                "--params-file",
                str(ROOT / "examples/tasks-delay.json"),
            ],
            capture_output=True,
            timeout=5,
        )
        assert cli.returncode == 0, cli.stderr
        task = json.loads(cli.stdout)["result"]["task_id"]
        cli_cancel = subprocess.run(
            [
                sys.executable,
                str(ROOT / "tools/rpc_client.py"),
                "--port",
                str(port),
                "--method",
                "tasks.cancel",
                "--task-id",
                task,
            ],
            capture_output=True,
            timeout=5,
        )
        assert cli_cancel.returncode == 0, cli_cancel.stderr
        wait_state(connection, task, {"cancelled"})
        release(connection, task)
        checks.append("command-line JSON parameter file and task ID argument execute real requests")

        retained = []
        for _ in range(32):
            task = submit(connection, 1)
            assert wait_state(connection, task, {"succeeded"}) == "succeeded"
            retained.append(task)
        assert result(connection, "tasks.stats")["records"] == 32
        assert (
            connection.call("tasks.submit", params=dict(operation="diagnostics.delay", duration_ms=1))["error"]["code"]
            == -32011
        )
        for task in retained:
            release(connection, task)
        assert result(connection, "tasks.stats")["records"] == 0
        checks.append("32-record bound includes terminal jobs; explicit release restores capacity")

        running = submit(connection, 30000)
        wait_state(connection, running, {"running"})
        submit(connection, 30000)
        started = time.perf_counter()
        assert result(connection, "server.shutdown")["stopping"]
        assert process.wait(timeout=3) == 0
        shutdown_ms = (time.perf_counter() - started) * 1000
        checks.append("shutdown cancels running and queued jobs, joins worker and exits cleanly")

    actual = DEFAULT_BINARY.with_name(DEFAULT_BINARY.name.replace(".console.exe", ".exe"))
    report = dict(
        status="passed",
        executable_sha256=hashlib.sha256(actual.read_bytes()).hexdigest(),
        checks=checks,
        completion_idle_delta=idle_delta,
        measurements=dict(
            query_count=30,
            maximum_query_ms=round(max(query_samples), 3),
            cancel_ms=round(cancel_ms, 3),
            shutdown_ms=round(shutdown_ms, 3),
        ),
        limitation="Diagnostics delay workload only; not a rendering/import benchmark or cancellation SLA.",
    )
    (ARTIFACTS / "task-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
