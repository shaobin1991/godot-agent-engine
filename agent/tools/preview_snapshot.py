"""Snapshot identity, source freshness and a disposable runtime workspace."""

import hashlib
import json
import shutil
from typing import Any

from verify_native import ROOT

RUNTIME = ROOT / "artifacts/project-preview/runtime/project"
CACHE_NAMES = {"uid_cache.bin", "global_script_class_cache.cfg", "scene_groups_cache.cfg"}


def category(name):
    if name.startswith(".godot/imported/"):
        return "imported-resource"
    if name.startswith(".godot/"):
        return "runtime-cache"
    return "source"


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


def changes(root, expected, caches=True):
    expected = {n: h for n, h in expected.items() if caches or not n.startswith(".godot/")}
    current = collect(root, caches)
    return [
        dict(path=n, category=category(n), expected_sha256=expected.get(n), actual_sha256=current.get(n))
        for n in sorted(expected.keys() | current.keys())
        if expected.get(n) != current.get(n)
    ]


def validate(stage, manifest):
    changed = changes(stage, manifest["runtime_files_sha256"])
    if changed:
        raise RuntimeError(
            "Published snapshot changed; refresh before launch: " + json.dumps(changed, ensure_ascii=False)
        )


def status(stage, manifest) -> dict[str, Any]:
    from pathlib import Path

    source = Path(manifest["source"])
    available = (source / "project.godot").is_file()
    try:
        source_changes = changes(source, manifest["files_sha256"], False) if available else []
    except (OSError, RuntimeError) as error:
        return dict(
            project_snapshot_sha256=manifest["content_sha256"],
            source_freshness="unavailable",
            source_error=str(error),
            source_changes=[],
            snapshot_changes=changes(stage, manifest["runtime_files_sha256"]),
        )
    return dict(
        project_snapshot_sha256=manifest["content_sha256"],
        import_verified=bool(manifest.get("import_editor_sha256")),
        source_freshness="unavailable" if not available else "stale" if source_changes else "fresh",
        source_changes=source_changes,
        snapshot_changes=changes(stage, manifest["runtime_files_sha256"]),
    )


def materialize(stage, manifest):
    validate(stage, manifest)
    if RUNTIME.resolve() != ROOT.resolve() / "artifacts/project-preview/runtime/project":
        raise RuntimeError("Runtime workspace escapes fixed location")
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    for name, h in manifest["runtime_files_sha256"].items():
        target = RUNTIME / name
        if not target.resolve().is_relative_to(RUNTIME.resolve()):
            raise RuntimeError("Invalid manifest resource path")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(stage / name, target)
        if digest(target) != h:
            raise RuntimeError("Runtime workspace copy changed: " + name)
    return RUNTIME
