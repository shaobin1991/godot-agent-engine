"""Validate the native WebSocket transport using an independent RFC client."""

import base64
import hashlib
import json
import os
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from runtime_projects import ARTIFACTS
from stdio_client import StdioClient
from verify_native import DEFAULT_BINARY, available_port, command, daemon
from websocket_client import WebSocketRPC, connect_rpc
from websockets.exceptions import ConnectionClosed, InvalidHandshake


@contextmanager
def websocket_daemon():
    port = available_port()
    with (ARTIFACTS / "websocket-runtime.log").open("wb") as log:
        process = subprocess.Popen(
            command(DEFAULT_BINARY, "--transport", "websocket", "--port", str(port)), stdout=log, stderr=log
        )
        client = None
        try:
            deadline = time.monotonic() + 15
            last_error = None
            while time.monotonic() < deadline:
                assert process.poll() is None, "WebSocket process exited; inspect websocket-runtime.log"
                try:
                    client = WebSocketRPC(f"ws://127.0.0.1:{port}/rpc")
                    break
                except (OSError, InvalidHandshake) as error:
                    last_error = error
                    time.sleep(0.05)
            assert client is not None, ("Handshake failed", last_error)
            yield process, client, port
        finally:
            if client:
                client.close()
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


def request_header(port, path="/rpc", extra="", key=None):
    key = key or base64.b64encode(os.urandom(16)).decode()
    return (
        f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\n"
        f"Connection: keep-alive, Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: {key}\r\n" + extra + "\r\n"
    ).encode()


def upgrade_response(connection):
    data = b""
    while b"\r\n\r\n" not in data:
        part = connection.recv(4096)
        if not part:
            break
        data += part
    return data


def expect_close(connection, expected=None):
    try:
        connection.recv(timeout=4)
    except ConnectionClosed as error:
        if expected is not None:
            assert error.rcvd and error.rcvd.code == expected, error
        return
    raise AssertionError("Connection should have closed")


