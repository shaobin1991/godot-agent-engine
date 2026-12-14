"""Exercise stable-editor import completion, no-change exit and invalid resources."""

import binascii
import hashlib
import json
import struct
import tempfile
import time
import zlib
from pathlib import Path

from runtime_projects import ARTIFACTS
from engine_workspace import EngineWorkspace
from owned_process import run as run_owned
from paths import ROOT
from prepare_project_preview import EDITOR


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", binascii.crc32(kind + data) & 0xFFFFFFFF)


def run(project, name):
    log = ARTIFACTS / f"import-{name}.log"
    started = time.monotonic()
    with EngineWorkspace(EDITOR) as worker:
        result = run_owned(
            [str(worker.binary), "--headless", "--editor", "--path", str(project), "--import"],
            timeout=120,
            env=worker.env,
        )
    log.write_bytes(result.stdout)
    text = log.read_text(encoding="utf-8", errors="replace")
    return dict(
        case=name,
        exit_code=result.returncode,
        errors="ERROR:" in text,
        scan_aborted="Scan thread aborted" in text,
        elapsed_ms=round((time.monotonic() - started) * 1000, 3),
        log_sha256=hashlib.sha256(log.read_bytes()).hexdigest(),
    )


def main():
    (ARTIFACTS).mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ARTIFACTS, prefix="import-check-") as folder:
        project = Path(folder)
        (project / "project.godot").write_text(
            'config_version=5\n[application]\nconfig/name="Agent Import Check"\n'
            '[physics]\n2d/physics_engine="Dummy"\n3d/physics_engine="Dummy"\n',
            encoding="utf-8",
        )
        png = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff"))
            + chunk(b"IEND", b"")
        )
        (project / "probe.png").write_bytes(png)
        checks = []
        texture_hashes = None
        for name in ["first", "unchanged"]:
            result = run(project, name)
            assert result["exit_code"] == 0 and not result["errors"] and not result["scan_aborted"], result
            textures = {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (project / ".godot/imported").glob("*.ctex")
            }
            assert textures, "Import completed without producing texture resources"
            if texture_hashes is not None:
                assert textures == texture_hashes, "No-change import altered the texture output"
            texture_hashes = textures
            checks.append(result)
        (project / "invalid.png").write_bytes(b"invalid PNG fixture")
        invalid = run(project, "invalid-resource")
        assert invalid["exit_code"] != 0 or invalid["errors"], "Invalid resources were silently accepted"
        checks.append(invalid)
    report = dict(
        status="passed",
        checks=checks,
        executable_sha256=hashlib.sha256(EDITOR.read_bytes()).hexdigest(),
        scope="Official --import on an isolated project with a fresh private editor profile per invocation, matching production workers; no shared-profile or large-project guarantee",
    )
    (ARTIFACTS / "import-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
