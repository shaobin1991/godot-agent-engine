"""Own isolated real-scene workers and their project, process and handle lifetimes."""

import base64
import hashlib
import json
import threading
import uuid
from contextlib import ExitStack
from pathlib import Path

from engine_workspace import EngineWorkspace, OwnedTemporaryDirectory
from paths import validate_preview
from project_capabilities import require, require_offscreen
from project_files import collect, copy_file, digest
from resource_batch import project_lease, require_recovered, run_engine
from rpc_process import RPCProcess
from runtime_projects import ARTIFACTS, ROOT
from trace_journal import journal
from worker_control import JobCancelled, current_job, phase

EDITOR = ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe"
OUTPUT = ARTIFACTS / "scene-sessions"


class SessionControl:
    def __init__(self):
        self.stopped = threading.Event()
        self.lock = threading.RLock()
        self.phase = "opening"
        self.pids = set()
        self.processes = []

    def check(self):
        if self.stopped.is_set():
            raise JobCancelled("Scene session was closed")

    def progress(self, name):
        with self.lock:
            self.phase = name

    def process_started(self, pid):
        with self.lock:
            self.pids.add(pid)

    def process_finished(self, pid, measured):
        with self.lock:
            self.processes.append(dict(pid=pid, **measured))

    def process_stopped(self, pid):
        with self.lock:
            self.pids.discard(pid)


