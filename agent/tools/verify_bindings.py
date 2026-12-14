"""Validate actual generated MethodBind calls and reproducible generation."""

import copy
import hashlib
import json

from runtime_projects import ARTIFACTS
from generate_bindings import MANIFEST, POLICY, policy, prepare, validate_metadata
from stdio_client import StdioClient
from verify_native import DEFAULT_BINARY, ROOT, daemon
from verify_websocket import websocket_daemon


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    checks = []
    prepare(check=True)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert manifest["bindings_ready"] and len(manifest["methods"]) == 10
    with daemon(DEFAULT_BINARY) as (_, tcp, _):
        schema = tcp.call("api.describe")["result"]
        metadata = tcp.call("api.metadata")["result"]
        assert schema == manifest and schema["methods"] == metadata["methods"]
        checks.append("runtime ClassDB signatures and compiled generated API description agree")
        assert tcp.call("godot.class_exists", params={"class": "Node"})["result"] is True
        assert tcp.call("godot.class_exists", params={"class": "NoSuchAgentClass"})["result"] is False
        queries = [
            ("godot.get_parent_class", {"class": "Node2D"}, "CanvasItem"),
            ("godot.can_instantiate", {"class": "Node"}, True),
            ("godot.is_parent_class", {"class": "Node2D", "inherits": "Node"}, True),
            ("godot.class_has_signal", {"class": "Node", "signal": "ready"}, True),
            ("godot.class_has_method", {"class": "Node2D", "method": "get_child"}, True),
            ("godot.class_has_method", {"class": "Node2D", "method": "get_child", "no_inheritance": True}, False),
        ]
        for method, params, expected in queries:
            response = tcp.call(method, params=params)
            assert response["result"] == expected, response
        version = tcp.call("godot.engine_version")["result"]
        assert version["major"] == int(metadata["engine_version"].split(".")[0])
        assert tcp.call("godot.physics_rate")["result"] == 60
        scale = tcp.call("godot.time_scale")["result"]
        assert scale == 1
        assert tcp.call("godot.format_unix_time", params={"unix_time_val": 0})["result"] == "1970-01-01T00:00:00"
        assert (
            tcp.call("godot.format_unix_time", params={"unix_time_val": 0, "use_space": True})["result"]
            == "1970-01-01 00:00:00"
        )
        checks.append(
            "ten real Godot singleton calls, StringName input, structured return and reflected default argument"
        )
        cases = [
            ("godot.class_exists", {}),
            ("godot.class_exists", {"class": None}),
            ("godot.class_exists", {"class": "x" * 4097}),
            ("godot.format_unix_time", {"unix_time_val": True}),
            ("godot.format_unix_time", {"unix_time_val": 0.5}),
            ("godot.format_unix_time", {"unix_time_val": 2**53}),
            ("godot.format_unix_time", {"unix_time_val": "0"}),
            ("godot.format_unix_time", {"unix_time_val": 0, "use_space": 1}),
            ("godot.engine_version", {"singleton": "OS"}),
            ("godot.engine_version", []),
            ("api.metadata", {"class": "OS"}),
        ]
        for method, params in cases:
            assert tcp.call(method, params=params)["error"]["code"] == -32602, (method, params)
        for method in ["godot.execute", "godot.set_time_scale", "godot.instantiate"]:
            assert tcp.call(method)["error"]["code"] == -32601
        assert tcp.call("godot.time_scale")["result"] == scale
        checks.append("missing/extra arguments, wrong types, unsafe integers and non-allowlisted operations rejected")
        with websocket_daemon() as (ws_process, websocket, _):
            stdio = StdioClient("bindings-parity")
            try:
                for method, params in [
                    *((method, params) for method, params, _ in queries),
                    ("api.describe", {}),
                    ("godot.class_exists", {"class": "Node"}),
                    ("godot.engine_version", {}),
                    ("godot.physics_rate", {}),
                    ("godot.time_scale", {}),
                    ("godot.format_unix_time", {"unix_time_val": 0}),
                    ("godot.format_unix_time", {"unix_time_val": False}),
                ]:
                    assert (
                        tcp.call(method, params=params)
                        == stdio.call(method, params=params)
                        == websocket.call(method, params=params)
                    )
                assert stdio.call("server.shutdown")["result"]["stopping"]
                assert stdio.process.wait(timeout=5) == 0
                assert websocket.call("server.shutdown")["result"]["stopping"]
                assert ws_process.wait(timeout=5) == 0
            finally:
                stdio.close()
        checks.append("generated APIs and argument errors agree across TCP, STDIO and WebSocket")

    rules, fingerprint = policy()
    for mutate in [
        lambda m: m.update(policy_sha256="wrong"),
        lambda m: m["methods"][0].update(vararg=True),
        lambda m: m["methods"][0]["arguments"][0].update(type="Object"),
        lambda m: m["methods"][0].update(method="execute"),
        lambda m: next(item for item in m["methods"] if item["rpc"] == "godot.format_unix_time")["arguments"][1].update(default="false"),
    ]:
        changed = copy.deepcopy(manifest)
        mutate(changed)
        try:
            validate_metadata(changed, rules, fingerprint)
        except (AssertionError, ValueError):
            pass
        else:
            raise AssertionError("Unsafe metadata was accepted")
    checks.append(
        "generator rejects policy mismatch, unsupported types, changed targets, varargs and malformed defaults"
    )
    prepare(check=True)
    checks.append("generated C++ and JSON match deterministic generator output")
    actual = DEFAULT_BINARY.with_name(DEFAULT_BINARY.name.replace(".console.exe", ".exe"))
    report = dict(
        status="passed",
        executable_sha256=digest(actual),
        checks=checks,
        inputs_sha256={
            str(path.relative_to(ROOT)): digest(path)
            for path in [POLICY, MANIFEST, ROOT / "tools/generate_bindings.py"]
        },
        generated_methods=[item["rpc"] for item in manifest["methods"]],
        limitation="Generated read-only singleton bindings only; owned object operations are verified separately. No arbitrary reflection or general request tracing.",
    )
    (ARTIFACTS / "bindings-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
