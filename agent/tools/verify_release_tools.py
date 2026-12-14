"""Verify client configuration round trips, example preservation and support-bundle privacy."""

import json
import tempfile
import tomllib
import zipfile
from pathlib import Path

from client_config import codex_config
from collect_diagnostics import collect, LOG_LIMIT
from prepare_client_example import prepare
from runtime_projects import ARTIFACTS
from verify_release import CHECKS, passed_prefix, release_ready


def main():
    fingerprint = {"binary": "expected"}
    rows = [dict(name=name, status="passed", exit_code=0) for name in CHECKS]
    report = dict(status="passed", inputs_sha256=fingerprint, checks=rows)
    assert release_ready(report, fingerprint)
    assert not release_ready(report, {"binary": "stale"})
    for invalid in [[], rows[:-1], rows[::-1], rows + rows[:1], [rows[0]] + rows,
                    [dict(rows[0], exit_code=1)] + rows[1:]]:
        assert not release_ready(dict(report, checks=invalid), fingerprint)
    assert passed_prefix(dict(report, checks=rows[:1] + rows[2:]), fingerprint) == rows[:1]
    config = {"mcpServers": {"godot-agent": {
        "command": "C:/Tools With Space/node.exe", "args": ["D:/Game Engine/测试/📁/index.js"],
        "env": {"GODOT_PATH": "D:/Engine With Space/editor.exe", "GODOT_AGENT_ROOT": "D:/Engine With Space"}
    }}}
    parsed = tomllib.loads(codex_config(config))["mcp_servers"]
    for name, server in config["mcpServers"].items():
        assert parsed[name]["command"] == server["command"] and parsed[name]["args"] == server["args"]
        assert parsed[name].get("env", {}) == server.get("env", {})
        assert parsed[name]["default_tools_approval_mode"] == "prompt"
    with tempfile.TemporaryDirectory(prefix="release-tools-", dir=ARTIFACTS) as temporary:
        root = Path(temporary).resolve()
        example = prepare(root / "example with spaces")
        (example / "example.gd").write_text("user-edited", encoding="utf-8")
        assert prepare(example) == example
        assert (example / "example.gd").read_text() == "user-edited"
        unowned = root / "unowned"
        unowned.mkdir()
        (unowned / "keep.txt").write_text("keep")
        try:
            prepare(unowned)
        except ValueError:
            pass
        else:
            raise AssertionError("Unowned directory was accepted")
        assert (unowned / "keep.txt").read_text() == "keep"
        installation = root / "installation"
        (installation / "agent/release").mkdir(parents=True)
        (installation / "agent/release/version.json").write_text('{"version":"0.1.0"}')
        credential = "pvt_9c7R2t"
        (installation / "agent/local.json").write_text(json.dumps(dict(api_key=credential)))
        artifacts = root / "artifacts"
        logs = artifacts / "scene-sessions/session"
        logs.mkdir(parents=True)
        (logs / "runtime.log").write_text("old content\n" * 20000 +
            f'Authorization: Bearer {credential}\napi_key={credential}\ntoken={credential}\nhttps://example.test?token={credential}\n'
            'C:\\Users\\PrivateName\\Project\\main.gd\n', encoding="utf-8")
        (logs / "secret-source.gd").write_text("PRIVATE_SOURCE")
        (logs / "backup.res").write_bytes(b"PRIVATE_BACKUP")
        reports = artifacts / "release"
        reports.mkdir()
        (reports / "smoke.json").write_text(json.dumps(dict(status="failed", error=credential, checks=[])))
        default = collect(root / "default.zip", installation=installation, artifacts=artifacts)
        with zipfile.ZipFile(default) as z:
            assert z.namelist() == ["summary.json", "logs.json"]
            data = b"".join(z.read(n) for n in z.namelist())
            assert credential.encode() not in data and b"PrivateName" not in data
            assert json.loads(z.read("summary.json"))["reports"]["release/smoke.json"]["status"] == "failed"
        optional = collect(root / "logs.zip", include_logs=True, installation=installation, artifacts=artifacts)
        with zipfile.ZipFile(optional) as z:
            data = b"".join(z.read(n) for n in z.namelist())
            assert all(secret not in data for secret in (credential.encode(), b"PRIVATE_SOURCE", b"PRIVATE_BACKUP", b"PrivateName"))
            assert b"REDACTED_SENSITIVE_LINE" in data
            assert json.loads(z.read("logs.json"))[0]["truncated"]
            assert len(z.read("logs/01.log")) <= LOG_LIMIT + 1024
        original = optional.read_bytes()
        try:
            collect(optional, installation=installation, artifacts=artifacts)
        except FileExistsError:
            pass
        else:
            raise AssertionError("Existing support archive was overwritten")
        assert optional.read_bytes() == original
        for number in range(12):
            folder = artifacts / "scene-sessions" / str(number)
            folder.mkdir()
            (folder / "runtime.log").write_text("bounded log")
        with zipfile.ZipFile(collect(root / "bounded.zip", include_logs=True, installation=installation, artifacts=artifacts)) as z:
            assert len(json.loads(z.read("logs.json"))) == 8
    print(json.dumps(dict(status="passed", checks=["complete ordered gates with matching inputs", "Codex TOML Unicode/path/env round trip with approval prompts",
        "preserve authored example; refuse unowned folders", "default excludes logs/config/source/backups",
        "optional log redaction and size/count bounds", "existing archive cannot be overwritten"])))


if __name__ == "__main__":
    main()
