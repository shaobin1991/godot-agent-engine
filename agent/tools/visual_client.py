"""Own a persistent graphical preview worker; PNG travels through pipes, not files."""

import base64
import hashlib
import json
import os
import queue
import subprocess
import threading
import uuid

from paths import ENGINE_ROOT, VISUAL_PROJECT, ensure_visual_cache
from verify_native import ROOT

VISUAL_BINARY = ENGINE_ROOT / "bin/godot.windows.editor.x86_64.agent_editor.exe"


class VisualClient:
    def __init__(self):
        if not VISUAL_BINARY.exists():
            raise RuntimeError(
                "Build the full Agent editor first: python agent/tools/build_editor.py from the repository root"
            )
        from project_capabilities import require_offscreen

        require_offscreen(VISUAL_BINARY)
        ensure_visual_cache()
        self.log = (ROOT / "artifacts/visual-worker.stderr.log").open("wb")
        self.process = subprocess.Popen(
            [
                str(VISUAL_BINARY),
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
            creationflags=subprocess.CREATE_NO_WINDOW,
            env={**os.environ, "GODOT_AGENT_OFFSCREEN": "1"},
        )
        self.lines = queue.Queue()
        self.worker_id = uuid.uuid4().hex
        self.revision = 0
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        for line in self.process.stdout:
            if line.startswith(b"{"):
                self.lines.put(line)
            else:
                self.log.write(line)
        self.lines.put(None)

    def preview(self, title, value):
        self.process.stdin.write((json.dumps(dict(title=title, value=value)) + "\n").encode())
        self.process.stdin.flush()
        line = self.lines.get(timeout=30)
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
        try:
            if self.process.poll() is None:
                self.process.stdin.write(b'{"shutdown":true}\n')
                self.process.stdin.flush()
                self.process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait(timeout=5)
            self.process.stdin.close()
            self.reader.join(timeout=5)
            self.process.stdout.close()
            self.log.close()
