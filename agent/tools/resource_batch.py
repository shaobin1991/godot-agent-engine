"""Validated resource sets with a cooperating project lease and recoverable publication."""

import base64
import errno
import hashlib
import json
import msvcrt
import os
import re
import shutil
import subprocess
import time
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path

from engine_workspace import EngineWorkspace, OwnedTemporaryDirectory, worker_root
from import_settings import deferred_gui_import
from owned_process import run
from project_files import collect, digest
from runtime_projects import ARTIFACTS, ROOT
from transaction_candidate import SourceChanged, import_snapshot, synchronize
from worker_control import checkpoint, commit_fence, current_job, phase

STORE = ARTIFACTS / "resource-sets"
MAX_BYTES = 2 * 1024 * 1024


def resource_path(project, resource, extensions=(".tscn", ".tres", ".res")):
    if (
        not isinstance(resource, str)
        or not resource.startswith("res://")
        or len(resource.encode()) > 256
        or any(c in resource[6:] for c in '\\:*?"<>|')
        or any(ord(c) < 32 for c in resource)
        or any(
            part in {"", ".", ".."}
            or part.startswith(".")
            or part.endswith((" ", "."))
            or re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", part.split(".")[0], re.I)
            for part in resource[6:].split("/")
        )
        or Path(resource).suffix not in extensions
    ):
        raise ValueError("Expected a canonical res:// .tscn, .tres or .res path")
    target = project / resource[6:]
    if target.resolve() != target or not target.parent.is_dir():
        raise ValueError("Resource parent must exist without redirects or links")
    return target


