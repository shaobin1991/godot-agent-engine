"""Private editor settings, application saves and caches for one owned engine worker."""

import os
import shutil
import tempfile
from pathlib import Path

from project_files import digest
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
            shutil.copy2(self.source, self.binary)
            if digest(self.binary) != self.source_sha256 or digest(self.source) != self.source_sha256:
                raise RuntimeError("Editor changed while preparing its private worker")
            (self.binary.parent / "_sc_").touch()
            for name in ["user-data", "user-cache", "temp"]:
                (self.root / name).mkdir()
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

    def __exit__(self, *_):
        self.temporary.cleanup()
