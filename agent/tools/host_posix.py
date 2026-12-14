"""POSIX file leases and private directories; process-tree ownership is a separate contract."""

import fcntl
import os
import shutil
import sys
from pathlib import Path

from worker_control import checkpoint


def process_backend():
    if sys.platform == "linux":
        import owned_process_linux

        return owned_process_linux

    raise NotImplementedError(
        f"Owned process-tree backend is not implemented for {sys.platform}; "
        "worker launch refused before spawning. A process-group-only fallback does not meet the ownership contract."
    )


def lock_file(stream):
    # flock keeps independent opens exclusive, including callers in the same process.
    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def process_options():
    return {}


def native_executable(path):
    return Path(path)


def environment(root):
    home = root / "user-data" if sys.platform == "darwin" else root / "home"
    home.mkdir(exist_ok=True)
    config = root / "user-config"
    config.mkdir(exist_ok=True)
    environment = os.environ.copy()
    if sys.platform == "linux":
        # Never let a worker fall back to the interactive desktop.
        for name in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "WAYLAND_SOCKET"):
            environment.pop(name, None)
        runtime = root / "runtime"
        runtime.mkdir(mode=0o700, exist_ok=True)
        environment["XDG_RUNTIME_DIR"] = str(runtime)
    return {
        **environment,
        "HOME": str(home),
        "XDG_DATA_HOME": str(root / "user-data"),
        "XDG_CACHE_HOME": str(root / "user-cache"),
        "XDG_CONFIG_HOME": str(config),
    }


def copy_file(source, destination):
    with source.open("rb") as reader, destination.open("wb") as writer:
        while chunk := reader.read(1024 * 1024):
            checkpoint()
            writer.write(chunk)
    shutil.copystat(source, destination)
