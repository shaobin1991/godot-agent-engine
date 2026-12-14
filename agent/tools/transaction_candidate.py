"""Resynchronize one transaction's private candidate without trusting previous validation."""

import os
import shutil
from pathlib import Path

from project_files import collect, copy_file, digest
from worker_control import checkpoint


class SourceChanged(RuntimeError):
    pass


def synchronize(project, candidate, files, previous, imports=None):
    candidate.mkdir(parents=True, exist_ok=True)
    root = candidate.resolve()
    if root != candidate:
        raise RuntimeError("Candidate directory must not be redirected")
    changed = set(files) | set(previous or {})
    changed = [name for name in changed if files.get(name) != (previous or {}).get(name)]
    keep_imports = previous is not None and all(name.endswith((".tscn", ".tres", ".res")) for name in changed)
    imports = {} if imports is None else imports
    if keep_imports and "payloads" in imports:
        keep_imports = collect(candidate, imported_only=True) == imports["payloads"]
        if keep_imports:
            keep_imports = all(
                digest(candidate / name) == entry["sha256"] for name, entry in imports.get("metadata", {}).items()
            )
    cache = candidate / ".godot"
    if not keep_imports and cache.exists():
        if cache.resolve() != cache or cache.parent != root:
            raise RuntimeError("Candidate import cache escaped its owned directory")
        shutil.rmtree(cache)
    # Importers and validators may write source files; only verified input bytes are reusable.
    retained_metadata = 0
    for directory, directories, names in os.walk(candidate, topdown=False):
        checkpoint()
        folder = Path(directory)
        for name in directories + names:
            path = folder / name
            if path.resolve() != path:
                raise RuntimeError("Candidate contains redirected paths")
        for name in names:
            path = folder / name
            relative = path.relative_to(candidate).as_posix()
            if keep_imports and relative.startswith(".godot/imported/"):
                continue
            metadata = imports.get("metadata", {}).get(relative)
            if keep_imports and metadata and files.get(metadata["source"]) == metadata["source_sha256"]:
                retained_metadata += 1
                continue
            if relative not in files:
                path.unlink()
        for name in directories:
            path = folder / name
            if not any(path.iterdir()):
                path.rmdir()
    copied = reused = copied_bytes = reused_bytes = 0
    for name, expected in files.items():
        checkpoint()
        source, target = project / name, candidate / name
        if source.resolve() != source or target.resolve() != target:
            raise ValueError("Project resources must not contain redirects or links")
        if target.is_file() and digest(target) == expected:
            reused += 1
            reused_bytes += target.stat().st_size
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        copy_file(source, target)
        if digest(target) != expected:
            raise SourceChanged("Project changed while synchronizing its candidate")
        copied += 1
        copied_bytes += target.stat().st_size
    return dict(
        copied_files=copied,
        reused_files=reused,
        copied_bytes=copied_bytes,
        reused_bytes=reused_bytes,
        import_cache_retained=keep_imports,
        generated_import_metadata_reused=retained_metadata,
    )


def import_snapshot(candidate, files):
    metadata = {}
    for name, source_hash in files.items():
        if name.startswith(".godot/"):
            continue
        for suffix in [".import", ".uid"]:
            relative = name + suffix
            path = candidate / relative
            if relative not in files and path.is_file():
                if path.resolve() != path:
                    raise RuntimeError("Generated import metadata is redirected")
                metadata[relative] = dict(source=name, source_sha256=source_hash, sha256=digest(path))
    return dict(payloads=collect(candidate, imported_only=True), metadata=metadata)
