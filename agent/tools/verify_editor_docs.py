"""Native documentation reuse without sharing editor settings, script docs or application data."""

import json
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from editor_docs import MAX_BYTES, EditorDocs
from engine_workspace import EngineWorkspace
from project_files import digest
from resource_batch import run_engine
from runtime_projects import ARTIFACTS, ROOT
from verification_project import PROJECT, SCENE

EDITOR = ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe"


def bounds(root):
    cache = EditorDocs()
    source = root / "cache-source"
    source.mkdir()
    target = root / "cache-target"
    native = source / "editor_doc_cache-4.7.res"
    original = b"RSCCnative documentation snapshot"
    native.write_bytes(original)
    (source / "editor_script_doc_cache.res").write_bytes(b"project-private")
    (source / "editor_settings-4.7.tres").write_bytes(b"user-private")
    assert not cache.seed(target, "a")
    cache.remember(source, "a")
    native.write_bytes(b"RSCCchanged by the previous worker")
    assert cache.seed(target, "a")
    assert [path.name for path in target.iterdir()] == [native.name]
    assert (target / native.name).read_bytes() == original
    assert not cache.seed(root / "other-version", "b")
    cache.remember(source, "b")
    cache.remember(source, "c")
    assert not cache.seed(root / "evicted", "a")
    invalid = EditorDocs()
    native.write_bytes(b"invalid header")
    invalid.remember(source, "invalid")
    assert not invalid.seed(root / "invalid", "invalid")
    with native.open("wb") as stream:
        stream.truncate(MAX_BYTES + 1)
    invalid.remember(source, "oversized")
    assert not invalid.seed(root / "oversized", "oversized")
    concurrent = EditorDocs()
    first, second = root / "first", root / "second"
    first.mkdir()
    second.mkdir()
    (first / native.name).write_bytes(original)
    (second / native.name).write_bytes(b"RSCCsecond worker bytes")
    reading, release = threading.Event(), threading.Event()
    open_file = Path.open

    def blocked(path, *args, **kwargs):
        if path == second / native.name:
            reading.set()
            assert release.wait(5)
        return open_file(path, *args, **kwargs)

    with patch.object(Path, "open", blocked), ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(concurrent.remember, second, "same-editor")
        try:
            assert reading.wait(5)
            concurrent.remember(first, "same-editor")
        finally:
            release.set()
        pending.result()
    assert concurrent.seed(root / "concurrent", "same-editor")
    assert (root / "concurrent" / native.name).read_bytes() == original


def main():
    artifacts = ARTIFACTS
    source_editor = digest(EDITOR)
    measurements = []
    with tempfile.TemporaryDirectory(prefix="editor-docs-check-", dir=artifacts) as directory:
        root = Path(directory)
        bounds(root)
        native_hash = None
        for index in range(2):
            project = root / f"project-{index}"
            project.mkdir()
            (project / "project.godot").write_text(PROJECT, encoding="utf-8")
            (project / "preview.tscn").write_text(SCENE, encoding="utf-8")
            started = time.perf_counter()
            with EngineWorkspace(EDITOR, parent=root / "workers") as worker:
                assert worker.editor_docs_seeded == bool(index)
                assert not (worker.binary.parent / "editor_data/editor_settings-4.7.tres").exists()
                assert not list((worker.root / "user-data").iterdir())
                if index:
                    files = list(worker.docs.glob("*"))
                    assert len(files) == 1 and digest(files[0]) == native_hash
                    previous_write = files[0].stat().st_mtime_ns
                run_engine(worker, project, "", {}, root / f"import-{index}.log", True)
                measurements.append(dict(seeded=worker.editor_docs_seeded, seconds=time.perf_counter() - started))
                files = list(worker.docs.glob("editor_doc_cache-*.res"))
                assert len(files) == 1
                if index:
                    assert digest(files[0]) == native_hash and files[0].stat().st_mtime_ns == previous_write
                if not index:
                    native_hash = digest(files[0])
                    files[0].write_bytes(b"private worker modification after successful import")
                    (worker.root / "user-data/private-save.flag").write_text("private", encoding="utf-8")
        assert not list((root / "workers").glob("worker-*"))
    assert digest(EDITOR) == source_editor
    print(
        json.dumps(
            dict(
                status="passed",
                measurements=measurements,
                checks=[
                    "native docs are keyed by exact editor hash and bounded to two snapshots",
                    "invalid and oversized captures are ignored",
                    "project script docs and user settings are excluded",
                    "worker mutations do not change the remembered bytes",
                    "fresh private profiles and saves stay isolated",
                    "real editor accepts the seeded native resource and imports successfully",
                    "source editor unchanged and owned workspaces cleaned",
                ],
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
