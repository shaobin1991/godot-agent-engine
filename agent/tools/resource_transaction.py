"""Validate a trusted resource in an isolated project, then publish one file atomically."""

import argparse
import hashlib
import json
import msvcrt
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from project_files import collect, digest
from resource_batch import project_lease, require_recovered
from runtime_projects import ARTIFACTS, ROOT
from trace_journal import journal

MAX_BYTES = 2 * 1024 * 1024


def publish(project, resource, content, expected_sha256, editor) -> dict[str, Any]:
    with project_lease(project) as (_, folder):
        require_recovered(folder)
        return _publish(project, resource, content, expected_sha256, editor)


def _publish(project, resource, content, expected_sha256, editor) -> dict[str, Any]:
    project, editor = Path(project).resolve(strict=True), Path(editor).resolve(strict=True)
    if not (project / "project.godot").is_file():
        raise ValueError("Expected an existing trusted Godot project")
    if (
        not isinstance(resource, str)
        or not resource.startswith("res://")
        or len(resource.encode("utf-8")) > 256
        or any(c in resource[6:] for c in '\\:*?"<>|')
        or any(ord(c) < 32 for c in resource)
        or any(
            part in {"", ".", ".."} or part.startswith(".") or part.endswith((" ", "."))
            for part in resource[6:].split("/")
        )
        or any(
            re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", part.split(".")[0], re.IGNORECASE)
            for part in resource[6:].split("/")
        )
        or Path(resource).suffix not in {".tscn", ".tres"}
    ):
        raise ValueError("Expected a canonical res:// .tscn or .tres path without hidden directories")
    if expected_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("Expected SHA256 must be lowercase hex, or null to create a new file")
    data = content.encode("utf-8")
    if not data or len(data) > MAX_BYTES or b"\0" in data:
        raise ValueError("Resource text must be nonempty UTF-8, without NUL, at most 2 MiB")
    target = project / resource[6:]
    if target.resolve() != target or not target.parent.is_dir():
        raise ValueError("Resource parent must exist without redirects or links")
    output = ARTIFACTS / "resource-transactions"
    output.mkdir(parents=True, exist_ok=True)
    if project.is_relative_to(output.resolve()) or output.resolve().is_relative_to(project):
        raise ValueError("Project must not overlap the transaction workspace")
    key = hashlib.sha256(os.path.normcase(str(target)).encode()).hexdigest()
    lock_dir = output / "locks"
    lock_dir.mkdir(exist_ok=True)
    with (lock_dir / (key + ".lock")).open("a+b") as lease:
        if lease.tell() == 0:
            lease.write(b"0")
            lease.flush()
        lease.seek(0)
        msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
        if digest(target) != expected_sha256:
            raise RuntimeError("Resource changed; read its current hash before retrying")
        files = collect(project)
        editor_hash = digest(editor)
        with tempfile.TemporaryDirectory(prefix="candidate-", dir=output) as directory:
            journal.emit("copy")
            workspace = Path(directory).resolve()
            candidate = workspace / "project"
            for name, expected in files.items():
                source = project / name
                if source.resolve() != source:
                    raise ValueError("Project resources must not contain redirects or links")
                copied = candidate / name
                copied.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, copied)
                if digest(copied) != expected:
                    raise RuntimeError("Project changed during candidate copy")
            staged = candidate / resource[6:]
            staged.parent.mkdir(parents=True, exist_ok=True)
            original = staged.with_name(".original-" + workspace.name + staged.suffix)
            saved = staged.with_name(".validated-" + workspace.name + staged.suffix)
            if original.exists() or saved.exists():
                raise RuntimeError("Validation temporary path collides with a project resource")
            if staged.is_file():
                shutil.copy2(staged, original)
            staged.write_bytes(data)
            request = dict(
                resource=resource,
                saved="res://" + saved.relative_to(candidate).as_posix(),
                original="res://" + original.relative_to(candidate).as_posix() if original.is_file() else "",
            )
            try:
                journal.emit("validate")
                result = subprocess.run(
                    [
                        str(editor),
                        "--headless",
                        "--path",
                        str(candidate),
                        "--script",
                        str(ROOT / "workers/resource_validate.gd"),
                    ],
                    input=(json.dumps(request) + "\n").encode(),
                    capture_output=True,
                    timeout=60,
                    env={
                        **os.environ,
                        "APPDATA": str(workspace / "user-data"),
                        "LOCALAPPDATA": str(workspace / "user-cache"),
                    },
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            except subprocess.TimeoutExpired as error:
                (output / (workspace.name + ".log")).write_bytes((error.stdout or b"") + (error.stderr or b""))
                raise
            log = (result.stdout + result.stderr).decode("utf-8", errors="replace")
            lines = [line.split(":", 1)[1] for line in log.splitlines() if line.startswith("AGENT_RESOURCE:")]
            if result.returncode or "ERROR:" in log or len(lines) != 1:
                raise RuntimeError("Resource validation failed; original retained: " + log[-3000:])
            validation = json.loads(lines[0])
            if not Path(validation["user_data_dir"]).resolve().is_relative_to(workspace):
                raise RuntimeError("Resource validation user data escaped its workspace")
            canonical = saved.read_bytes()
            if validation.get("status") != "passed" or not canonical or len(canonical) > MAX_BYTES:
                raise RuntimeError("Invalid resource validation result")
            baseline = {name: value for name, value in files.items() if not name.startswith(".godot/")}
            if collect(project, False) != baseline or digest(editor) != editor_hash:
                raise RuntimeError("Project or editor changed during validation; original retained")
            if target.resolve() != target:
                raise RuntimeError("Resource destination changed during validation")
            temporary = None
            try:
                journal.emit("publish")
                with tempfile.NamedTemporaryFile(
                    prefix=".agent-resource-", suffix=target.suffix, dir=target.parent, delete=False
                ) as file:
                    temporary = Path(file.name)
                    file.write(canonical)
                    file.flush()
                    os.fsync(file.fileno())
                if target.resolve() != target or digest(target) != expected_sha256:
                    raise RuntimeError("Resource changed before publication; original retained")
                os.replace(temporary, target)
                journal.emit("committed")
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            return dict(
                resource=resource,
                previous_sha256=expected_sha256,
                sha256=hashlib.sha256(canonical).hexdigest(),
                editor_sha256=editor_hash,
                validation=validation,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--resource", required=True)
    parser.add_argument("--content-file", type=Path, required=True)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--editor", type=Path, required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            publish(
                args.project,
                args.resource,
                args.content_file.read_text(encoding="utf-8"),
                args.expected_sha256,
                args.editor,
            ),
            indent=2,
        )
    )
