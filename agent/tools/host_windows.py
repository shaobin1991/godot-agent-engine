"""Windows host facilities; native process APIs load only when a worker is requested."""

import os
import subprocess
from pathlib import Path


def process_backend():
    import owned_process_windows

    return owned_process_windows


def lock_file(stream):
    import msvcrt

    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)


def process_options():
    return {"creationflags": subprocess.CREATE_NO_WINDOW}


def native_executable(path):
    path = Path(path)
    return path.with_name(path.name.replace(".console.exe", ".exe")) if path.name.endswith(".console.exe") else path


def environment(root):
    return {
        **os.environ,
        "APPDATA": str(root / "user-data"),
        "LOCALAPPDATA": str(root / "user-cache"),
    }


def copy_file(source, destination):
    from windows_copy import copy_file as native_copy

    native_copy(source, destination)
