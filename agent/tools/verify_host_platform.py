"""Exercise actual host leases, private directories and shared imports on Windows or POSIX."""

import errno
import importlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from host_platform import engine_binary, lock_file, native_executable, process_options, worker_environment

TOOLS = Path(__file__).resolve().parent
CHILD = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from host_platform import lock_file
with Path(sys.argv[2]).open('a+b') as stream:
    try:
        lock_file(stream)
    except OSError:
        sys.exit(23)
"""


def main():
    with tempfile.TemporaryDirectory(prefix="host-backend-check-") as temporary:
        base = Path(temporary).resolve()
        environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        lease = base / "lease"
        first = lease.open("a+b")
        try:
            lock_file(first)
            with lease.open("a+b") as other:
                for _ in range(3):
                    try:
                        lock_file(other)
                    except OSError as error:
                        assert error.errno in {errno.EACCES, errno.EAGAIN}
                    else:
                        raise AssertionError("Independent same-process open bypassed the lease")
            assert lease.stat().st_size == 1
            result = subprocess.run(
                [sys.executable, "-c", CHILD, str(TOOLS), str(lease)],
                env=environment,
                capture_output=True,
                timeout=15,
                **process_options(),
            )
            assert result.returncode == 23, result.stdout + result.stderr
        finally:
            first.close()
        result = subprocess.run(
            [sys.executable, "-c", CHILD, str(TOOLS), str(lease)],
            env=environment,
            capture_output=True,
            timeout=15,
            **process_options(),
        )
        assert result.returncode == 0, result.stdout + result.stderr
        previous = dict(os.environ)
        private = worker_environment(base / "worker")
        assert dict(os.environ) == previous
        assert private["GODOT_AGENT_OFFSCREEN"] == "1"
        for key in ["TEMP", "TMP", "TMPDIR"]:
            assert Path(private[key]).is_relative_to(base / "worker") and Path(private[key]).is_dir()
        if os.name == "nt":
            assert Path(private["APPDATA"]) == base / "worker/user-data"
            assert engine_binary().name.endswith(".agent_editor.exe")
            assert native_executable(base / "godot.console.exe") == base / "godot.exe"
        else:
            assert Path(private["HOME"]).is_relative_to(base / "worker")
            assert Path(private["XDG_DATA_HOME"]) == base / "worker/user-data"
            assert not engine_binary().name.endswith(".exe")
            assert native_executable(base / "godot.console.exe") == base / "godot.console.exe"
        with patch.dict(os.environ, {"GODOT_AGENT_ARTIFACT_ROOT": str(base / "artifacts")}):
            for name in [
                "owned_process",
                "engine_workspace",
                "resource_batch",
                "resource_transaction",
                "scene_sessions",
                "engine_jobs",
                "resource_batches",
                "prepare_project_preview",
                "stdio_client",
            ]:
                importlib.import_module(name)
            from build_native import native_options
            from owned_process import OwnedProcess, run

            profiles = {
                host: dict(option.split("=", 1) for option in native_options(host, "x86_64"))
                for host in ["windows", "linuxbsd", "macos"]
            }
            assert profiles["windows"]["msvc_version"] == "14.3"
            assert all("msvc_version" not in profiles[host] for host in ["linuxbsd", "macos"])
            assert profiles["linuxbsd"]["x11"] == profiles["linuxbsd"]["wayland"] == "no"
            assert "x11" not in profiles["windows"] and "x11" not in profiles["macos"]
            assert profiles["macos"]["metal"] == "no"

            if sys.platform in {"win32", "linux"}:
                result = run([sys.executable, "-c", "print('OWNED_BACKEND_OK')"], env=private, timeout=15)
                assert result.returncode == 0 and b"OWNED_BACKEND_OK" in result.stdout
            if os.name != "nt":
                assert "owned_process_windows" not in sys.modules and "msvcrt" not in sys.modules
                if sys.platform != "linux":
                    from engine_workspace import EngineWorkspace

                    before = set(base.rglob("*"))
                    with patch("subprocess.Popen", side_effect=AssertionError("Unexpected unowned launch")):
                        try:
                            OwnedProcess([sys.executable, "-c", "pass"])
                        except NotImplementedError as error:
                            assert "not implemented" in str(error)
                        else:
                            raise AssertionError("Missing process-tree ownership was silently replaced")
                        try:
                            EngineWorkspace(base / "missing-editor")
                        except NotImplementedError:
                            assert set(base.rglob("*")) == before
                        else:
                            raise AssertionError("Missing ownership backend allocated a worker workspace")
                from project_files import copy_file

                original, copied = base / "executable", base / "copied"
                original.write_bytes(b"executable fixture")
                original.chmod(0o700)
                copy_file(original, copied)
                assert copied.stat().st_mode & 0o777 == 0o700
    print(
        json.dumps(
            dict(
                status="passed",
                platform=sys.platform,
                checks=[
                    "same-process and cross-process lease exclusion/release",
                    "bounded lease marker",
                    "private environment",
                    "platform executable names",
                    "shared imports",
                    "process ownership boundary",
                ],
            )
        )
    )


if __name__ == "__main__":
    main()
