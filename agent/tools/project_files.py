"""Project source/import-cache hashes shared by isolated editing workflows."""

import hashlib
import shutil

from worker_control import checkpoint

CACHE_NAMES = {"uid_cache.bin", "global_script_class_cache.cfg", "scene_groups_cache.cfg"}


def copy_file(source, destination):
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


def collect(root, caches=True):
    result = {}
    for path in root.rglob("*"):
        checkpoint()
        relative = path.relative_to(root)
        if any((part in {".git", ".codex", "__pycache__"} for part in relative.parts)):
            continue
        if relative.parts[0] == ".godot" and (
            not caches or len(relative.parts) < 2 or relative.parts[1] not in CACHE_NAMES | {"imported"}
        ):
            continue
        if path.is_file():
            if not path.resolve().is_relative_to(root.resolve()):
                raise RuntimeError("Snapshot file escapes project root: " + str(path))
            result[relative.as_posix()] = digest(path)
    return dict(sorted(result.items()))
