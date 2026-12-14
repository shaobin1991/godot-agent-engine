"""One bounded, process-local image of a project after import and before runtime startup."""

import os
import threading
from pathlib import Path

from worker_control import checkpoint

MAX_BYTES = 64 * 1024 * 1024
MAX_ENTRIES = 8192


def capture(root):
    """Return an immutable copy, or skip caching oversized or non-portable trees."""
    entries = []
    remaining = MAX_BYTES

    def fail(error):
        raise error

    try:
        if root.resolve(strict=True) != root:
            return None
        for folder, directories, files in os.walk(root, onerror=fail):
            for name in directories + files:
                checkpoint()
                path = Path(folder) / name
                if len(entries) >= MAX_ENTRIES or path.resolve(strict=True) != path:
                    return None
                data = None
                if not path.is_dir():
                    size = path.stat().st_size
                    if not path.is_file() or size > remaining:
                        return None
                    with path.open("rb") as stream:
                        data = stream.read(size + 1)
                    if len(data) != size:
                        return None
                    remaining -= len(data)
                    if remaining < 0:
                        return None
                entries.append((path.relative_to(root), data))
    except OSError:
        return None
    return tuple(entries)


class SessionImports:
    def __init__(self):
        self.lock = threading.Lock()
        self.entry = None
        self.closed = False

    def restore(self, key, target):
        with self.lock:
            if self.entry is None or self.entry[0] != key:
                return False
            entries = self.entry[1]
        target.mkdir()
        for relative, data in entries:
            checkpoint()
            path = target / relative
            if data is None:
                path.mkdir()
            else:
                with path.open("xb") as stream:
                    stream.write(data)
        return True

    def remember(self, key, entries):
        with self.lock:
            if not self.closed and entries is not None:
                self.entry = (key, entries, None)

    def checked(self, key, signature):
        with self.lock:
            return self.entry is not None and self.entry[0] == key and self.entry[2] == signature

    def remember_check(self, key, signature):
        with self.lock:
            if self.entry is not None and self.entry[0] == key:
                self.entry = (key, self.entry[1], signature)

    def discard(self, source):
        with self.lock:
            if self.entry and self.entry[0][0] == source:
                self.entry = None

    def close(self):
        with self.lock:
            self.closed = True
            self.entry = None
