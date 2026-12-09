"""Select host facilities without importing foreign native APIs into shared workflows."""

import os
import platform
import sys
from pathlib import Path


def backend():
    if sys.platform == "win32":
        import host_windows

        return host_windows
    if sys.platform in {"linux", "darwin"}:
        import host_posix

        return host_posix
    raise NotImplementedError(f"Host facilities are not implemented for {sys.platform}")


def process_backend():
    return backend().process_backend()


def lock_file(stream):
    selected = backend()
    if os.fstat(stream.fileno()).st_size == 0:
        stream.write(b"0")
        stream.flush()
    stream.seek(0)
    selected.lock_file(stream)


def process_options():
    return backend().process_options()


def native_executable(path):
    return backend().native_executable(path)


def copy_file(source, destination):
    backend().copy_file(source, destination)


def engine_binary(role="editor", *, console=False):
    if role not in {"editor", "service"}:
        raise ValueError("Unknown engine binary role")
    host, arch = build_target()
    target, suffix = ("editor", "agent_editor") if role == "editor" else ("template_debug", "agent")
    extension = (".console.exe" if console else ".exe") if host == "windows" else ""
    return Path(__file__).resolve().parents[2] / "bin" / f"godot.{host}.{target}.{arch}.{suffix}{extension}"


def build_target():
    host = {"win32": "windows", "linux": "linuxbsd", "darwin": "macos"}.get(sys.platform)
    if host is None:
        raise NotImplementedError(f"Engine executable layout is not implemented for {sys.platform}")
    machine = platform.machine().lower()
    arch = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}.get(machine)
    if arch is None:
        raise NotImplementedError(f"Engine executable architecture is not implemented for {machine}")
    return host, arch


def worker_environment(root):
    root = Path(root).resolve()
    directories = {
        "user-data": root / "user-data",
        "user-cache": root / "user-cache",
        "temp": root / "temp",
    }
    selected = backend()
    for path in directories.values():
        path.mkdir(parents=True, exist_ok=True)
    env = selected.environment(root)
    env.update(
        TEMP=str(directories["temp"]),
        TMP=str(directories["temp"]),
        TMPDIR=str(directories["temp"]),
        GODOT_AGENT_OFFSCREEN="1",
    )
    return env
