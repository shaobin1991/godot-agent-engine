"""Exercise owned native objects, graph invariants, and lifetime over real transports."""

import hashlib
import json

from runtime_projects import ARTIFACTS
from stdio_client import StdioClient
from verify_native import DEFAULT_BINARY, Connection, daemon
from verify_websocket import websocket_daemon


def result(client, method, **params):
    response = client.call(method, params=params)
    assert "result" in response, response
    return response["result"]


def rejected(client, method, params, code):
    response = client.call(method, params=params)
    assert "error" in response, (method, params, response)
    assert response["error"]["code"] == code, response
    assert response["error"]["data"]["method"] == method, response
    return response["error"]


def exercise(client):
    policy = result(client, "object.describe")
    assert policy["scope"] == "service-owned-detached-nodes"
    assert set(policy["classes"]) == {"Node", "Node2D"}
    assert policy["max_objects"] == 64 and policy["live_objects"] == 0
    assert set(policy["methods"]) <= set(result(client, "engine.capabilities")["methods"])
    for params in [
        {},
        {"class": "Node", "script": "res://bad.gd"},
        {"class": True},
        {"class": "Node", "name": ""},
        {"class": "Node", "name": "a/b"},
        {"class": "Node", "name": "."},
        {"class": "Node", "name": ".."},
        {"class": "Node", "name": " x "},
        {"class": "Node", "name": "\x00"},
        {"class": "Node", "name": "x" * 65},
    ]:
        rejected(client, "object.create", params, -32602)
    for cls in ["OS", "SceneTree", "Script", "Sprite2D", "NoSuchClass"]:
        rejected(client, "object.create", {"class": cls}, -32042)
    rejected(client, "object.describe", {"extra": True}, -32602)
    rejected(client, "object.inspect", [], -32602)
    rejected(client, "object.call", {"handle": "anything", "method": "free"}, -32601)
    root = result(client, "object.create", **{"class": "Node", "name": "Root"})["handle"]
    child = result(client, "object.create", **{"class": "Node2D", "name": "Child"})["handle"]
    other = result(client, "object.create", **{"class": "Node", "name": "Child"})["handle"]
    grandchild = result(client, "object.create", **{"class": "Node", "name": "\u6807\u8bb0"})["handle"]
    assert len({root, child, other, grandchild}) == 4
    initial = result(client, "object.inspect", handle=child)
    assert initial["parent"] is None and initial["children"] == []
    assert initial["properties"] == dict(
        name="Child", position=dict(x=0, y=0), rotation=0, scale=dict(x=1, y=1), visible=True
    )
    for prop, value in [
        ("position", dict(x=12.5, y=-7)),
        ("rotation", 0.25),
        ("scale", dict(x=-2, y=3)),
        ("visible", False),
        ("name", "Player"),
    ]:
        state = result(client, "object.set", handle=child, property=prop, value=value)
        assert state["properties"][prop] == value, state
    before = result(client, "object.inspect", handle=child)
    for prop, value, code in [
        ("script", "res://bad.gd", -32042),
        ("process_mode", 3, -32042),
        ("position", [1, 2], -32602),
        ("position", dict(x=True, y=0), -32602),
        ("position", dict(x=1, y=2, z=3), -32602),
        ("position", dict(x=1000001, y=0), -32602),
        ("scale", dict(x=0, y=1), -32602),
        ("scale", dict(x=1, y=0.00001), -32602),
        ("rotation", True, -32602),
        ("rotation", "1", -32602),
        ("visible", 0, -32602),
        ("name", "bad/name", -32602),
        (True, 1, -32602),
    ]:
        error = rejected(client, "object.set", dict(handle=child, property=prop, value=value), code)
        assert error["data"]["handle"] == child
        assert result(client, "object.inspect", handle=child) == before
    rejected(client, "object.set", dict(handle=root, property="position", value=dict(x=1, y=2)), -32042)
    rejected(client, "object.set", dict(handle=child, property="visible", value=True, extra=1), -32602)
    rejected(client, "object.release", dict(handle=root, extra=True), -32602)
    client.send([
        dict(jsonrpc="2.0", id="set", method="object.set", params=dict(handle=child, property="visible", value=True)),
        dict(
            jsonrpc="2.0", id="refused", method="object.set", params=dict(handle=child, property="script", value=None)
        ),
        dict(jsonrpc="2.0", id="inspect", method="object.inspect", params=dict(handle=child)),
    ])
    batch = client.read()
    assert [item["id"] for item in batch] == ["set", "refused", "inspect"]
    assert batch[1]["error"]["code"] == -32042 and batch[2]["result"]["properties"]["visible"] is True
    for handle in ["", True, 1, None, "x" * 129]:
        rejected(client, "object.inspect", dict(handle=handle), -32602)
    rejected(client, "object.inspect", dict(handle="forged"), -32040)
    assert result(client, "object.attach", handle=child, parent=root)["parent"] == root
    result(client, "object.attach", handle=grandchild, parent=child)
    result(client, "object.attach", handle=other, parent=root)
    before_root = result(client, "object.inspect", handle=root)
    assert before_root["children"] == [child, other]
    for handle, parent in [(root, root), (root, child), (root, grandchild)]:
        rejected(client, "object.attach", dict(handle=handle, parent=parent), -32042)
        assert result(client, "object.inspect", handle=root) == before_root
    rejected(client, "object.attach", dict(handle=child, parent="forged"), -32040)
    rejected(client, "object.attach", dict(handle=child, parent=1), -32602)
    rejected(client, "object.attach", dict(handle=child), -32602)
    rejected(client, "object.set", dict(handle=other, property="name", value="Player"), -32042)
    detached = result(client, "object.create", **{"class": "Node", "name": "Player"})["handle"]
    rejected(client, "object.attach", dict(handle=detached, parent=root), -32042)
    assert result(client, "object.inspect", handle=detached)["parent"] is None
    result(client, "object.release", handle=detached)
    assert result(client, "object.attach", handle=child, parent=root)["parent"] == root
    assert result(client, "object.attach", handle=child, parent=None)["parent"] is None
    assert result(client, "object.inspect", handle=grandchild)["parent"] == child
    assert result(client, "object.attach", handle=child, parent=other)["parent"] == other
    assert result(client, "object.inspect", handle=root)["children"] == [other]
    freed = result(client, "object.release", handle=child)
    assert set(freed["released"]) == {child, grandchild} and freed["live_objects"] == 2
    for handle in [child, grandchild]:
        for method in ["object.inspect", "object.release"]:
            rejected(client, method, dict(handle=handle), -32040)
    assert result(client, "object.inspect", handle=other)["children"] == []
    new = result(client, "object.create", **{"class": "Node2D"})["handle"]
    assert new not in {root, child, grandchild, other}
    result(client, "object.release", handle=new)
    assert set(result(client, "object.release", handle=root)["released"]) == {root, other}
    assert result(client, "object.describe")["live_objects"] == 0
    handles = [result(client, "object.create", **{"class": "Node", "name": f"N{i}"})["handle"] for i in range(64)]
    rejected(client, "object.create", {"class": "Node"}, -32041)
    for handle in handles[1:]:
        result(client, "object.attach", handle=handle, parent=handles[0])
    assert len(result(client, "object.inspect", handle=handles[0])["children"]) == 63
    assert len(result(client, "object.release", handle=handles[0])["released"]) == 64
    assert result(client, "object.describe")["live_objects"] == 0
    recovered = result(client, "object.create", **{"class": "Node"})["handle"]
    result(client, "object.release", handle=recovered)
    return [
        "capability discovery and class/property policy",
        "strict arguments and class restrictions",
        "real Node2D property roundtrip and Unicode names",
        "rejected writes preserve prior state",
        "batch preserves request IDs and continues after an individual rejected write",
        "attach, detach, reparent, cycle and sibling-name checks",
        "recursive release invalidates descendant handles without reuse",
        "64-object cap and full capacity recovery",
    ]


