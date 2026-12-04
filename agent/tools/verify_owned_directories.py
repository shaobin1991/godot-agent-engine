"""Exercise transient sharing failures without hiding permanent owned-directory leaks."""

import errno
import tempfile
from pathlib import Path
from unittest.mock import patch

from engine_workspace import OwnedTemporaryDirectory
from runtime_projects import ROOT


def sharing_error():
    error = PermissionError(errno.EACCES, "Injected Windows sharing violation")
    error.winerror = 32
    return error


def main():
    directory = OwnedTemporaryDirectory(prefix="cleanup-check-", dir=ROOT / "artifacts")
    target = Path(directory.name)
    (target / "owned.txt").write_text("owned")
    original = directory._rmtree
    calls = []

    def transient(*args, **kwargs):
        calls.append(1)
        if len(calls) < 3:
            raise sharing_error()
        return original(*args, **kwargs)

    with patch.object(directory, "_rmtree", transient), patch("engine_workspace.time.sleep"):
        directory.cleanup()
    assert len(calls) == 3 and not target.exists()
    retained = OwnedTemporaryDirectory(prefix="cleanup-check-", dir=ROOT / "artifacts")
    try:
        with (
            patch.object(retained, "_rmtree", side_effect=sharing_error()) as remove,
            patch("engine_workspace.time.sleep"),
        ):
            try:
                retained.cleanup()
            except PermissionError:
                assert remove.call_count == 20 and Path(retained.name).exists()
            else:
                raise AssertionError("Persistent cleanup failure was hidden")
        with patch.object(retained, "_rmtree", side_effect=OSError(errno.EIO, "Unrelated failure")) as remove:
            try:
                retained.cleanup()
            except OSError:
                assert remove.call_count == 1
            else:
                raise AssertionError("Unrelated cleanup failure was hidden")
    finally:
        retained.cleanup()
    with tempfile.TemporaryDirectory() as external:
        try:
            OwnedTemporaryDirectory(prefix="rejected-", dir=external)
        except ValueError:
            assert not list(Path(external).iterdir())
        else:
            raise AssertionError("External directory was accepted")
    print("Owned directory cleanup checks passed")


if __name__ == "__main__":
    main()
