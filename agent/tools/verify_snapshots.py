"""Verify real PackedScene reconstruction of the isolated fixture."""

import hashlib
import json
import time

from runtime_projects import ARTIFACTS
from stdio_client import StdioClient
from verify_native import DEFAULT_BINARY, daemon
from verify_websocket import websocket_daemon


def value(client, method, **params):
    response = client.call(method, params=params)
    assert "result" in response, response
    return response["result"]


if __name__ == "__main__":
    checks = []
    with daemon(DEFAULT_BINARY) as (_, client, _):
        initial = value(client, "experiment.state")
        assert initial["value"] == 0 and initial["child_count"] == 1
        value(client, "experiment.set", value=12)
        started = time.perf_counter()
        first = value(client, "snapshot.create")["snapshot_id"]
        create_ms = (time.perf_counter() - started) * 1000
        value(client, "experiment.set", value=99)
        second = value(client, "snapshot.create")["snapshot_id"]
        started = time.perf_counter()
        restored = value(client, "snapshot.restore", snapshot_id=first)
        restore_ms = (time.perf_counter() - started) * 1000
        assert restored["value"] == 12 and restored["root"] == initial["root"] and restored["child_count"] == 1
        assert value(client, "snapshot.restore", snapshot_id=second)["value"] == 99
        value(client, "experiment.set", value=7)
        assert value(client, "snapshot.restore", snapshot_id=first)["value"] == 12
        checks.append(
            "real Node metadata round-trips through independent PackedScene snapshots and repeated instantiation"
        )
        assert client.call("experiment.set", params={"value": True})["error"]["code"] == -32602
        assert client.call("snapshot.restore", params={"snapshot_id": "missing"})["error"]["code"] == -32031
        assert value(client, "experiment.state")["value"] == 12
        value(client, "snapshot.release", snapshot_id=first)
        assert client.call("snapshot.restore", params={"snapshot_id": first})["error"]["code"] == -32031
        value(client, "snapshot.release", snapshot_id=second)
        ids = [value(client, "snapshot.create")["snapshot_id"] for _ in range(8)]
        assert client.call("snapshot.create")["error"]["code"] == -32030
        for snapshot_id in ids:
            value(client, "snapshot.release", snapshot_id=snapshot_id)
        assert value(client, "experiment.state")["snapshots"] == 0
        checks.append("bad inputs, unknown/released IDs and eight-snapshot bound preserve fixture state")
        with websocket_daemon() as (ws_process, websocket, _):
            stdio = StdioClient("snapshot-parity")
            try:
                for peer in [client, websocket, stdio]:
                    value(peer, "experiment.set", value=23)
                    snap = value(peer, "snapshot.create")["snapshot_id"]
                    value(peer, "experiment.set", value=-4)
                    assert value(peer, "snapshot.restore", snapshot_id=snap)["value"] == 23
                    value(peer, "snapshot.release", snapshot_id=snap)
                value(stdio, "server.shutdown")
                assert stdio.process.wait(timeout=5) == 0
                value(websocket, "server.shutdown")
                assert ws_process.wait(timeout=5) == 0
            finally:
                stdio.close()
        checks.append("same snapshot behavior over TCP, STDIO and WebSocket")
    actual = DEFAULT_BINARY.with_name(DEFAULT_BINARY.name.replace(".console.exe", ".exe"))
    report = dict(
        status="passed",
        executable_sha256=hashlib.sha256(actual.read_bytes()).hexdigest(),
        checks=checks,
        measurements=dict(nodes=2, create_roundtrip_ms=round(create_ms, 3), restore_roundtrip_ms=round(restore_ms, 3)),
        scope="Owned fixture only: two Nodes and serializable metadata. Not live SceneTree/process/physics/GPU/external-resource state.",
    )
    (ARTIFACTS / "snapshots-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
