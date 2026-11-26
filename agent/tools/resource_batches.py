"""Bounded draft collection and explicit flush through the existing resource transaction."""

import copy
import hashlib
import json
import os
import re
import threading
import time
import uuid

from job_scheduler import TERMINAL
from project_files import collect
from resource_batch import project_lease, require_recovered, resource_path, transact, validate_changes
from runtime_projects import ROOT

EDITOR = ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe"


class ResourceBatches:
    def __init__(self, scheduler):
        self.scheduler = scheduler
        self.lock = threading.RLock()
        self.records = {}

    def begin(self, project, timeout=120):
        if not isinstance(project, str) or type(timeout) is not int or not 1 <= timeout <= 600:
            raise ValueError("Expected a project path and a 1..600 second batch deadline")
        started = time.monotonic()
        with self.lock:
            if len(self.records) >= 8:
                raise RuntimeError("Batch capacity reached; release terminal batches")
            with project_lease(project) as (project, folder):
                require_recovered(folder)
                base = collect(project, False)
            if time.monotonic() >= started + timeout:
                raise RuntimeError("Batch deadline expired while reading source")
            identifier = uuid.uuid4().hex
            self.records[identifier] = dict(
                batch_id=identifier,
                project=project,
                base=base,
                base_sha256=hashlib.sha256(json.dumps(base, sort_keys=True).encode()).hexdigest(),
                deadline=started + timeout,
                state="open",
                revision=0,
                changes=[],
                members=[],
                job_id=None,
            )
            return self.status(identifier)

    def get(self, identifier):
        if not isinstance(identifier, str) or identifier not in self.records:
            raise ValueError("Batch is unknown, foreign or released")
        record = self.records[identifier]
        if record["state"] == "open" and time.monotonic() >= record["deadline"]:
            record["state"] = "expired"
        return record

    def open(self, identifier):
        record = self.get(identifier)
        if record["state"] != "open":
            raise RuntimeError("Batch is sealed or terminal; begin a new batch for subsequent edits")
        return record

    def stage(self, identifier, changes, member=None):
        member = uuid.uuid4().hex if member is None else member
        if not isinstance(member, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", member):
            raise ValueError("Member ID must contain 1..64 ASCII letters, digits, underscores or hyphens")
        with self.lock:
            record = self.open(identifier)
            if any(row["member_id"] == member for row in record["members"]):
                raise ValueError("Member already staged; use a new batch for replacement edits")
            project = record["project"]
            with project_lease(project) as (_, folder):
                require_recovered(folder)
                rows = validate_changes(project, changes)
            existing = {os.path.normcase(row["resource"]) for row in record["changes"]}
            if len(rows) + len(existing) > 8 or any(os.path.normcase(row["resource"]) in existing for row in rows):
                raise ValueError("Batch requires at most eight distinct resource destinations")
            for row in rows:
                if row["previous_sha256"] != record["base"].get(row["resource"][6:]):
                    raise RuntimeError("Resource expected hash does not match the batch base")
            record["changes"].extend(copy.deepcopy(changes))
            record["members"].append(dict(member_id=member, resources=[row["resource"] for row in rows]))
            record["revision"] += 1
            return self.status(identifier)

    def flush(self, identifier, dependencies=None, package=False):
        with self.lock:
            record = self.open(identifier)
            if not record["changes"]:
                raise ValueError("Cannot flush an empty batch")
            if type(package) is not bool:
                raise ValueError("Expected a boolean package option")
            remaining = int(record["deadline"] - time.monotonic())
            if remaining < 1:
                raise RuntimeError("Batch deadline expired before flush")
            project, changes, base = record["project"], copy.deepcopy(record["changes"]), record["base"]

            def execute():
                return transact(project, changes, EDITOR, package, expected_source=base)

            job = self.scheduler.submit(
                "resource_batch",
                os.path.normcase(str(project)),
                execute,
                dependencies,
                remaining,
                writes=[os.path.normcase(str(resource_path(project, row["resource"]))) for row in changes],
            )
            record["state"], record["job_id"] = "sealed", job["job_id"]
            return self.status(identifier)

    def status(self, identifier):
        with self.lock:
            record = self.get(identifier)
            job = self.scheduler.status(record["job_id"]) if record["job_id"] else None
            state = job["state"] if job else record["state"]
            resources = [path for member in record["members"] for path in member["resources"]]
            if state == "completed":
                record["changes"] = []
                record["base"] = {}
            return dict(
                batch_id=identifier,
                project_path=str(record["project"]),
                base_sha256=record["base_sha256"],
                revision=record["revision"],
                state=state,
                phase=job["phase"] if job else state,
                remaining_seconds=max(0, round(record["deadline"] - time.monotonic(), 3)),
                members=copy.deepcopy(record["members"]),
                staged_resources=resources,
                dirty_resources=[] if state == "completed" else resources,
                job_id=record["job_id"],
                error=job["error"] if job else None,
            )

    def cancel(self, identifier):
        with self.lock:
            record = self.get(identifier)
            if record["job_id"]:
                self.scheduler.cancel(record["job_id"])
            elif record["state"] == "open":
                record["state"] = "canceled"
            return self.status(identifier)

    def owns(self, job_id):
        with self.lock:
            return any(record["job_id"] == job_id for record in self.records.values())

    def release(self, identifier):
        with self.lock:
            status = self.status(identifier)
            if status["state"] not in TERMINAL | {"expired"}:
                raise RuntimeError("Cancel and wait before releasing an active batch")
            if status["job_id"]:
                self.scheduler.release(status["job_id"])
            del self.records[identifier]
            return dict(released=True, batch_id=identifier)

    def overview(self):
        with self.lock:
            return dict(limit=8, batches=[self.status(identifier) for identifier in self.records])