if __name__ == "__main__":
    (ARTIFACTS).mkdir(exist_ok=True)
    checks = {}
    with daemon(DEFAULT_BINARY) as (process, tcp, port):
        checks["tcp"] = exercise(tcp)
        survivor = result(tcp, "object.create", **{"class": "Node"})["handle"]
        second = Connection(port)
        try:
            assert result(second, "object.inspect", handle=survivor)["handle"] == survivor
        finally:
            second.close()
        result(tcp, "object.release", handle=survivor)
        client = StdioClient("objects")
        try:
            checks["stdio"] = exercise(client)
            foreign = result(client, "object.create", **{"class": "Node"})["handle"]
            local = result(tcp, "object.create", **{"class": "Node"})["handle"]
            assert foreign != local
            rejected(tcp, "object.inspect", dict(handle=foreign), -32040)
            rejected(client, "object.inspect", dict(handle=local), -32040)
            # Leave an owned tree alive: normal shutdown must reclaim it.
            leaf = result(client, "object.create", **{"class": "Node2D"})["handle"]
            result(client, "object.attach", handle=leaf, parent=foreign)
            assert client.call("server.shutdown")["result"]["stopping"]
            assert client.process.wait(timeout=5) == 0
        finally:
            client.close()
        with websocket_daemon() as (ws_process, ws, _):
            checks["websocket"] = exercise(ws)
            rejected(ws, "object.inspect", dict(handle=foreign), -32040)
            assert ws.call("server.shutdown")["result"]["stopping"]
            assert ws_process.wait(timeout=5) == 0
        assert tcp.call("server.shutdown")["result"]["stopping"]
        assert process.wait(timeout=5) == 0
    shutdown_log = (ARTIFACTS / "objects.stderr.log").read_text(encoding="utf-8")
    assert not any(term in shutdown_log for term in ["ERROR:", "leaked", "still in use"]), shutdown_log
    report = dict(
        status="passed",
        checks=checks,
        additional_checks=[
            "same-process clients share owned handles",
            "foreign-process handles rejected",
            "shutdown with live owned trees emits no errors or object leaks",
        ],
        executable_sha256=hashlib.sha256(
            DEFAULT_BINARY.with_name(DEFAULT_BINARY.name.replace(".console.exe", ".exe")).read_bytes()
        ).hexdigest(),
        scope="Service-owned detached Node/Node2D only; no live scenes, scripts, arbitrary calls or persistence.",
    )
    (ARTIFACTS / "objects-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
