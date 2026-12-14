"""Linux worker regression checks. Runs without an editor or an interactive display."""

import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from host_platform import worker_environment
from owned_process import OwnedProcess, run

SPAWN = """
import os, pathlib, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
pathlib.Path(sys.argv[1]).write_text(f"{os.getpid()} {child.pid}")
if sys.argv[2] != "exit":
    time.sleep(60)
"""


def display_probe(root):
    env = worker_environment(root)
    script = root / "display-test"
    env["PROBE_READY"] = str(root / "ready")
    env["PEER_READY"] = str(root.parent / ("second" if root.name == "first" else "first") / "ready")
    script.write_text("""#!/bin/sh
echo "$DISPLAY"
touch "$PROBE_READY"
while [ ! -f "$PEER_READY" ]; do sleep 0.05; done
exec glxinfo -B
""")
    script.chmod(0o700)
    result = run([str(script), "--rendering-driver", "opengl3"], env=env, timeout=15)
    assert result.returncode == 0 and b"OpenGL version string" in result.stdout, result.stdout
    return result.stdout.splitlines()[0]


def verify():
    if sys.platform != "linux":
        raise RuntimeError("Run on a Linux host")
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        env = worker_environment(root)
        assert not {"DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET", "XAUTHORITY"} & env.keys()
        echo = run([sys.executable, "-c", "import sys; print(input()); sys.exit(7)"], env=env, input=b"hello\n")
        assert echo.returncode == 7 and echo.stdout == b"hello\n"
        for mode in ("exit", "cancel", "disconnect"):
            status = root / mode
            owner = OwnedProcess([sys.executable, "-c", SPAWN, str(status), mode], env=env,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                deadline = time.monotonic() + 5
                while not status.exists() or not status.stat().st_size:
                    assert time.monotonic() < deadline
                    time.sleep(0.02)
                pids = status.read_text().split()
                assert len(pids) == 2
                if mode == "disconnect":
                    owner.backend.channel.close()
                if mode != "cancel":
                    owner.process.wait(timeout=5)
            finally:
                owner.close()
                owner.close()
            assert all(not Path("/proc", pid).exists() for pid in pids), (mode, pids)
            if mode != "disconnect":
                assert owner.measure()["root_peak_working_set_bytes"] > 0
        try:
            run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=0.2)
        except subprocess.TimeoutExpired:
            pass
        else:
            raise AssertionError("Deadline was ignored")
        if "--rendering" in sys.argv:
            with ThreadPoolExecutor(2) as pool:
                displays = list(pool.map(display_probe, (root / "first", root / "second")))
            assert len(set(displays)) == 2 and all(display.startswith(b":") for display in displays), displays
            print("Virtual OpenGL displays:", displays)
        print("Linux worker exit, detached descendants, cancellation, disconnect and timeout passed")


if __name__ == "__main__":
    verify()
