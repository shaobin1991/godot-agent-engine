"""Keep verification worker ownership separate from other local engine clients."""

import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from engine_workspace import EngineWorkspace
from runtime_projects import ROOT

active_parent = None


def worker_parent():
    return active_parent if active_parent is not None else ROOT / "artifacts/engine-workers"


@contextmanager
def isolated_workers():
    global active_parent
    if active_parent is not None:
        raise RuntimeError("Verification worker scopes cannot be nested")
    folder = ROOT / "artifacts/engine-workers" / ("check-" + uuid.uuid4().hex)
    folder.mkdir(parents=True)
    original = EngineWorkspace.__init__

    def initialize(self, editor, parent=None):
        return original(self, editor, folder if parent is None else parent)

    active_parent = folder
    try:
        with patch.object(EngineWorkspace, "__init__", initialize):
            yield folder
    finally:
        active_parent = None
        if any(folder.iterdir()):
            raise RuntimeError("Verification retained owned workers; inspect " + str(folder))
        folder.rmdir()


def verify():
    with tempfile.TemporaryDirectory(prefix="scope-check-", dir=ROOT / "artifacts") as tmp:
        binary = Path(tmp) / "fixture.exe"
        binary.write_bytes(b"Verification input; never executed")
        foreign = ROOT / "artifacts/engine-workers" / ("worker-unrelated-" + uuid.uuid4().hex)
        try:
            with isolated_workers() as folder:
                foreign.mkdir()
                with EngineWorkspace(binary) as worker:
                    assert worker.root.parent == folder and foreign.exists()
                assert not worker.root.exists() and foreign.exists()
            assert not folder.exists() and foreign.exists()
        finally:
            foreign.rmdir()
        try:
            with isolated_workers() as failed:
                retained = failed / "worker-retained"
                retained.mkdir()
        except RuntimeError as error:
            assert "retained owned workers" in str(error) and retained.exists()
            assert active_parent is None
        else:
            raise AssertionError("Owned worker leak was ignored")
        finally:
            retained.rmdir()
            failed.rmdir()
    print("Verification worker scope passed")


if __name__ == "__main__":
    verify()