class SceneSession:
    def __init__(self, project, scene, physics_hz, rendering, width, height, editor=EDITOR, startup_timeout=30):
        if (
            isinstance(startup_timeout, bool)
            or not isinstance(startup_timeout, (int, float))
            or not 0.1 <= startup_timeout <= 120
        ):
            raise ValueError("startup_timeout must be 0.1..120 seconds")
        self.startup_timeout = startup_timeout
        validate_preview(scene, width, height)
        if type(physics_hz) is not int or not 1 <= physics_hz <= 240 or type(rendering) is not bool:
            raise ValueError("Expected physics_hz 1..240 and a boolean rendering option")
        self.identity = uuid.uuid4().hex
        self.source = Path(project).resolve(strict=True)
        if not (self.source / "project.godot").is_file():
            raise ValueError("Expected an existing trusted Godot project")
        if self.source.is_relative_to(OUTPUT.resolve()) or OUTPUT.resolve().is_relative_to(self.source):
            raise ValueError("Source project overlaps the session workspace")
        self.scene, self.physics_hz = scene, physics_hz
        self.rendering, self.width, self.height = rendering, width, height
        self.editor = Path(editor)
        self.output = OUTPUT / self.identity
        self.control = SessionControl()
        self.state = "opening"
        self.started = threading.Event()
        self.operation_lock = threading.RLock()
        self.cleanup_lock = threading.RLock()
        self.stack = ExitStack()
        self.rpc = None

    def start(self):
        token = current_job.set(self.control)
        try:
            self.control.check()
            self.output.mkdir(parents=True)
            self.worker = self.stack.enter_context(EngineWorkspace(self.editor))
            directory = self.stack.enter_context(OwnedTemporaryDirectory(prefix="project-", dir=self.output))
            self.project = Path(directory) / "project"
            with project_lease(self.source) as (source, folder):
                require_recovered(folder)
                phase("session_copy")
                files = collect(source, False)
                for name, expected in files.items():
                    original, copied = source / name, self.project / name
                    if original.resolve() != original:
                        raise ValueError("Session source contains redirected files")
                    copied.parent.mkdir(parents=True, exist_ok=True)
                    copy_file(original, copied)
                    if digest(copied) != expected:
                        raise RuntimeError("Project changed while preparing a scene session")
                phase("session_import")
                # Tool scripts importing assets must not seed the runtime's application saves.
                with EngineWorkspace(self.editor) as importer:
                    if importer.source_sha256 != self.worker.source_sha256:
                        raise RuntimeError("Editor changed between session preparation phases")
                    run_engine(importer, self.project, "", {}, self.output / "import.log", True)
                if collect(source, False) != files:
                    raise RuntimeError("Source project changed during session preparation")
            self.source_sha256 = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
            override = self.project / "override.cfg"
            previous = override.read_text(encoding="utf-8") if override.exists() else ""
            override.write_text(
                previous + "\n[application]\nconfig/use_custom_user_dir=true\n"
                'config/custom_user_dir_name="godot_agent_session"\n[physics]\n'
                f"common/physics_ticks_per_second={self.physics_hz}\n",
                encoding="utf-8",
            )
            self.code_hashes = self.read_code_hashes()
            requirements = {
                "AgentSceneTree": "module_agent_runtime_enabled=yes",
                "RigidBody2D": "full editor",
                "RigidBody3D": "full editor",
            }
            probe = require_offscreen if self.rendering else require
            probe(self.worker.binary, requirements, project=self.worker.probe_project, env=self.worker.env)
            configuration = self.output / "configuration.json"
            configuration.write_text(
                json.dumps(
                    dict(
                        identity=self.identity,
                        scene=self.scene,
                        rendering=self.rendering,
                        width=self.width,
                        height=self.height,
                    )
                ),
                encoding="utf-8",
            )
            command = [
                str(self.worker.binary),
                "--quiet",
                "--path",
                str(self.project),
                "--script",
                str(ROOT / "workers/runtime_session.gd"),
                "--fixed-fps",
                str(self.physics_hz),
                "--audio-driver",
                "Dummy",
            ]
            if self.rendering:
                command += [
                    "--rendering-method",
                    "gl_compatibility",
                    "--rendering-driver",
                    "opengl3",
                    "--disable-render-loop",
                ]
            else:
                command += ["--headless"]
            command += ["--", str(configuration)]
            phase("session_start")
            self.rpc = RPCProcess(command, self.output / "runtime.log", self.worker.env)
            self.stack.callback(self.rpc.close)
            status = self.rpc.call("runtime.status", timeout=self.startup_timeout)
            if "error" in status or not status.get("result", {}).get("scene_available"):
                raise RuntimeError("Scene session startup failed; inspect " + str(self.rpc.log_path))
            self.control.check()
            self.state = "ready"
            self.control.progress("ready")
            self.initial_state = status["result"]
            journal.emit("session_ready", session_id=self.identity, pid=self.rpc.process.pid)
        except BaseException as error:
            self.state = "failed"
            try:
                self._cleanup()
            except BaseException as cleanup_error:
                error.add_note("Scene session cleanup also failed: " + str(cleanup_error))
            raise
        finally:
            current_job.reset(token)
            self.started.set()

    def info(self):
        with self.control.lock:
            return dict(
                session_id=self.identity,
                state=self.state,
                phase=self.control.phase,
                active_pids=sorted(self.control.pids),
                rendering=self.rendering,
                physics_hz=self.physics_hz,
                startup_timeout_seconds=self.startup_timeout,
                source=str(self.source),
                source_content_sha256=getattr(self, "source_sha256", None),
                editor_sha256=getattr(getattr(self, "worker", None), "source_sha256", None),
                log_path=str(self.output / "runtime.log"),
                process_metrics=list(self.control.processes),
            )

    def read_code_hashes(self):
        hashes = {}
        for path in self.project.rglob("*"):
            self.control.check()
            relative = path.relative_to(self.project)
            if any(part in {".godot", ".git", ".codex", "__pycache__"} for part in relative.parts):
                continue
            if path.suffix in {".gd", ".cs", ".gdextension", ".dll", ".tscn", ".tres", ".res"} and path.is_file():
                if path.resolve() != path:
                    raise RuntimeError("Runtime code path was redirected; reopen the session")
                hashes[relative.as_posix()] = digest(path)
        return hashes

    def call(self, operation, params=None, timeout=30):
        with self.operation_lock:
            if self.state != "ready":
                raise RuntimeError("Scene session is not ready; list sessions or inspect its logs")
            token = current_job.set(self.control)
            try:
                self.control.check()
                if operation in {"snapshot_create", "snapshot_restore", "apply", "export_scene", "export_resource"}:
                    if self.read_code_hashes() != self.code_hashes:
                        raise RuntimeError("Runtime project code changed; reopen before snapshot or export operations")
                response = self.rpc.call("runtime." + operation, params, timeout)
                if "error" in response:
                    raise RuntimeError(json.dumps(response["error"]))
                result = response["result"]
                if operation in {"context", "observe"}:
                    result["source_snapshot_sha256"] = self.source_sha256
                    result["source_freshness"] = "not_rechecked"
                    result["scope"] = "isolated_runtime"
                    result["saved_to_source"] = False
                png = None
                artifact = result.get("image") if operation == "observe" else result
                if operation in {"capture", "export_resource", "export_scene"} or (operation == "observe" and artifact):
                    file = Path(artifact["file"]).resolve(strict=True)
                    if not file.is_relative_to((self.worker.root / "user-data").resolve()):
                        raise RuntimeError("Runtime file escaped its owned user-data directory")
                    maximum = 12 * 1024 * 1024 if operation in {"capture", "observe"} else 2 * 1024 * 1024
                    if file.stat().st_size > maximum or digest(file) != artifact["sha256"]:
                        raise RuntimeError("Runtime file exceeded its limit or changed before reading")
                    data = file.read_bytes()
                    if operation in {"capture", "observe"}:
                        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                            raise RuntimeError("Runtime did not return a PNG")
                        png = data
                    else:
                        result["encoding"] = "base64" if result["format"] == "res" else "utf8"
                        result["content"] = (
                            base64.b64encode(data).decode() if result["encoding"] == "base64" else data.decode("utf-8")
                        )
                    del artifact["file"]
                return result, png
            finally:
                current_job.reset(token)
                if self.rpc.closed or self.rpc.process.poll() is not None:
                    self.state = "failed"
                    self._cleanup()

    def _cleanup(self):
        with self.cleanup_lock:
            self.stack.close()

    def close(self):
        cleanup_error = None
        self.control.stopped.set()
        if not self.started.is_set() and self.rpc is not None:
            self.rpc.close()
        if not self.started.wait(timeout=15):
            raise RuntimeError("Scene-session opening cleanup is still in progress")
        if self.rpc is not None:
            acquired = self.operation_lock.acquire(blocking=False)
            if acquired:
                try:
                    if not self.rpc.closed and self.rpc.process.poll() is None:
                        token = current_job.set(None)
                        try:
                            response = self.rpc.call("runtime.prepare_close", timeout=5)
                            if "error" in response:
                                raise RuntimeError(str(response["error"]))
                            self.shutdown = response["result"]
                            self.rpc.call("server.shutdown", timeout=2)
                            self.rpc.process.wait(timeout=3)
                        except Exception as error:
                            cleanup_error = error
                            journal.emit("session_forced_close", error_type=type(error).__name__)
                        finally:
                            current_job.reset(token)
                finally:
                    self.operation_lock.release()
            self.rpc.close()
        with self.operation_lock:
            self._cleanup()
            self.state = "closed"
        if cleanup_error is not None:
            raise RuntimeError("Scene-session shutdown cleanup failed") from cleanup_error


