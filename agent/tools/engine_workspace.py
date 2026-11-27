"""Private editor settings, application saves and caches for one owned engine worker."""

import os
import tempfile
import time
from pathlib import Path

from editor_docs import native_docs
from project_files import copy_file, digest
from runtime_projects import ROOT


class EngineWorkspace:
    def __init__(self, editor, parent=None):
        self.source = Path(editor).resolve(strict=True)
        if not self.source.is_file() or self.source.name.endswith(".console.exe"):
            raise ValueError("Select the native editor executable, not its console launcher")
        self.source_sha256 = digest(self.source)
        base = ROOT / "artifacts/engine-workers" if parent is None else Path(parent)
        if not base.resolve().is_relative_to((ROOT / "artifacts").resolve()):
            raise ValueError("Engine workspaces must stay inside the owned artifact directory")
        base.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="worker-", dir=base)
        self.root = Path(self.temporary.name).resolve()
        self.binary = self.root / "bin" / self.source.name
        try:
            self.binary.parent.mkdir()
            copy_file(self.source, self.binary)
            if digest(self.binary) != self.source_sha256 or digest(self.source) != self.source_sha256:
                raise RuntimeError("Editor changed while preparing its private worker")
            (self.binary.parent / "_sc_").touch()
            self.docs = self.binary.parent / "editor_data/cache"
            self.editor_docs_seeded = native_docs.seed(self.docs, self.source_sha256)
            for name in ["user-data", "user-cache", "temp"]:
                (self.root / name).mkdir()
            self.probe_project = self.root / "probe"
            self.probe_project.mkdir()
            (self.probe_project / "project.godot").write_text("config_version=5\n", encoding="utf-8")
            self.env = {
                **os.environ,
                "APPDATA": str(self.root / "user-data"),
                "LOCALAPPDATA": str(self.root / "user-cache"),
                "TEMP": str(self.root / "temp"),
                "TMP": str(self.root / "temp"),
                "GODOT_AGENT_OFFSCREEN": "1",
            }
        except BaseException:
            self.temporary.cleanup()
            raise

    def __enter__(self):
        return self

    def remember_editor_docs(self):
        native_docs.remember(self.docs, self.source_sha256)

    def __exit__(self, *_):
        # Windows can retain an exited executable's image mapping briefly.
        for attempt in range(20):
            try:
                self.temporary.cleanup()
                return
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.05)
