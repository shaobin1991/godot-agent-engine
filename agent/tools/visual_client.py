"""Own a persistent graphical preview worker; PNG travels through pipes, not files."""

import base64
import hashlib
import json
import queue
import subprocess
import threading
import uuid
from contextlib import ExitStack

from engine_workspace import EngineWorkspace
from owned_process import OwnedProcess
from paths import ENGINE_ROOT, VISUAL_PROJECT, ensure_visual_cache
from runtime_projects import ARTIFACTS
from verify_native import ROOT

VISUAL_BINARY = ENGINE_ROOT / "bin/godot.windows.editor.x86_64.agent_editor.exe"


class VisualClient:
    def __init__(self):
        self.stack = ExitStack()
        try:
            self._start()
        except BaseException:
            self.stack.close()
            raise

    def _start(self):
        if not VISUAL_BINARY.exists():
            raise RuntimeError(
                "Build the full Agent editor first: python agent/tools/build_editor.py from the repository root"
            )
        from project_capabilities import require_offscreen

        self.workspace = self.stack.enter_context(EngineWorkspace(VISUAL_BINARY))
        require_offscreen(self.workspace.binary, project=self.workspace.probe_project, env=self.workspace.env)
        ensure_visual_cache()
        self.log = self.stack.enter_context((ARTIFACTS / "visual-worker.stderr.log").open("wb"))
        self.owner = OwnedProcess(
            [
                str(self.workspace.binary),
                "--path",
                str(VISUAL_PROJECT),
                "--script",
                str(ROOT / "workers/preview.gd"),
                "--rendering-method",
                "gl_compatibility",
                "--rendering-driver",
                "opengl3",
                "--disable-render-loop",
                "--max-fps",
                "60",
                "--audio-driver",
                "Dummy",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.log,
            env=self.workspace.env,
        )
        self.stack.callback(self.owner.close)
        self.process = self.owner.process
        self.lines = queue.Queue(maxsize=2)
        self.worker_id = uuid.uuid4().hex
        self.revision = 0
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        while line := self.process.stdout.readline(20 * 1024 * 1024 + 1):
            if len(line) > 20 * 1024 * 1024:
                self.owner.close()
                break
            if line.startswith(b"{"):
                try:
                    self.lines.put_nowait(line)
                except queue.Full:
                    self.owner.close()
                    break
            else:
                if self.log.tell() < 8 * 1024 * 1024:
                    self.log.write(line[:4096])
        try:
            self.lines.put_nowait(None)
        except queue.Full:
            pass

    def preview(self, title, value):
        self.process.stdin.write((json.dumps(dict(title=title, value=value)) + "\n").encode())
        self.process.stdin.flush()
        try:
            line = self.lines.get(timeout=30)
        except queue.Empty as error:
            self.close()
            raise TimeoutError("UI render request timed out; worker closed") from error
        if line is None:
            raise RuntimeError("Preview worker exited; inspect artifacts/visual-worker.stderr.log")
        result = json.loads(line)
        if "error" in result:
            raise RuntimeError(result["error"])
        if result.get("title") != title or result.get("value") != value or result.get("revision") != self.revision + 1:
            raise RuntimeError("Preview response does not match the requested UI state")
        self.revision = result["revision"]
        result["worker_id"] = self.worker_id
        png = base64.b64decode(result.pop("png"), validate=True)
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError("Invalid PNG from renderer")
        if hashlib.sha256(png).hexdigest() != result.get("png_sha256"):
            raise RuntimeError("PNG differs from the image encoded by the engine")
        return result, png

    def close(self):
        if getattr(self, "closed", False):
            return
        self.closed = True
        try:
            if self.process.poll() is None:
                self.process.stdin.write(b'{"shutdown":true}\n')
                self.process.stdin.flush()
                self.process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            self.owner.close()
            self.process.stdin.close()
            self.reader.join(timeout=5)
            self.process.stdout.close()
            self.stack.close()
