"""Run protocol and lifecycle checks against the newly built native binary."""

import hashlib
import json
import socket
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from runtime_projects import ARTIFACTS
from host_platform import engine_binary
from paths import ENGINE_ROOT, NATIVE_PROJECT, ensure_native_cache

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BINARY = engine_binary("service", console=True)


class Connection:
    def __init__(self, port):
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=3)
        self.reader = self.socket.makefile("rb")

    def send(self, value):
        self.socket.sendall((json.dumps(value, ensure_ascii=False) + "\n").encode())

    def read(self):
        data = self.reader.readline(65537)
        assert data and len(data) <= 65536, "Missing or oversized response"
        return json.loads(data)

    def close(self):
        self.reader.close()
        self.socket.close()

    def call(self, method, request_id=1, **extra):
        self.send(dict(jsonrpc="2.0", id=request_id, method=method, **extra))
        result = self.read()
        assert result["jsonrpc"] == "2.0" and result["id"] == request_id
        return result


def available_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def command(binary, *args):
    ensure_native_cache()
    return [
        str(binary),
        "--headless",
        "--path",
        str(NATIVE_PROJECT),
        "--main-loop",
        "AgentMainLoop",
        "--",
        *args,
    ]


@contextmanager
def daemon(binary):
    port = available_port()
    log_path = ARTIFACTS / "native-runtime.log"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(command(binary, "--port", str(port)), stdout=log, stderr=log)
        connection = None
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("Native process exited; see " + str(log_path))
                try:
                    connection = Connection(port)
                    break
                except OSError:
                    time.sleep(0.05)
            if connection is None:
                raise TimeoutError("Native process startup timed out")
            yield process, connection, port
        finally:
            if connection:
                connection.close()
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


