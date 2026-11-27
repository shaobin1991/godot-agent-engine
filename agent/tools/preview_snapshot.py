"""Snapshot identity, source freshness and a disposable runtime workspace."""

import json
import shutil
from typing import Any

from paths import PREVIEW_WORKSPACE
from project_files import collect, copy_file, digest  # noqa: F401

RUNTIME = PREVIEW_WORKSPACE / "runtime/project"


def category(name):
    if name.startswith(".godot/imported/"):
        return "imported-resource"
    if name.startswith(".godot/"):
        return "runtime-cache"
    return "source"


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
    if RUNTIME.resolve() != PREVIEW_WORKSPACE.resolve() / "runtime/project":
        raise RuntimeError("Runtime workspace escapes fixed location")
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    for name, h in manifest["runtime_files_sha256"].items():
        target = RUNTIME / name
        if not target.resolve().is_relative_to(RUNTIME.resolve()):
            raise RuntimeError("Invalid manifest resource path")
        target.parent.mkdir(parents=True, exist_ok=True)
        copy_file(stage / name, target)
        if digest(target) != h:
            raise RuntimeError("Runtime workspace copy changed: " + name)
    return RUNTIME
