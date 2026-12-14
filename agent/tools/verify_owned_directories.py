"""Exercise transient sharing failures without hiding permanent owned-directory leaks."""

import errno
import gc
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from engine_workspace import EngineWorkspace, OwnedTemporaryDirectory, worker_root
from runtime_projects import ARTIFACTS


def sharing_error():
    error = PermissionError(errno.EACCES, "Injected Windows sharing violation")
    error.winerror = 32
    return error


def main():
    directory = OwnedTemporaryDirectory(prefix="cleanup-check-", dir=ARTIFACTS)
    target = Path(directory.name)
    (target / "owned.txt").write_text("owned")
    original = directory._rmtree
    calls = []

    def transient(*args, **kwargs):
        calls.append(1)
        if len(calls) < 10:
            raise sharing_error()
        return original(*args, **kwargs)

    with patch.object(directory, "_rmtree", transient), patch("engine_workspace.time.sleep") as sleep:
        directory.cleanup()
    assert len(calls) == 10 and not target.exists()
    assert sleep.call_count == 9 and all(call.args == (0.25,) for call in sleep.call_args_list)
    retained = OwnedTemporaryDirectory(prefix="cleanup-check-", dir=ARTIFACTS)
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
    with tempfile.TemporaryDirectory() as external:
        base = Path(external).resolve()
        binary = base / "fixture.exe"
        binary.write_bytes(b"Never executed")
        configured = base / "workers"
        with patch.dict("os.environ", {"GODOT_AGENT_WORKER_ROOT": str(configured)}):
            with ThreadPoolExecutor(max_workers=4) as pool:
                assert list(pool.map(lambda _: worker_root(), range(8))) == [configured] * 8
            with EngineWorkspace(binary) as worker:
                assert worker.root.parent == configured
                assert Path(worker.env["TEMP"]).is_relative_to(configured)
                target = worker.root
            assert not target.exists()
            assert [p.name for p in configured.iterdir()] == [".godot-agent-workers-v1"]
            owned = OwnedTemporaryDirectory(prefix="ownership-", dir=configured, worker=True)
            marker = Path(owned.name) / ".owner"
            marker.write_text("foreign", encoding="ascii")
            try:
                owned.cleanup()
            except RuntimeError:
                assert marker.exists()
            else:
                raise AssertionError("Lost ownership accepted")
            marker.write_text(owned.token, encoding="ascii")
            owned.cleanup()
            abandoned = OwnedTemporaryDirectory(prefix="finalizer-", dir=configured, worker=True)
            abandoned_path = Path(abandoned.name)
            del abandoned
            gc.collect()
            assert not abandoned_path.exists()
        unowned = base / "unowned"
        unowned.mkdir()
        (unowned / "keep").touch()
        for invalid in [str(unowned), "relative-workers", ""]:
            with patch.dict("os.environ", {"GODOT_AGENT_WORKER_ROOT": invalid}):
                try:
                    worker_root()
                except ValueError:
                    pass
                else:
                    raise AssertionError("Invalid worker root accepted")
        assert (unowned / "keep").exists()
    print("Owned directory cleanup checks passed")


if __name__ == "__main__":
    main()