def durable_write(path, data):
    with path.open("wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def write_journal(folder, state):
    temporary = folder / "journal.next"
    durable_write(temporary, (json.dumps(state, indent=2) + "\n").encode())
    os.replace(temporary, folder / "journal.json")


def read_journal(project, folder):
    state = json.loads((folder / "journal.json").read_text(encoding="utf-8"))
    identifier = state.get("transaction_id", "")
    if not re.fullmatch("[0-9a-f]{32}", identifier) or state.get("status") not in {
        "prepared",
        "committed",
        "rolled_back",
    }:
        raise RuntimeError("Invalid recovery journal; manual inspection required")
    rows = state.get("resources")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 8:
        raise RuntimeError("Invalid recovery resource list")
    for index, row in enumerate(rows):
        resource_path(project, row["resource"])
        temporary = Path(row["resource"][6:]).with_name(".agent-resource-" + identifier + "-" + str(index)).as_posix()
        if row.get("backup") != str(index) + ".before" or row.get("temporary") != temporary:
            raise RuntimeError("Invalid recovery paths")
        for name in ["sha256", "previous_sha256"]:
            value = row.get(name)
            if value is None and name == "previous_sha256":
                continue
            if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
                raise RuntimeError("Invalid recovery hash")
    return state


@contextmanager
def project_lease(project, *, wait=False):
    project = Path(project).resolve(strict=True)
    if not (project / "project.godot").is_file():
        raise ValueError("Expected an existing trusted Godot project")
    STORE.mkdir(parents=True, exist_ok=True)
    if project.is_relative_to(STORE.resolve()) or STORE.resolve().is_relative_to(project):
        raise ValueError("Project must not overlap resource transaction storage")
    key = hashlib.sha256(os.path.normcase(str(project)).encode()).hexdigest()
    folder = STORE / key
    folder.mkdir(exist_ok=True)
    with (folder / "lease").open("a+b") as lease:
        if not lease.tell():
            lease.write(b"0")
            lease.flush()
        lease.seek(0)
        deadline = time.monotonic() + 30
        while True:
            checkpoint()
            try:
                msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError as error:
                if not wait or error.errno not in {errno.EACCES, errno.EAGAIN} or time.monotonic() >= deadline:
                    raise
                time.sleep(0.02)
        yield project, folder


def rollback(project, folder, state):
    # Refuse to overwrite edits made by writers that do not participate in the lease.
    for row in state["resources"]:
        target = resource_path(project, row["resource"])
        if digest(target) not in {row["previous_sha256"], row["sha256"]}:
            raise RuntimeError("Recovery conflict; retained journal and backups: " + str(folder))
        backup = folder / row["backup"]
        if row["previous_sha256"] is not None and digest(backup) != row["previous_sha256"]:
            raise RuntimeError("Recovery backup is missing or damaged: " + str(folder))
    for row in reversed(state["resources"]):
        target = resource_path(project, row["resource"])
        if digest(target) == row["previous_sha256"]:
            continue
        if row["previous_sha256"] is None:
            target.unlink()
        else:
            temporary = target.with_name(".agent-recovery-" + uuid.uuid4().hex)
            try:
                durable_write(temporary, (folder / row["backup"]).read_bytes())
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
    state["status"] = "rolled_back"
    write_journal(folder, state)
    for row in state["resources"]:
        (project / row["temporary"]).unlink(missing_ok=True)


def require_recovered(folder):
    path = folder / "journal.json"
    if path.exists() and json.loads(path.read_text(encoding="utf-8"))["status"] == "prepared":
        raise RuntimeError("Interrupted publication requires engine_resource_recover before another write")


def recover(project):
    with project_lease(project) as (project, folder):
        path = folder / "journal.json"
        if not path.exists():
            return dict(status="nothing_to_recover")
        state = read_journal(project, folder)
        if state["status"] == "prepared":
            rollback(project, folder, state)
        for field, parent, prefix in [
            ("candidate_workspace", STORE.resolve(), "candidate-"),
            ("engine_workspace", worker_root(), "worker-"),
        ]:
            if field in state:
                owned = Path(state[field])
                if owned.resolve() != owned or owned.parent != parent or not owned.name.startswith(prefix):
                    raise RuntimeError("Invalid recovery workspace; retained for manual inspection")
                if owned.exists():
                    if field == "engine_workspace":
                        token = state.get("engine_owner", "")
                        if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{32}", token):
                            raise RuntimeError("Missing recovery worker ownership; retained for manual inspection")
                        OwnedTemporaryDirectory._guarded_cleanup(str(owned), parent, token)
                    else:
                        shutil.rmtree(owned)
        return dict(status=state["status"], transaction_id=state["transaction_id"])


def run_engine(worker, candidate, script, request, log_path, editor_mode=False):
    command = [str(worker.binary), "--headless", "--path", str(candidate)]
    command += ["--editor", "--import"] if editor_mode else ["--script", str(ROOT / "workers" / script)]
    try:
        with deferred_gui_import(candidate) if editor_mode else nullcontext(False) as check_configuration:
            result = run(
                command,
                input=(json.dumps(request) + "\n").encode(),
                timeout=120,
                env=worker.env,
            )
    except subprocess.TimeoutExpired as error:
        log_path.write_bytes((error.stdout or b"") + (error.stderr or b""))
        raise
    log = result.stdout + result.stderr
    log_path.write_bytes(log)
    if result.returncode or b"ERROR:" in log or b"Scan thread aborted" in log:
        raise RuntimeError("Resource worker failed; original retained; inspect " + str(log_path))
    if editor_mode:
        if check_configuration:
            from project_capabilities import require

            try:
                require(worker.binary, {}, project=candidate, env=worker.env)
            except RuntimeError as error:
                with log_path.open("ab") as stream:
                    stream.write(("\n" + str(error) + "\n").encode("utf-8"))
                raise
        worker.remember_editor_docs()
        return None
    reports = [line.split(b":", 1)[1] for line in log.splitlines() if line.startswith(b"AGENT_RESOURCE_SET:")]
    if len(reports) != 1:
        raise RuntimeError("Resource worker did not return one validation result")
    return json.loads(reports[0])


def validate_changes(project, changes):
    if not isinstance(changes, list) or not 1 <= len(changes) <= 8:
        raise ValueError("Expected 1..8 resource changes")
    rows, seen = [], set()
    for change in changes:
        if not isinstance(change, dict) or set(change) - {"resource", "content", "encoding", "expected_sha256"}:
            raise ValueError("Invalid resource change fields")
        resource = change.get("resource")
        target = resource_path(project, resource)
        key = os.path.normcase(str(target))
        if key in seen:
            raise ValueError("Duplicate resource destination")
        seen.add(key)
        expected = change.get("expected_sha256")
        if expected is not None and (not isinstance(expected, str) or not re.fullmatch("[0-9a-f]{64}", expected)):
            raise ValueError("Expected SHA256 must be lowercase hex or null for creation")
        if digest(target) != expected:
            raise RuntimeError("Resource changed; read its current hash before retrying")
        content = change.get("content")
        encoding = change.get("encoding", "utf8")
        if not isinstance(content, str) or len(content) > MAX_BYTES * 2:
            raise ValueError("Resource content must be a bounded string")
        if encoding == "utf8":
            data = content.encode()
            if b"\0" in data:
                raise ValueError("Text resource contains NUL")
        elif encoding == "base64":
            data = base64.b64decode(content, validate=True)
        else:
            raise ValueError("Resource encoding must be utf8 or base64")
        if not data or len(data) > MAX_BYTES:
            raise ValueError("Resource content must contain 1 byte to 2 MiB")
        if target.suffix == ".res" and encoding != "base64":
            raise ValueError("Binary .res requires base64 content")
        rows.append(dict(resource=resource, previous_sha256=expected, data=data))
    return rows


class ProjectChanged(RuntimeError):
    pass


def transact(project, changes, editor, package=False, *, expected_source=None):
    STORE.mkdir(parents=True, exist_ok=True)
    with OwnedTemporaryDirectory(prefix="candidate-", dir=STORE) as temporary:
        preparation = dict(source=None, attempts=[], imports={})
        for attempt in range(3):
            try:
                result = prepare_transaction(
                    project, changes, editor, package, expected_source, Path(temporary), preparation
                )
                result["validation_attempts"] = attempt + 1
                result["candidate_preparation"] = preparation["attempts"]
                return result
            except ProjectChanged:
                if attempt == 2:
                    raise RuntimeError("Project kept changing; retry the transaction from current source") from None
                phase("revalidate")


def prepare_transaction(project, changes, editor, package, expected_source, workspace, preparation):
    if not isinstance(changes, list) or not 1 <= len(changes) <= 8 or type(package) is not bool:
        raise ValueError("Expected 1..8 resource changes and a boolean package option")
    with project_lease(project, wait=current_job.get() is not None) as (project, folder):
        require_recovered(folder)
        rows = validate_changes(project, changes)
        files = collect(project)
        baseline = {name: value for name, value in files.items() if not name.startswith(".godot/")}
        if expected_source is not None and baseline != expected_source:
            raise RuntimeError("Batch base revision changed; begin a new batch from current source")
    transaction_id = uuid.uuid4().hex
    logs = folder / "transactions" / transaction_id
    logs.mkdir(parents=True)
    attempt_output = workspace / transaction_id
    attempt_output.mkdir()
    with EngineWorkspace(editor) as worker:
        candidate = workspace / "project"
        phase("copy")
        with project_lease(project, wait=current_job.get() is not None) as (_, folder):
            require_recovered(folder)
            if collect(project) != files:
                raise ProjectChanged("Project changed before copying")
            try:
                preparation["attempts"].append(
                    synchronize(project, candidate, files, preparation["source"], preparation["imports"])
                )
            except SourceChanged as error:
                raise ProjectChanged(str(error)) from error
            preparation["source"] = files
            if collect(project, False) != baseline:
                raise ProjectChanged("Project changed while copying")
        requests = []
        for index, row in enumerate(rows):
            target = candidate / row["resource"][6:]
            original = attempt_output / (str(index) + target.suffix)
            if target.exists():
                shutil.copy2(target, original)
            target.write_bytes(row.pop("data"))
            requests.append(dict(resource=row["resource"], original=str(original) if original.exists() else ""))
        phase("import")
        run_engine(worker, candidate, "", {}, logs / "import.log", True)
        preparation["imports"] = import_snapshot(candidate, files)
        phase("validate")
        pack = attempt_output / "resources.pck"
        validation = run_engine(
            worker,
            candidate,
            "resource_set.gd",
            dict(resources=requests, package=str(pack) if package else ""),
            logs / "validation.log",
        )
        if validation.get("status") != "passed":
            raise RuntimeError("Invalid resource set validation result")
        if not Path(validation["user_data_dir"]).resolve().is_relative_to(worker.root):
            raise RuntimeError("Resource worker user data escaped its private workspace")
        package_result = None
        if package:
            empty = attempt_output / "pack-check"
            empty.mkdir()
            (empty / "project.godot").write_text("config_version=5\n", encoding="utf-8")
            checked = run_engine(
                worker,
                empty,
                "resource_pack_check.gd",
                dict(package=str(pack), resources=validation["resources"], files=validation["package_sha256"]),
                logs / "pack-reload.log",
            )
            if checked.get("status") != "passed":
                raise RuntimeError("Packaged resources failed independent reload")
            packs = STORE / "packages"
            packs.mkdir(exist_ok=True)
            destination = packs / (transaction_id + ".pck")
            shutil.copy2(pack, destination)
            package_result = dict(path=str(destination), sha256=digest(destination), files=validation["package_files"])
        for index, row in enumerate(rows):
            canonical = candidate / row["resource"][6:]
            if not canonical.is_file() or not 0 < canonical.stat().st_size <= MAX_BYTES:
                raise RuntimeError("Invalid canonical resource output")
            temporary_name = Path(row["resource"][6:]).with_name(".agent-resource-" + transaction_id + "-" + str(index))
            row.update(sha256=digest(canonical), backup=str(index) + ".before", temporary=temporary_name.as_posix())
        with project_lease(project, wait=current_job.get() is not None) as (_, folder):
            require_recovered(folder)
            if digest(worker.source) != worker.source_sha256:
                raise RuntimeError("Editor changed before publication")
            if collect(project, False) != baseline:
                raise ProjectChanged("Project changed before publication")
            with commit_fence():
                # Backups and the durable journal precede every source replacement.
                for row in rows:
                    target = resource_path(project, row["resource"])
                    if row["previous_sha256"] is not None:
                        durable_write(folder / row["backup"], target.read_bytes())
                        if digest(folder / row["backup"]) != row["previous_sha256"]:
                            raise RuntimeError("Resource changed while preparing its recovery backup")
                state = dict(
                    transaction_id=transaction_id,
                    status="prepared",
                    resources=rows,
                    candidate_workspace=str(workspace.resolve()),
                    engine_workspace=str(worker.root),
                    engine_owner=worker.temporary.token,
                )
                write_journal(folder, state)
                pending = []
                try:
                    for row in rows:
                        target = resource_path(project, row["resource"])
                        if digest(target) != row["previous_sha256"]:
                            raise RuntimeError("Resource changed before publication")
                        staged = project / row["temporary"]
                        if staged.exists():
                            raise RuntimeError("Publication temporary file already exists")
                        pending.append(staged)
                        durable_write(staged, (candidate / row["resource"][6:]).read_bytes())
                    phase("publish")
                    for row, staged in zip(rows, pending):
                        target = resource_path(project, row["resource"])
                        if digest(target) != row["previous_sha256"]:
                            raise RuntimeError("Concurrent resource edit during publication")
                        os.replace(staged, target)
                    state["status"] = "committed"
                    write_journal(folder, state)
                    phase("committed")
                except BaseException:
                    rollback(project, folder, state)
                    raise
                finally:
                    for staged in pending:
                        staged.unlink(missing_ok=True)
        return dict(
            status="committed",
            transaction_id=transaction_id,
            resources=rows,
            validation=validation,
            package=package_result,
            import_status="passed",
            editor_sha256=worker.source_sha256,
            editor_docs_seeded=worker.editor_docs_seeded,
            logs=str(logs),
        )
