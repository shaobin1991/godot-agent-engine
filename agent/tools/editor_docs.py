"""Bounded native editor documentation snapshots; project and user caches stay private."""

import hashlib
import re
import threading
from collections import OrderedDict

MAX_BYTES = 16 * 1024 * 1024


class EditorDocs:
    def __init__(self):
        self.lock = threading.Lock()
        self.entries = OrderedDict()

    def seed(self, folder, editor_sha256):
        with self.lock:
            entry = self.entries.get(editor_sha256)
            if entry is None:
                return False
            self.entries.move_to_end(editor_sha256)
        name, data, expected = entry
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / name
        target.write_bytes(data)
        if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
            raise RuntimeError("Native documentation cache copy changed")
        return True

    def remember(self, folder, editor_sha256):
        with self.lock:
            if editor_sha256 in self.entries:
                return
        # EditorHelp saves native docs before loading project script docs; extension docs are excluded.
        paths = [
            path
            for path in folder.glob("editor_doc_cache-*.res")
            if re.fullmatch(r"editor_doc_cache-\d+\.\d+\.res", path.name)
        ]
        if len(paths) != 1:
            return
        path = paths[0]
        try:
            if path.resolve() != path or not path.is_file() or path.stat().st_size > MAX_BYTES:
                return
            with path.open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
        except OSError:
            return
        if not 4 < len(data) <= MAX_BYTES or data[:4] not in {b"RSCC", b"RSRC"}:
            return
        with self.lock:
            if editor_sha256 in self.entries:
                return
            self.entries[editor_sha256] = (path.name, data, hashlib.sha256(data).hexdigest())
            self.entries.move_to_end(editor_sha256)
            while len(self.entries) > 2:
                self.entries.popitem(last=False)


native_docs = EditorDocs()
