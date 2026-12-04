"""Private editor settings, application saves and caches for one owned engine worker."""

import os
import tempfile
import time
import uuid
import weakref
from pathlib import Path

from editor_docs import native_docs
from project_files import copy_file, digest
from runtime_projects import ARTIFACTS


def worker_root():
    configured = os.environ.get("GODOT_AGENT_WORKER_ROOT")
    if configured is None:
        return (ARTIFACTS / "engine-workers").resolve()
    base = Path(configured)
    if not configured.strip() or not base.is_absolute() or base.resolve() != base:
        raise ValueError("GODOT_AGENT_WORKER_ROOT must be an absolute path without redirects")
    base.mkdir(parents=True, exist_ok=True)
    marker = base / ".godot-agent-workers-v1"
    if not marker.exists():
        if any(base.iterdir()) and not marker.exists():
            raise ValueError("External worker root must be empty or already owned")
        marker.mkdir(exist_ok=True)
    if marker.resolve() != marker or not marker.is_dir():
        raise ValueError("External worker root ownership is invalid")
    return base


class OwnedTemporaryDirectory(tempfile.TemporaryDirectory[str]):
    def __init__(self, *, prefix, dir, worker=False):
        base = Path(dir).resolve()
        self.boundary = worker_root() if worker and "GODOT_AGENT_WORKER_ROOT" in os.environ else ARTIFACTS.resolve()
        if Path(dir).absolute() != base or not base.is_relative_to(self.boundary):
            raise ValueError("Owned temporary directories must stay inside artifacts")
        super().__init__(prefix=prefix, dir=base)
        self.token = uuid.uuid4().hex if worker else None
        if self.token is not None:
            (Path(self.name) / ".owner").write_text(self.token, encoding="ascii")
            self._finalizer.detach()
            self._finalizer = weakref.finalize(self, self._guarded_cleanup, self.name, self.boundary, self.token)

    @staticmethod
    def _guarded_cleanup(name, boundary, token):
        target = Path(name)
        if not target.exists():
            return
        marker = target / ".owner"
        if (
            target.resolve() != target
            or not target.is_relative_to(boundary)
            or target == boundary
            or marker.resolve() != marker
            or marker.read_text(encoding="ascii") != token
        ):
            raise RuntimeError("Owned temporary directory was redirected or lost ownership")
        OwnedTemporaryDirectory._rmtree(name, ignore_errors=False)

    def cleanup(self):
        target = Path(self.name)
        if target.resolve() != target or not target.is_relative_to(self.boundary):
            raise RuntimeError("Owned temporary directory was redirected")
        marker = target / ".owner"
        if (
            self.token is not None
            and target.exists()
            and (marker.resolve() != marker or marker.read_text(encoding="ascii") != self.token)
        ):
            raise RuntimeError("Owned temporary directory lost ownership")
        # Windows may briefly retain image/directory mappings after all owned processes have exited.
        for attempt in range(20):
            try:
                super().cleanup()
                return
            except OSError as error:
                if getattr(error, "winerror", None) not in {5, 32, 145}:
                    raise
                if attempt == 19:
                    raise
                time.sleep(0.05)


class EngineWorkspace:
    def __init__(self, editor, parent=None):
        self.source = Path(editor).resolve(strict=True)
        if not self.source.is_file() or self.source.name.endswith(".console.exe"):
            raise ValueError("Select the native editor executable, not its console launcher")
        self.source_sha256 = digest(self.source)
        boundary = worker_root()
        base = boundary if parent is None else Path(parent)
        allowed = boundary if "GODOT_AGENT_WORKER_ROOT" in os.environ else ARTIFACTS.resolve()
        if base.absolute() != base.resolve() or not base.resolve().is_relative_to(allowed):
            raise ValueError("Engine workspaces must stay inside the owned artifact directory")
        base.mkdir(parents=True, exist_ok=True)
        self.temporary = OwnedTemporaryDirectory(prefix="worker-", dir=base, worker=True)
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
        self.temporary.cleanup()
