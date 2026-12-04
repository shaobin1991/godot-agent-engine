"""Persistent renderer for a configured trusted project snapshot."""

import base64
import hashlib
import json
import queue
import subprocess
import threading
import uuid
from contextlib import ExitStack
from pathlib import Path

from engine_workspace import EngineWorkspace
from owned_process import OwnedProcess
from paths import PREVIEW_SCENE, PROJECT_SOURCE, validate_preview
from prepare_project_preview import STAGE, acquire_project
from preview_snapshot import changes, materialize, status
from project_capabilities import require_offscreen
from runtime_projects import ARTIFACTS
from trace_journal import journal
from verify_native import ROOT
from visual_client import VISUAL_BINARY


class ProjectVisualClient:
    def __init__(self):
        self.stack = ExitStack()
        self.lease = acquire_project()
        self.stack.callback(self.lease.close)
        try:
            self._start()
        except BaseException:
            self.stack.close()
            raise

    def _start(self):
        manifest_path = STAGE.parent / "manifest.json"
        if not manifest_path.exists():
            raise RuntimeError(
                "Prepare project snapshot first: python agent/tools/prepare_project_preview.py from the repository root"
            )
        self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (
            Path(self.manifest["source"]).resolve() != PROJECT_SOURCE.resolve()
            or self.manifest.get("default_scene") != PREVIEW_SCENE
        ):
            raise RuntimeError("Preview configuration changed; refresh the snapshot before launching")
        self.workspace = self.stack.enter_context(EngineWorkspace(VISUAL_BINARY))
        require_offscreen(
            self.workspace.binary,
            self.manifest["required_classes"],
            project=self.workspace.probe_project,
            env=self.workspace.env,
        )
        self.runtime = materialize(STAGE, self.manifest)
        self.log_path = ARTIFACTS / "project-worker.stderr.log"
        self.log = self.stack.enter_context(self.log_path.open("wb"))
        self.owner = OwnedProcess(
            [
                str(self.workspace.binary),
                "--path",
                str(self.runtime),
                "--script",
                str(ROOT / "workers/scene_preview.gd"),
                "--rendering-method",
                "gl_compatibility",
                "--rendering-driver",
                "opengl3",
                "--audio-driver",
                "Dummy",
                "--disable-render-loop",
                "--max-fps",
                "60",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.log,
            env=self.workspace.env,
        )
        self.stack.callback(self.owner.close)
        self.process = self.owner.process
        self.worker_id = uuid.uuid4().hex
        self.revision = 0
        self.lines = queue.Queue(maxsize=2)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        while line := self.process.stdout.readline(20 * 1024 * 1024 + 1):
            if len(line) > 20 * 1024 * 1024:
                self.owner.close()
                break
            if line.startswith(b"AGENT_PREVIEW:"):
                try:
                    self.lines.put_nowait(line[len(b"AGENT_PREVIEW:") :])
                except queue.Full:
                    self.owner.close()
                    break
            else:
                if self.log.tell() < 8 * 1024 * 1024:
                    self.log.write(line[:4096])
                    self.log.flush()
        try:
            self.lines.put_nowait(None)
        except queue.Full:
            pass

    def preview(self, scene=PREVIEW_SCENE, width=640, height=360, timeout=30, diagnostic_fail_render=False):
        validate_preview(scene, width, height)
        journal.emit("render")
        self.process.stdin.write(
            (
                json.dumps(
                    dict(
                        width=width,
                        height=height,
                        scene=scene,
                        diagnostic_fail_render=diagnostic_fail_render,
                    )
                )
                + "\n"
            ).encode()
        )
        self.process.stdin.flush()
        try:
            line = self.lines.get(timeout=timeout)
        except queue.Empty as error:
            self.close()
            raise TimeoutError("Project render request timed out; worker closed") from error
        if line is None:
            raise RuntimeError("Project renderer exited; inspect artifacts/project-worker.stderr.log")
        response = json.loads(line)
        if "error" in response:
            raise RuntimeError(response["error"])
        png = base64.b64decode(response.pop("png"), validate=True)
        if not png.startswith(b"\x89PNG\r\n\x1a\n") or hashlib.sha256(png).hexdigest() != response["png_sha256"]:
            raise RuntimeError("Invalid project PNG or engine/client digest mismatch")
        if any(
            response[key] != expected
            for key, expected in dict(scene=scene, width=width, height=height, revision=self.revision + 1).items()
        ):
            raise RuntimeError("Project response does not match requested scene/revision")
        if "ERROR:" in self.log_path.read_text(encoding="utf-8", errors="replace"):
            raise RuntimeError("Project renderer logged errors; inspect artifacts/project-worker.stderr.log")
        self.revision = response["revision"]
        runtime_changes = changes(self.runtime, self.manifest["runtime_files_sha256"])
        if any(item["category"] != "runtime-cache" for item in runtime_changes):
            raise RuntimeError("Runtime project content changed: " + json.dumps(runtime_changes))
        response.update(
            worker_id=self.worker_id,
            project_snapshot_sha256=self.manifest["content_sha256"],
            preview_status=status(STAGE, self.manifest),
            runtime_cache_changes=runtime_changes,
        )
        return response, png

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
