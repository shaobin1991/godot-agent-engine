"""Check private file copies, metadata, long Unicode paths, errors and cancellation."""

import os
import stat
import tempfile
from pathlib import Path

from project_files import copy_file, digest
from runtime_projects import ROOT
from worker_control import JobCancelled, current_job


def main():
    with tempfile.TemporaryDirectory(prefix="file-copy-", dir=ROOT / "artifacts") as temporary:
        root = Path(temporary).resolve()
        source, target = root / "source.bin", root / "copy.bin"
        source.write_bytes(bytes(range(256)) * (64 * 1024))
        os.utime(source, ns=(1_600_000_000_000_000_000,) * 2)
        expected = digest(source)
        copy_file(source, target)
        assert digest(target) == expected
        assert target.stat().st_mtime_ns == source.stat().st_mtime_ns
        target.write_bytes(b"private worker change")
        assert digest(source) == expected
        copy_file(source, target)
        assert digest(target) == expected
        empty = root / "empty"
        empty.touch()
        copy_file(empty, target)
        assert target.read_bytes() == b""
        target.write_bytes(b"retain on missing source")
        try:
            copy_file(root / "missing", target)
        except FileNotFoundError:
            pass
        else:
            raise AssertionError("Missing source accepted")
        assert target.read_bytes() == b"retain on missing source"
        long = root / ("a" * 100) / ("b" * 100) / ("c" * 80)
        long.mkdir(parents=True)
        unicode_source = root / "源文件.bin"
        unicode_source.write_bytes(b"Unicode path contents")
        copy_file(unicode_source, long / "副本.bin")
        assert (long / "副本.bin").read_bytes() == unicode_source.read_bytes()
        readonly = root / "readonly.bin"
        unicode_source.chmod(stat.S_IREAD)
        try:
            copy_file(unicode_source, readonly)
            assert readonly.stat().st_mode == unicode_source.stat().st_mode
            assert readonly.read_bytes() == unicode_source.read_bytes()
        finally:
            unicode_source.chmod(stat.S_IREAD | stat.S_IWRITE)
            if readonly.exists():
                readonly.chmod(stat.S_IREAD | stat.S_IWRITE)

        class Cancel:
            def __init__(self, limit):
                self.calls, self.limit = 0, limit

            def check(self):
                self.calls += 1
                if self.calls >= self.limit:
                    raise JobCancelled("Stopped during copy")

        for limit in [1, 3]:
            control = Cancel(limit)
            token = current_job.set(control)
            try:
                try:
                    copy_file(source, target)
                except JobCancelled:
                    pass
                else:
                    raise AssertionError("Canceled copy completed")
            finally:
                current_job.reset(token)
            assert control.calls >= limit and digest(source) == expected
            if os.name == "nt":
                if limit == 1:
                    assert target.read_bytes() == b"retain on missing source"
                else:
                    assert not target.exists(), "Native cancellation retained a partial destination"
        if os.name == "nt":
            try:
                copy_file(source, source)
            except OSError:
                pass
            else:
                raise AssertionError("Same-file copy accepted")
            assert digest(source) == expected
    print("Copy bytes, metadata, independent destinations, long Unicode paths, errors and cancellation passed")


if __name__ == "__main__":
    main()
