"""Own isolated real-scene workers and their project, process and handle lifetimes."""

import base64
import hashlib
import json
import struct
import threading
import time
import uuid
import zlib
from contextlib import ExitStack
from pathlib import Path

from engine_workspace import EngineWorkspace, OwnedTemporaryDirectory
from host_platform import engine_binary
from paths import validate_preview
from project_capabilities import require, require_offscreen
from project_files import collect, copy_file, digest
from resource_batch import project_lease, require_recovered, run_engine
from rpc_process import RPCProcess
from session_imports import SessionImports, capture
from runtime_projects import ARTIFACTS, ROOT
from trace_journal import journal
from worker_control import JobCancelled, current_job, phase

EDITOR = engine_binary()
OUTPUT = ARTIFACTS / "scene-sessions"


def animation(frames, stride, hz):
    """Combine complete, same-size viewport PNGs without decoding pixels."""
    output = bytearray(b"\x89PNG\r\n\x1a\n")

    def chunk(tag, data):
        output.extend(struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data)))

    header = frames[0][16:29]
    chunk(b"IHDR", header)
    chunk(b"acTL", struct.pack(">II", len(frames), 0))
    seq = 0
    for index, frame in enumerate(frames):
        if frame[16:29] != header or header[9] not in (2, 6):
            raise ValueError("Recording needs matching RGB or RGBA frames")
        chunk(b"fcTL", struct.pack(">I", seq) + header[:8] + struct.pack(">IIHHBB", 0, 0, stride, hz, 0, 0))
        seq += 1
        pos = 8
        while pos < len(frame):
            length = int.from_bytes(frame[pos:pos + 4], "big")
            if frame[pos + 4:pos + 8] == b"IDAT":
                data = frame[pos + 8:pos + 8 + length]
                if index:
                    chunk(b"fdAT", struct.pack(">I", seq) + data)
                    seq += 1
                else:
                    chunk(b"IDAT", data)
            pos += length + 12
    chunk(b"IEND", b"")
    return bytes(output)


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
        self.import_status = "disabled"
        self.startup_ms = {}
        self.capabilities_reused = False

    def start(self, imports=None, reuse_import=False):
        started = last = time.perf_counter()
        durations = {}

        def mark(name):
            nonlocal last
            now = time.perf_counter()
            durations[name] = round((now - last) * 1000, 3)
            last = now

        token = current_job.set(self.control)
        try:
            self.control.check()
            self.output.mkdir(parents=True)
            self.worker = self.stack.enter_context(EngineWorkspace(self.editor))
            directory = self.stack.enter_context(OwnedTemporaryDirectory(prefix="project-", dir=self.output))
            self.project = Path(directory) / "project"
            mark("workspace")
            with project_lease(self.source) as (source, folder):
                require_recovered(folder)
                phase("session_copy")
                files = collect(source, False)
                self.source_sha256 = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
                key = (source, self.source_sha256, self.worker.source_sha256)
                mark("source_scan")
                if imports is not None and not reuse_import:
                    imports.discard(source)
                if reuse_import and imports.restore(key, self.project):
                    for name in files:
                        self.control.check()
                        if (source / name).resolve() != source / name:
                            raise ValueError("Session source contains redirected files")
                    mark("restore")
                    self.import_status = "hit"
                    phase("session_import_reused")
                else:
                    for name, expected in files.items():
                        original, copied = source / name, self.project / name
                        if original.resolve() != original:
                            raise ValueError("Session source contains redirected files")
                        copied.parent.mkdir(parents=True, exist_ok=True)
                        copy_file(original, copied)
                        if digest(copied) != expected:
                            raise RuntimeError("Project changed while preparing a scene session")
                    mark("copy")
                    phase("session_import")
                    # Tool scripts importing assets must not seed the runtime's application saves.
                    with EngineWorkspace(self.editor) as importer:
                        if importer.source_sha256 != self.worker.source_sha256:
                            raise RuntimeError("Editor changed between session preparation phases")
                        run_engine(importer, self.project, "", {}, self.output / "import.log", True)
                    mark("import")
                    if reuse_import:
                        entries = capture(self.project)
                        mark("cache_capture")
                        self.import_status = "stored" if entries is not None else "bypassed"
                if collect(source, False) != files:
                    raise RuntimeError("Source project changed during session preparation")
                if self.import_status == "stored":
                    imports.remember(key, entries)
            mark("verify_source")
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
            mark("configure")
            # The probe checks compiled classes and features in an empty project.
            # The import key already includes the verified editor and project digests.
            cacheable = self.import_status in ("stored", "hit")
            if cacheable:
                signature = (
                    self.rendering, self.worker.env.get("GODOT_AGENT_OFFSCREEN"),
                    tuple(sorted(requirements)), digest(ROOT / "workers/capabilities.gd"),
                )
                self.capabilities_reused = self.import_status == "hit" and imports.checked(key, signature)
            if not self.capabilities_reused:
                probe = require_offscreen if self.rendering else require
                probe(self.worker.binary, requirements, project=self.worker.probe_project, env=self.worker.env)
                if cacheable:
                    imports.remember_check(key, signature)
            mark("capabilities")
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
            mark("spawn")
            status = self.rpc.call("runtime.status", timeout=self.startup_timeout)
            if "error" in status or not status.get("result", {}).get("scene_available"):
                raise RuntimeError("Scene session startup failed; inspect " + str(self.rpc.log_path))
            self.control.check()
            mark("ready")
            self.startup_ms = dict(durations, total=round((last - started) * 1000, 3))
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
                import_status=self.import_status,
                startup_ms=self.startup_ms.copy(),
                capabilities_reused=self.capabilities_reused,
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

    def _record(self, params, timeout):
        count, stride = params.get("frames"), params.get("stride", 1)
        if (set(params) - {"frames", "stride"} or not self.rendering or type(count) is not int
                or not 2 <= count <= 60 or type(stride) is not int or not 1 <= stride <= 60
                or (count - 1) * stride > 600 or count * self.width * self.height > 24000000):
            raise ValueError("Recording needs rendering, 2..60 frames, stride 1..60, <=600 steps and <=24 MP")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0.1 <= timeout <= 120:
            raise ValueError("Expected timeout 0.1..120 seconds")
        deadline = time.monotonic() + timeout
        frames, ticks = [], []
        previous = None
        remaining_pixels = 24000000
        for index in range(count):
            remaining = deadline - time.monotonic()
            if remaining < 0.1:
                raise TimeoutError(f"Recording budget elapsed after {index} samples. Inspect session status.")
            options = {"if_sha256": previous} if previous else {}
            info, png = self.call("observe", {"steps": stride if index else 0, "image": options}, remaining)
            previous = info["image"]["sha256"]
            if png is None:
                png = frames[-1]
            width, height = struct.unpack(">II", png[16:24])
            remaining_pixels -= width * height
            if remaining_pixels < 0 or (width, height) != (self.width, self.height):
                raise ValueError("Viewport dimensions changed during recording")
            frames.append(png)
            ticks.append(info["logical_tick"])
        data = animation(frames, stride, self.physics_hz)
        path = self.output / (uuid.uuid4().hex + ".apng")
        with path.open("xb") as stream:
            stream.write(data)
        return dict(path=str(path), format="apng", ticks=ticks, advanced=ticks[-1] - ticks[0],
                    sha256=hashlib.sha256(data).hexdigest(), bytes=len(data)), frames[-1]

    def call(self, operation, params=None, timeout=30):
        with self.operation_lock:
            if self.state != "ready":
                raise RuntimeError("Scene session is not ready; list sessions or inspect its logs")
            if operation == "record":
                return self._record(params or {}, timeout)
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
                if operation in {"query", "context", "observe"}:
                    result["source_snapshot_sha256"] = self.source_sha256
                    result["source_freshness"] = "not_rechecked"
                    result["scope"] = "isolated_runtime"
                    result["saved_to_source"] = False
                png = None
                nested_image = operation in {"observe", "snapshot_restore"}
                artifact = result.get("image") if nested_image else result
                if operation in {"capture", "export_resource", "export_scene"} or (nested_image and artifact):
                    if (nested_image or operation == "capture") and artifact.get("unchanged") is True:
                        options = params["image"] if nested_image else params
                        if "file" in artifact or artifact["sha256"] != options["if_sha256"].lower():
                            raise RuntimeError("Invalid conditional image response")
                        return result, None
                    file = Path(artifact["file"]).resolve(strict=True)
                    if not file.is_relative_to((self.worker.root / "user-data").resolve()):
                        raise RuntimeError("Runtime file escaped its owned user-data directory")
                    maximum = 12 * 1024 * 1024 if operation in {"capture", "observe", "snapshot_restore"} else 2 * 1024 * 1024
                    with file.open("rb") as stream:
                        data = stream.read(maximum + 1)
                    if len(data) > maximum or hashlib.sha256(data).hexdigest() != artifact["sha256"]:
                        raise RuntimeError("Runtime file exceeded its limit or changed before reading")
                    if operation in {"capture", "observe", "snapshot_restore"}:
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
        self.imports = SessionImports()
        self.closed = False

    def open(
        self, project, scene, physics_hz=60, rendering=False, width=320, height=180, editor=EDITOR, startup_timeout=30,
        *, reuse_import=False,
    ):
        if type(reuse_import) is not bool:
            raise ValueError("Expected a boolean reuse_import option")
        with self.lock:
            if self.closed or len(self.sessions) >= 2:
                raise RuntimeError("Scene-session capacity reached or manager closed; close an existing session first")
            session = SceneSession(project, scene, physics_hz, rendering, width, height, editor, startup_timeout)
            self.sessions[session.identity] = session
        try:
            session.start(self.imports, reuse_import)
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
            self.imports.close()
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