class SceneSessions:
    def __init__(self):
        self.lock = threading.RLock()
        self.sessions = {}
        self.closed = False

    def open(
        self, project, scene, physics_hz=60, rendering=False, width=320, height=180, editor=EDITOR, startup_timeout=30
    ):
        with self.lock:
            if self.closed or len(self.sessions) >= 2:
                raise RuntimeError("Scene-session capacity reached or manager closed; close an existing session first")
            session = SceneSession(project, scene, physics_hz, rendering, width, height, editor, startup_timeout)
            self.sessions[session.identity] = session
        try:
            session.start()
        except BaseException:
            with self.lock:
                self.sessions.pop(session.identity, None)
            raise
        return {**session.info(), "runtime": session.initial_state}

    def get(self, identity):
        with self.lock:
            if identity not in self.sessions:
                raise ValueError("Unknown, foreign or closed scene session")
            return self.sessions[identity]

    def list(self):
        with self.lock:
            return dict(capacity=2, sessions=[session.info() for session in self.sessions.values()])

    def close(self, identity):
        session = self.get(identity)
        try:
            session.close()
        finally:
            if session.state == "closed":
                with self.lock:
                    self.sessions.pop(identity, None)
        return dict(
            closed=True,
            session_id=identity,
            log_path=str(session.output / "runtime.log"),
            shutdown=getattr(session, "shutdown", None),
        )

    def close_all(self):
        with self.lock:
            self.closed = True
            sessions = list(self.sessions.values())
        for session in sessions:
            session.control.stopped.set()
        failures = []
        for session in sessions:
            try:
                session.close()
            except BaseException as error:
                failures.append(error)
        with self.lock:
            self.sessions = {key: value for key, value in self.sessions.items() if value.state != "closed"}
        if failures:
            raise RuntimeError("Scene session cleanup failed") from failures[0]