if __name__ == "__main__":
    (ARTIFACTS).mkdir(exist_ok=True)
    checks = []
    with websocket_daemon() as (process, client, port):
        url = f"ws://127.0.0.1:{port}/rpc"
        capabilities = client.call("engine.capabilities")["result"]
        assert capabilities["transport"] == "websocket-text-json" and capabilities["event_driven"]
        assert client.call("engine.info")["result"]["implementation"] == "native-agent-runtime"
        checks.append("independent websockets client completes RFC upgrade and queries native methods")
        with daemon(DEFAULT_BINARY) as (_, tcp, _):
            stdio = StdioClient("websocket-parity")
            try:
                for wire in [
                    "bad-json",
                    "null",
                    "[]",
                    '{"jsonrpc":"2.0","method":"missing","id":"x"}',
                    '{"jsonrpc":"2.0","method":"engine.info","id":1,"params":[1]}',
                    '[{"jsonrpc":"2.0","method":"missing","id":7},[],3]',
                ]:
                    client.connection.send(wire)
                    tcp.socket.sendall((wire + "\n").encode())
                    stdio.raw((wire + "\n").encode())
                    assert client.read() == tcp.read() == stdio.read()
                assert stdio.call("server.shutdown")["result"]["stopping"]
                assert stdio.process.wait(timeout=5) == 0
            finally:
                stdio.close()
        checks.append("TCP, STDIO and WebSocket return identical errors and batch semantics")
        client.send(dict(jsonrpc="2.0", method="engine.info"))
        client.send([dict(jsonrpc="2.0", method="missing")])
        assert client.call("engine.info", "\u4e2d\u6587")["result"]
        request = json.dumps(dict(jsonrpc="2.0", id="fragmented", method="engine.info"))
        client.connection.send([request[:20], request[20:]])
        assert client.read()["id"] == "fragmented"
        client.connection.send(json.dumps(dict(jsonrpc="2.0", id="pretty", method="engine.info"), indent=2))
        assert client.read()["id"] == "pretty"
        for index in range(40):
            client.send(dict(jsonrpc="2.0", id=index, method="engine.info"))
        assert {client.read()["id"] for _ in range(40)} == set(range(40))
        assert client.connection.ping(b"probe").wait(3)
        checks.append("text message boundaries, fragmented messages, Unicode, notifications, pipelining and ping/pong")
        before = client.call("server.stats")["result"]
        time.sleep(0.3)
        after = client.call("server.stats")["result"]
        idle_delta = {key: after[key] - before[key] for key in before}
        assert idle_delta["service_iterations"] < 10 and idle_delta["engine_process_frames"] == 0, idle_delta
        checks.append("open idle WebSocket waits for events without driving automatic game frames")

        def query_worker(index):
            other = WebSocketRPC(url)
            try:
                for number in range(10):
                    assert other.call("engine.info", f"{index}:{number}")["result"]
            finally:
                other.close()

        with ThreadPoolExecutor(max_workers=3) as executor:
            list(executor.map(query_worker, range(3)))
        task = client.call("tasks.submit", params=dict(operation="diagnostics.delay", duration_ms=30000))["result"][
            "task_id"
        ]
        assert client.call("engine.info")["result"]
        assert client.call("tasks.cancel", params={"task_id": task})["result"]["state"] in {"cancelled", "cancelling"}
        deadline = time.monotonic() + 3
        while client.call("tasks.get", params={"task_id": task})["result"]["state"] != "cancelled":
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert client.call("tasks.release", params={"task_id": task})["result"]["released"]
        checks.append("three concurrent clients and shared bounded task service with cancellation")

        for data, expected in [
            (request_header(port, path="/wrong"), b"404"),
            (request_header(port, extra="Origin: https://example.com\r\n"), b"403"),
            (request_header(port, key="not-base64"), b"400"),
            (b"GET /rpc\r\n\r\n", b"400"),
            (request_header(port, extra="X-Large: " + "x" * 4096 + "\r\n"), b"431"),
        ]:
            with socket.create_connection(("127.0.0.1", port), timeout=3) as raw:
                raw.sendall(data)
                assert expected in upgrade_response(raw).split(b"\r\n")[0]
            assert client.call("engine.info")["result"]
        checks.append(
            "invalid request lines, path, Origin, key and oversized headers rejected without affecting other clients"
        )
        with socket.create_connection(("127.0.0.1", port), timeout=7) as idle:
            started = time.perf_counter()
            idle.sendall(b"GET /rpc HTTP/1.1\r\n")
            assert client.call("engine.info")["result"]
            assert idle.recv(1) == b""
            handshake_timeout_ms = (time.perf_counter() - started) * 1000
        checks.append("incomplete handshake expires via timer while unrelated client stays responsive")

        for payload, expected_code in [(b"binary", 1003), ("x" * 65537, 1009)]:
            other = connect_rpc(url)
            try:
                other.send(payload)
                expect_close(other, expected_code)
            finally:
                other.close()
            assert client.call("engine.info")["result"]
        checks.append("binary input and oversized messages close only the offending session")

        for raw_frame, expected_code in [(b"\x81\x02{}", 1002), (b"\x81\x81\x01\x02\x03\x04\xfe", 1007)]:
            other = connect_rpc(url)
            try:
                other.socket.sendall(raw_frame)
                expect_close(other, expected_code)
            finally:
                other.close()
            assert client.call("engine.info")["result"]
        checks.append("unmasked frames and invalid UTF-8 text trigger RFC close codes without crashing service")

        occupied = [WebSocketRPC(url) for _ in range(7)]
        try:
            for other in occupied:
                assert other.call("engine.info")["result"]
            try:
                extra = connect_rpc(url)
            except (InvalidHandshake, OSError):
                pass
            else:
                extra.close()
                raise AssertionError("Ninth client should have been rejected")
        finally:
            for other in occupied:
                other.close()
        with socket.create_connection(("127.0.0.1", port), timeout=3) as unresponsive:
            unresponsive.sendall(request_header(port))
            assert b"101" in upgrade_response(unresponsive).split(b"\r\n")[0]
            started = time.perf_counter()
            assert client.call("server.shutdown")["result"]["stopping"]
            expect_close(client.connection, 1001)
            # This raw peer never acknowledges the server's Close frame.
            assert process.wait(timeout=5) == 0
            shutdown_timeout_ms = (time.perf_counter() - started) * 1000
            assert shutdown_timeout_ms < 3000
            close_bytes = b""
            while True:
                data = unresponsive.recv(128)
                if not data:
                    break
                close_bytes += data
            assert close_bytes and close_bytes[0] == 0x88
        checks.append("eight-client cap, graceful shutdown and bounded close for a peer that never acknowledges")
    actual = DEFAULT_BINARY.with_name(DEFAULT_BINARY.name.replace(".console.exe", ".exe"))
    report = dict(
        status="passed",
        executable_sha256=hashlib.sha256(actual.read_bytes()).hexdigest(),
        checks=checks,
        capabilities=capabilities,
        handshake_timeout_ms=round(handshake_timeout_ms, 3),
        shutdown_unresponsive_ms=round(shutdown_timeout_ms, 3),
        idle_delta=idle_delta,
        limitation="Windows loopback ws:// native clients only; no browser Origin, TLS, authentication, MCP or public deployment.",
    )
    (ARTIFACTS / "websocket-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
