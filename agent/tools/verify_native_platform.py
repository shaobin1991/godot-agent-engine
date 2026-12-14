"""Run native transport and wakeup contracts against a selected host executable."""

import argparse
import hashlib
import json
import os
import queue
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from host_platform import engine_binary, process_options, worker_environment
from runtime_projects import ARTIFACTS
from websocket_client import WebSocketRPC


class PipeRPC:
    def __init__(self, process):
        self.process = process
        self.responses = queue.Queue()
        self.reader = threading.Thread(target=self.read_loop, daemon=True)
        self.reader.start()

    def read_loop(self):
        for line in self.process.stdout:
            self.responses.put(json.loads(line))
        self.responses.put(None)

    def raw(self, data):
        self.process.stdin.write(data)
        self.process.stdin.flush()

    def read(self):
        response = self.responses.get(timeout=15)
        assert response is not None, "Native STDIO closed before its response"
        return response

    def call(self, method, identity=1, **extra):
        self.raw((json.dumps(dict(jsonrpc="2.0", id=identity, method=method, **extra)) + "\n").encode())
        response = self.read()
        assert response["id"] == identity, response
        return response


class TCPRPC:
    def __init__(self, port):
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.reader = self.socket.makefile("rb")

    def raw(self, data):
        self.socket.sendall(data)

    def read(self):
        return json.loads(self.reader.readline())

    def call(self, method, identity=1, **extra):
        self.raw((json.dumps(dict(jsonrpc="2.0", id=identity, method=method, **extra)) + "\n").encode())
        response = self.read()
        assert response["id"] == identity, response
        return response

    def close(self):
        self.reader.close()
        self.socket.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, default=engine_binary("service"))
    parser.add_argument("--output", type=Path, default=ARTIFACTS / "native-platform-check")
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    processes, clients, readers, logs = [], [], [], []
    checks = []
    with tempfile.TemporaryDirectory(prefix="native-contract-") as temporary:
        project = Path(temporary).resolve()
        (project / "project.godot").write_text("config_version=5\n", encoding="utf-8")
        env = worker_environment(project / "private")

        def launch(transport, port=None):
            log = (output / (transport + "-" + str(len(processes)) + ".log")).open("wb")
            logs.append(log)
            command = [
                str(binary),
                "--quiet",
                "--headless",
                "--path",
                str(project),
                "--main-loop",
                "AgentMainLoop",
                "--",
                "--transport",
                transport,
            ]
            if port is not None:
                command += ["--port", str(port)]
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE if transport == "stdio" else log,
                stderr=log,
                env=env,
                **process_options(),
            )
            processes.append(process)
            return process

        def port():
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                return probe.getsockname()[1]

        try:
            pipe_process = launch("stdio")
            pipe = PipeRPC(pipe_process)
            readers.append(pipe)
            tcp_port = port()
            tcp_process = launch("tcp", tcp_port)
            deadline = time.monotonic() + 15
            while True:
                assert tcp_process.poll() is None
                try:
                    tcp = TCPRPC(tcp_port)
                    clients.append(tcp)
                    break
                except OSError:
                    assert time.monotonic() < deadline
                    time.sleep(0.02)
            for rpc in [pipe, tcp]:
                assert rpc.call("engine.info")["result"]["implementation"] == "native-agent-runtime"
                capability = rpc.call("engine.capabilities")["result"]
                assert capability["event_driven"]
                assert capability["loop_driver"].startswith("windows-" if os.name == "nt" else "posix-"), capability
                first = rpc.call("server.stats")["result"]["service_iterations"]
                time.sleep(0.3)
                second = rpc.call("server.stats")["result"]["service_iterations"]
                assert second - first < 50, (first, second)
            checks.append("STDIO/TCP startup and blocking idle wakeup")
            for wire in [b"bad-json\n", b"[]\n", b"null\n", b'{"jsonrpc":"2.0","method":"missing","id":"unknown"}\n']:
                pipe.raw(wire)
                tcp.raw(wire)
                assert pipe.read() == tcp.read()
            for rpc in [pipe, tcp]:
                rpc.raw(b'{"jsonrpc":"2.0","method":"engine.info"}\n')
                assert rpc.call("engine.info", "after-notification")["result"]
                wire = (
                    json.dumps(dict(jsonrpc="2.0", method="engine.info", id="中文"), ensure_ascii=False) + "\n"
                ).encode()
                cut = wire.index("中".encode()) + 1
                rpc.raw(wire[:cut])
                time.sleep(0.02)
                rpc.raw(wire[cut:])
                assert rpc.read()["id"] == "中文"
                task = rpc.call("tasks.submit", params=dict(operation="diagnostics.delay", duration_ms=30000))[
                    "result"
                ]["task_id"]
                deadline = time.monotonic() + 3
                while rpc.call("tasks.get", params=dict(task_id=task))["result"]["state"] != "running":
                    assert time.monotonic() < deadline
                    time.sleep(0.005)
                rpc.call("tasks.cancel", params=dict(task_id=task))
                deadline = time.monotonic() + 3
                while rpc.call("tasks.get", params=dict(task_id=task))["result"]["state"] != "cancelled":
                    assert time.monotonic() < deadline
                rpc.call("tasks.release", params=dict(task_id=task))
                task = rpc.call("tasks.submit", params=dict(operation="diagnostics.delay", duration_ms=20))["result"][
                    "task_id"
                ]
                deadline = time.monotonic() + 3
                while rpc.call("tasks.get", params=dict(task_id=task))["result"]["state"] != "succeeded":
                    assert time.monotonic() < deadline
                    time.sleep(0.005)
                rpc.call("tasks.release", params=dict(task_id=task))
            checks.append("shared errors, notifications, Unicode fragmentation and task cancellation")
            half = TCPRPC(tcp_port)
            clients.append(half)
            half.raw(
                b"".join(
                    (json.dumps(dict(jsonrpc="2.0", method="engine.info", id=i)) + "\n").encode() for i in range(40)
                )
                + b'{"partial":'
            )
            half.socket.shutdown(socket.SHUT_WR)
            assert {half.read()["id"] for _ in range(40)} == set(range(40))
            assert half.reader.read(1) == b""
            checks.append("TCP half-close drains buffered requests")
            ws_port = port()
            ws_process = launch("websocket", ws_port)
            deadline = time.monotonic() + 15
            while True:
                assert ws_process.poll() is None
                try:
                    ws = WebSocketRPC(f"ws://127.0.0.1:{ws_port}/rpc")
                    clients.append(ws)
                    break
                except OSError:
                    assert time.monotonic() < deadline
                    time.sleep(0.02)
            assert ws.call("engine.capabilities")["result"]["transport"] == "websocket-text-json"
            assert ws.call("godot.class_exists", params={"class": "Node"})["result"]
            ws.call("server.shutdown")
            ws_process.wait(timeout=8)
            assert ws_process.returncode == 0
            checks.append("independent RFC WebSocket handshake, request and shutdown")
            pipe.call("server.shutdown")
            assert pipe_process.wait(timeout=8) == 0
            tcp.call("server.shutdown")
            assert tcp_process.wait(timeout=8) == 0
            eof_process = launch("stdio")
            eof = PipeRPC(eof_process)
            readers.append(eof)
            eof.raw(
                b"".join(
                    (json.dumps(dict(jsonrpc="2.0", method="engine.info", id=i)) + "\n").encode() for i in range(40)
                )
                + b'{"partial":'
            )
            eof_process.stdin.close()
            assert {eof.read()["id"] for _ in range(40)} == set(range(40))
            assert eof_process.wait(timeout=8) == 0
            checks.append("STDIO EOF and open-input shutdown finish without hanging readers")
            slow = launch("stdio")
            try:
                slow.stdin.write(b'{"jsonrpc":"2.0","method":"engine.capabilities","id":1}\n' * 500)
                slow.stdin.flush()
            except BrokenPipeError:
                pass
            assert slow.wait(timeout=10) == 1
            checks.append("unread stdout remains bounded and blocked writer cancels")
            broken = launch("stdio")
            broken.stdout.close()
            try:
                broken.stdin.write(b'{"jsonrpc":"2.0","method":"engine.info","id":1}\n')
                broken.stdin.flush()
            except BrokenPipeError:
                pass
            assert broken.wait(timeout=10) == 1
            checks.append("closed stdout reports failure instead of SIGPIPE termination")
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=10)
            for client in clients:
                client.close()
            for reader in readers:
                reader.reader.join(timeout=3)
            for process in processes:
                if process.stdin and not process.stdin.closed:
                    try:
                        process.stdin.close()
                    except BrokenPipeError:
                        pass
                if process.stdout and process.stdout not in logs:
                    process.stdout.close()
            for log in logs:
                log.close()
    report = dict(
        status="passed",
        binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        checks=checks,
        scope="Native diagnostic transport contracts; not trusted-project process-tree ownership or offscreen rendering acceptance",
    )
    (output / "result.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
