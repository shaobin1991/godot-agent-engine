"""Project source/import-cache hashes shared by isolated editing workflows."""

import hashlib
import os
import shutil
from pathlib import Path

from worker_control import checkpoint

CACHE_NAMES = {"uid_cache.bin", "global_script_class_cache.cfg", "scene_groups_cache.cfg"}


def copy_file(source, destination):
    if os.name == "nt":
        from windows_copy import copy_file as native_copy

        native_copy(source, destination)
        return
    with source.open("rb") as reader, destination.open("wb") as writer:
        while chunk := reader.read(1024 * 1024):
            checkpoint()
            writer.write(chunk)
    shutil.copystat(source, destination)


def digest(path):
    if not path.is_file():
        return None
    value = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            checkpoint()
            value.update(chunk)
    return value.hexdigest()


def collect(root, caches=True, *, imported_only=False):
    result = {}
    resolved_root = root.resolve()
    for directory, directories, filenames in os.walk(root):
        checkpoint()
        parent = Path(directory).relative_to(root)
        directories[:] = [
            name
            for name in directories
            if name not in {".git", ".codex", "__pycache__"}
            and not (imported_only and not parent.parts and name != ".godot")
            and not (imported_only and parent.parts == (".godot",) and name != "imported")
            and not (not parent.parts and name == ".godot" and not caches)
            and not (parent.parts == (".godot",) and name not in CACHE_NAMES | {"imported"})
        ]
        for name in filenames:
            checkpoint()
            relative = parent / name
            if imported_only and relative.parts[:2] != (".godot", "imported"):
                continue
            if name in {".git", ".codex", "__pycache__"}:
                continue
            if relative.parts[0] == ".godot" and (
                not caches or len(relative.parts) < 2 or relative.parts[1] not in CACHE_NAMES | {"imported"}
            ):
                continue
            path = root / relative
            if path.is_file():
                if not path.resolve().is_relative_to(resolved_root):
                    raise RuntimeError("Snapshot file escapes project root: " + str(path))
                result[relative.as_posix()] = digest(path)
    return dict(sorted(result.items()))
