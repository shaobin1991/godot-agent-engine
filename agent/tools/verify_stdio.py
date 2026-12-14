"""Check shared protocol semantics, STDIO isolation and pipe lifecycle."""

import hashlib
import json
import subprocess
import time

from runtime_projects import ARTIFACTS
from paths import NATIVE_PROJECT
from stdio_client import StdioClient
from verify_native import DEFAULT_BINARY, daemon

if __name__ == "__main__":
    checks = []
    stdio = StdioClient("stdio-verification")
    try:
        info = stdio.call("engine.info")["result"]
        assert info["implementation"] == "native-agent-runtime"
        capabilities = stdio.call("engine.capabilities")["result"]
        assert (
            capabilities["transport"] == "stdio-newline-json"
            and capabilities["event_driven"]
            and capabilities["max_clients"] == 1
        )
        checks.append("quiet STDIO starts with pure JSON responses; capability declares pipe events")
        corpus = [
            b"bad-json\n",
            b"null\n",
            b"[]\n",
            b'{"jsonrpc":"2.0","method":7,"id":false}\n',
            b'{"jsonrpc":"2.0","method":"missing","id":"unknown"}\n',
            b'{"jsonrpc":"2.0","method":"engine.info","id":1,"params":[1]}\n',
            b'[{"jsonrpc":"2.0","method":"missing","id":"batch"},[],3]\n',
        ]
        with daemon(DEFAULT_BINARY) as (_, tcp, _):
            for wire in corpus:
                tcp.socket.sendall(wire)
                stdio.raw(wire)
                assert tcp.read() == stdio.read()
        checks.append("TCP and STDIO produce identical protocol errors and mixed batch results")
        stdio.send(dict(jsonrpc="2.0", method="engine.info"))
        stdio.send([dict(jsonrpc="2.0", method="missing")])
        assert stdio.call("engine.info", "after-notifications")["result"]
        wire = (
            json.dumps(dict(jsonrpc="2.0", method="engine.info", id="\u4e2d\u6587"), ensure_ascii=False) + "\n"
        ).encode()
        cut = wire.index("\u4e2d".encode()) + 1
        stdio.raw(wire[:cut])
        time.sleep(0.03)
        stdio.raw(wire[cut:])
        assert stdio.read()["id"] == "\u4e2d\u6587"
        for index in range(40):
            stdio.send(dict(jsonrpc="2.0", method="engine.info", id=index))
        assert {stdio.read()["id"] for _ in range(40)} == set(range(40))
        checks.append("notifications remain silent; Unicode fragments and 40 pipelined requests correlate")
        task = stdio.call("tasks.submit", params=dict(operation="diagnostics.delay", duration_ms=30000))["result"][
            "task_id"
        ]
        assert stdio.call("engine.info")["result"]
        assert stdio.call("tasks.cancel", params={"task_id": task})["result"]["state"] in {"cancelling", "cancelled"}
        deadline = time.monotonic() + 3
        while stdio.call("tasks.get", params={"task_id": task})["result"]["state"] != "cancelled":
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert stdio.call("tasks.release", params={"task_id": task})["result"]["released"]
        checks.append("same task service remains queryable and cancellable over STDIO")
        assert stdio.call("server.shutdown")["result"]["stopping"]
        assert stdio.process.wait(timeout=5) == 0
        assert stdio.lines.get(timeout=3) is None
        checks.append("shutdown drains acknowledgment and cancels blocked stdin read while parent keeps stdin open")
    finally:
        stdio.close()

    eof = StdioClient("stdio-eof")
    try:
        for index in range(40):
            eof.send(dict(jsonrpc="2.0", method="engine.info", id=index))
        eof.raw(b'{"incomplete":')
        eof.process.stdin.close()
        assert {eof.read()["id"] for _ in range(40)} == set(range(40))
        assert eof.process.wait(timeout=5) == 0
        assert eof.lines.get(timeout=3) is None
        checks.append("EOF drains all complete requests across dispatch budgets and drops final unframed fragment")
    finally:
        eof.close()

    bad = StdioClient("stdio-invalid-utf8")
    try:
        bad.raw(b"\xff\n")
        assert bad.process.wait(timeout=5) == 1
        assert bad.lines.get(timeout=3) is None
        checks.append("invalid UTF-8 exits session with code 1 without stdout log pollution")
    finally:
        bad.close()

    oversized = StdioClient("stdio-oversized-input")
    try:
        try:
            oversized.raw(b"x" * 65537)
        except BrokenPipeError:
            pass
        assert oversized.process.wait(timeout=5) == 1
        assert oversized.lines.get(timeout=3) is None
        checks.append("oversized unframed input terminates bounded session without stdout noise")
    finally:
        oversized.close()

    # No stdout reader: fill the pipe and ensure shutdown does not join a stuck writer forever.
    actual = DEFAULT_BINARY.with_name(DEFAULT_BINARY.name.replace(".console.exe", ".exe"))
    base = [
        str(actual),
        "--quiet",
        "--headless",
        "--path",
        str(NATIVE_PROJECT),
        "--main-loop",
        "AgentMainLoop",
        "--",
    ]
    for options in [
        ["--transport", "unknown"],
        ["--transport", "stdio", "--port", "9876"],
        ["--transport", "stdio", "--polling"],
    ]:
        rejected = subprocess.run(base + options, input=b"", capture_output=True, timeout=5)
        assert rejected.returncode == 2 and rejected.stdout == b""
    no_pipe = subprocess.run(
        base + ["--transport", "stdio"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=5,
    )
    assert no_pipe.returncode == 1 and no_pipe.stdout == b""
    checks.append("invalid transport combinations and non-pipe stdin fail with explicit exit codes")
    with (ARTIFACTS / "stdio-backpressure.stderr.log").open("wb") as log:
        slow = subprocess.Popen(
            [
                str(actual),
                "--quiet",
                "--headless",
                "--path",
                str(NATIVE_PROJECT),
                "--main-loop",
                "AgentMainLoop",
                "--",
                "--transport",
                "stdio",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
        )
        assert slow.stdin is not None and slow.stdout is not None
        try:
            slow.stdin.write(b'{"jsonrpc":"2.0","id":1,"method":"engine.capabilities"}\n' * 400)
            slow.stdin.flush()
            assert slow.wait(timeout=8) == 1
            checks.append("unread stdout hits bounded output limit and cancels blocked writer on exit")
        finally:
            if slow.poll() is None:
                slow.kill()
                slow.wait(timeout=5)
            slow.stdin.close()
            slow.stdout.close()
    report = dict(
        status="passed",
        executable_sha256=hashlib.sha256(actual.read_bytes()).hexdigest(),
        checks=checks,
        capabilities=capabilities,
        limitations="Windows redirected anonymous pipes only; TCP and STDIO select one transport per process; not MCP; WebSocket pending.",
    )
    (ARTIFACTS / "stdio-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
