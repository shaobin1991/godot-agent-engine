"""Verify retry-copy reuse, cache invalidation and reconstruction of mutated candidates."""

import tempfile
from pathlib import Path

from project_files import collect
from runtime_projects import ROOT
from transaction_candidate import SourceChanged, import_snapshot, synchronize


def main():
    with tempfile.TemporaryDirectory(prefix="candidate-check-", dir=ROOT / "artifacts") as tmp:
        project, candidate = Path(tmp) / "source", Path(tmp) / "candidate"
        project.mkdir()
        (project / "project.godot").write_text("config_version=5\n")
        (project / "large.bin").write_bytes(b"x" * 1024 * 1024)
        (project / "scene.tscn").write_text('[gd_scene format=3]\n[node name="A" type="Node"]\n')
        first = collect(project)
        assert synchronize(project, candidate, first, None)["reused_files"] == 0
        cache = candidate / ".godot/imported/cache.bin"
        cache.parent.mkdir(parents=True)
        cache.write_bytes(b"native import cache")
        index = candidate / ".godot/uid_cache.bin"
        index.write_bytes(b"unverified editor index")
        metadata = candidate / "large.bin.import"
        metadata.write_bytes(b"generated import metadata")
        imported = import_snapshot(candidate, first)
        (candidate / "scene.tscn").write_text("validator output")
        (candidate / "extra.txt").write_text("importer side effect")
        (candidate / ".codex").mkdir()
        (candidate / ".codex/generated.txt").write_text("excluded state must not survive")
        (project / "scene.tscn").write_text('[gd_scene format=3]\n[node name="B" type="Node"]\n')
        second = collect(project)
        reused = synchronize(project, candidate, second, first, imported)
        assert reused["reused_bytes"] >= 1024 * 1024 and reused["import_cache_retained"]
        assert (candidate / "scene.tscn").read_bytes() == (project / "scene.tscn").read_bytes()
        assert not (candidate / "extra.txt").exists() and not (candidate / ".codex").exists()
        assert cache.read_bytes() == b"native import cache"
        assert not index.exists()
        assert reused["generated_import_metadata_reused"] == 1 and metadata.exists()
        cache.write_bytes(b"unexpected validator mutation")
        assert not synchronize(project, candidate, second, second, imported)["import_cache_retained"]
        assert not cache.exists() and not metadata.exists()
        cache.parent.mkdir(parents=True)
        cache.write_bytes(b"native import cache")
        metadata.write_bytes(b"generated import metadata")
        imported = import_snapshot(candidate, second)
        metadata.write_bytes(b"changed metadata")
        assert not synchronize(project, candidate, second, second, imported)["import_cache_retained"]
        assert not metadata.exists()
        (project / "code.gd").write_text("extends Node\n")
        third = collect(project)
        assert not synchronize(project, candidate, third, second)["import_cache_retained"]
        assert not cache.exists()
        (project / "large.bin").unlink()
        (project / "large.bin").mkdir()
        (project / "large.bin/new.txt").write_text("file became a directory")
        fourth = collect(project)
        synchronize(project, candidate, fourth, third)
        assert collect(candidate) == fourth
        stale = dict(fourth)
        (project / "large.bin/new.txt").write_text("external source mutation")
        (candidate / "large.bin/new.txt").unlink()
        try:
            synchronize(project, candidate, stale, fourth)
        except SourceChanged:
            pass
        else:
            raise AssertionError("Changed source was accepted")
    print("Transaction retry candidate checks passed")


if __name__ == "__main__":
    main()