def main():
    binary = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_BINARY
    actual_executable = binary.with_name(binary.name.replace(".console.exe", ".exe"))
    if not binary.is_file() or not actual_executable.is_file():
        raise FileNotFoundError(
            "Native executable or console wrapper is missing. "
            "Check build output and security quarantine before running verification: " + str(actual_executable)
        )
    (ARTIFACTS).mkdir(exist_ok=True)
    checks = []
    with daemon(binary) as (process, connection, port):
        info = connection.call("engine.info")["result"]
        assert info["implementation"] == "native-agent-runtime"
        capabilities = connection.call("engine.capabilities")["result"]
        assert capabilities["event_driven"] and capabilities["batch"]
        checks.append("new native binary, registered CLI MainLoop and capability query")

        # Split a Unicode request, including in the middle of a UTF-8 sequence.
        wire = (
            json.dumps(dict(jsonrpc="2.0", id="\u4e2d\u6587", method="engine.info"), ensure_ascii=False) + "\n"
        ).encode()
        cut = wire.index("\u4e2d".encode()) + 1
        connection.socket.sendall(wire[:cut])
        time.sleep(0.03)
        connection.socket.sendall(wire[cut:])
        assert connection.read()["id"] == "\u4e2d\u6587"
        checks.append("fragmented TCP input and Unicode request IDs")

        for request_id in range(40):
            connection.send(dict(jsonrpc="2.0", id=request_id, method="engine.info"))
        replies = [connection.read() for _ in range(40)]
        assert {item["id"] for item in replies} == set(range(40))
        checks.append("40 pipelined requests spanning per-frame budget")

        cases = [
            (b"bad-json\n", -32700),
            (b"null\n", -32600),
            (b"[]\n", -32600),
            (b'{"jsonrpc":"1.0","method":"engine.info","id":1}\n', -32600),
            (b'{"jsonrpc":"2.0","method":3,"id":1}\n', -32600),
            (b'{"jsonrpc":"2.0","method":"engine.info","id":true}\n', -32600),
            (b'{"jsonrpc":"2.0","method":"engine.info","params":1,"id":1}\n', -32600),
            (b'{"jsonrpc":"2.0","method":"missing","id":1}\n', -32601),
            (b'{"jsonrpc":"2.0","method":"engine.info","params":{"x":1},"id":1}\n', -32602),
        ]
        for wire, code in cases:
            connection.socket.sendall(wire)
            assert connection.read()["error"]["code"] == code
        checks.append("parse, request structure, ID type, method and parameter errors")

        connection.send([
            dict(jsonrpc="2.0", method="engine.info"),
            dict(jsonrpc="2.0", id="batch", method="engine.info"),
            123,
            [],
        ])
        batch = connection.read()
        assert len(batch) == 3 and batch[0]["id"] == "batch"
        assert all(item["error"]["code"] == -32600 for item in batch[1:])
        connection.send([dict(jsonrpc="2.0", method="engine.info")])
        connection.send(dict(jsonrpc="2.0", method="missing"))
        assert connection.call("engine.info", "after-notifications")["result"]
        checks.append("mixed batch, nested batch rejection and notification silence")

        connection.send([dict(jsonrpc="2.0", id=i, method="engine.info") for i in range(65)])
        assert connection.read()["error"]["code"] == -32600
        assert connection.call("engine.info", None, params=[])["result"]
        checks.append("batch size limit, null ID and empty positional parameters")

        def worker(worker_id):
            client = Connection(port)
            try:
                for index in range(20):
                    assert client.call("engine.info", f"{worker_id}:{index}")["result"]
            finally:
                client.close()

        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(worker, range(4)))
        checks.append("four concurrent clients, 80 correlated requests")

        for payload in (b"\xff\n", b"x" * 65537):
            abusive = Connection(port)
            try:
                abusive.socket.sendall(payload)
                try:
                    assert abusive.socket.recv(1) == b""
                except ConnectionResetError:
                    pass
            finally:
                abusive.close()
            assert connection.call("engine.info")["result"]
        checks.append("invalid UTF-8 and oversized connection isolated from other clients")

        occupied = [Connection(port) for _ in range(7)]
        try:
            for client in occupied:
                assert client.call("engine.info")["result"]
            refused = Connection(port)
            try:
                try:
                    assert refused.socket.recv(1) == b""
                except ConnectionResetError:
                    pass
            finally:
                refused.close()
        finally:
            for client in occupied:
                client.close()
        assert connection.call("engine.info")["result"]
        checks.append("eight-client limit rejects ninth connection without stopping service")

        # A second instance must report bind failure, not attach to the first.
        conflict = subprocess.run(command(binary, "--port", str(port)), capture_output=True, timeout=15)
        assert conflict.returncode == 1, conflict.stderr
        checks.append("occupied-port startup failure exits with code 1")

        elapsed = []
        for index in range(50):
            started = time.perf_counter()
            connection.call("engine.info", index)
            elapsed.append((time.perf_counter() - started) * 1000)

        assert connection.call("server.shutdown")["result"]["stopping"]
        assert process.wait(timeout=5) == 0
        checks.append("shutdown acknowledgment delivered before clean process exit")
        # The old listening socket must no longer be accepting clients.
        try:
            leftover = socket.create_connection(("127.0.0.1", port), timeout=0.5)
        except OSError:
            pass
        else:
            leftover.close()
            raise AssertionError("Shutdown left listening socket open")

    for args in [("--port", "0"), ("--port", "65536"), ("--port", "abc"), ("--port",), ("--unknown",)]:
        result = subprocess.run(command(binary, *args), capture_output=True, timeout=15)
        assert result.returncode == 2, (args, result.stderr)
    help_result = subprocess.run(command(binary, "--help"), capture_output=True, timeout=15)
    assert help_result.returncode == 0 and b"--port" in help_result.stdout
    checks.append("invalid CLI options exit 2; help exits 0")

    report = dict(
        status="passed",
        checked_at=datetime.now(timezone.utc).isoformat(),
        binary=str(binary),
        binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        executable_sha256=hashlib.sha256(actual_executable.read_bytes()).hexdigest(),
        engine_commit=subprocess.check_output(["git", "-C", str(ENGINE_ROOT), "rev-parse", "HEAD"], text=True).strip(),
        engine_hooks_sha256={
            name: hashlib.sha256((ENGINE_ROOT / name).read_bytes()).hexdigest()
            for name in ["core/os/main_loop.h", "platform/windows/os_windows.cpp"]
        },
        native_sources={
            str(p.relative_to(ENGINE_ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ENGINE_ROOT / "modules/agent_runtime").rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts
        },
        runtime=info,
        capabilities=capabilities,
        checks=checks,
        latency=dict(
            samples=50,
            method="engine.info",
            unit="ms",
            p50=round(statistics.median(elapsed), 3),
            p95=round(sorted(elapsed)[47], 3),
            note="Loopback smoke baseline; unoptimized " + capabilities["loop_driver"] + ", not an SLA.",
        ),
    )
    (ARTIFACTS / "native-verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
