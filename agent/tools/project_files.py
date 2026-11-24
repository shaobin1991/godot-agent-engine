"""Project source/import-cache hashes shared by isolated editing workflows."""

import hashlib

CACHE_NAMES = {"uid_cache.bin", "global_script_class_cache.cfg", "scene_groups_cache.cfg"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def collect(root, caches=True):
    result = {}
    for path in sorted(root.rglob("*")):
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
    return result
