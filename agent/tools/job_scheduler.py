"""Bounded real-work scheduling with dependencies and project read/write exclusion."""

import contextvars
import copy
import threading
import time
import uuid
from collections import OrderedDict
from subprocess import TimeoutExpired

from trace_journal import journal
from worker_control import JobCancelled, JobTimedOut, current_job

TERMINAL = {"completed", "failed", "canceled", "timed_out", "dependency_failed"}


class Job:
    def __init__(self, scheduler, kind, key, function, dependencies, timeout, access, writes):
        self.scheduler = scheduler
        self.function = function
        self.context = contextvars.copy_context()
        self.created = time.monotonic()
        self.deadline = self.created + timeout
        self.cancel_requested = False
        self.committing = False
        self.data = dict(
            job_id=uuid.uuid4().hex,
            kind=kind,
            state="queued",
            phase="queued",
            dependencies=dependencies,
            key=key,
            access=access,
            writes=writes,
            timeout_seconds=timeout,
            queue_ms=None,
            run_ms=None,
            active_pids=[],
            processes=[],
            result=None,
            error=None,
            commit_started=False,
            cancel_requested=False,
            late_cancel=False,
        )

    def check(self):
        with self.scheduler.condition:
            if self.committing:
                return
            if self.cancel_requested:
                raise JobCancelled("Cancellation requested")
            if time.monotonic() >= self.deadline:
                raise JobTimedOut("Job deadline expired")

    def progress(self, phase):
        with self.scheduler.condition:
            self.data["phase"] = phase

    def enter_commit(self):
        with self.scheduler.condition:
            self.check()
            self.committing = True
            self.data["commit_started"] = True
            self.data["phase"] = "committing"

    def leave_commit(self):
        with self.scheduler.condition:
            self.committing = False

    def process_started(self, pid):
        with self.scheduler.condition:
            self.data["active_pids"].append(pid)
            journal.emit("worker_started", job_id=self.data["job_id"], pid=pid)

    def process_finished(self, pid, measured):
        with self.scheduler.condition:
            self.data["processes"].append(dict(pid=pid, **measured))

    def process_stopped(self, pid):
        with self.scheduler.condition:
            if pid in self.data["active_pids"]:
                self.data["active_pids"].remove(pid)


class JobScheduler:
    def __init__(self, workers=2, queue_limit=8, record_limit=32):
        if any(type(value) is not int or value < 1 for value in [workers, queue_limit, record_limit]):
            raise ValueError("Scheduler limits must be positive integers")
        self.condition = threading.Condition(threading.RLock())
        self.jobs: OrderedDict[str, Job] = OrderedDict()
        self.workers = workers
        self.queue_limit = queue_limit
        self.record_limit = record_limit
        self.closed = False
        self.threads = [threading.Thread(target=self.work, name=f"engine-job-{index}") for index in range(workers)]
        for thread in self.threads:
            thread.start()

    def submit(self, kind, key, function, dependencies=None, timeout=120, *, access="write", writes=None):
        dependencies = [] if dependencies is None else dependencies
        if access not in {"read", "write"}:
            raise ValueError("Expected read or write project access")
        if writes is not None and (
            access != "write"
            or not isinstance(writes, list)
            or not 1 <= len(writes) <= 8
            or any(not isinstance(name, str) or not name for name in writes)
            or len(set(writes)) != len(writes)
        ):
            raise ValueError("Expected 1..8 distinct write paths, or null for whole-project access")
        writes = None if writes is None else list(writes)
        if type(timeout) is not int or not 1 <= timeout <= 600:
            raise ValueError("Job timeout must be an integer from 1 to 600 seconds, including queue time")
        if not isinstance(dependencies, list) or len(dependencies) > 8 or len(set(dependencies)) != len(dependencies):
            raise ValueError("Expected at most eight distinct dependency IDs")
        with self.condition:
            if self.closed:
                raise RuntimeError("Job scheduler is closed")
            self.expire_pending()
            if len(self.jobs) >= self.record_limit:
                raise RuntimeError("Job record capacity reached; release terminal jobs")
            if sum(job.data["state"] == "queued" for job in self.jobs.values()) >= self.queue_limit:
                raise RuntimeError("Job queue is full")
            if any(identifier not in self.jobs for identifier in dependencies):
                raise ValueError("Dependency is unknown, foreign or released")
            job = Job(self, kind, key, function, list(dependencies), timeout, access, writes)
            self.jobs[job.data["job_id"]] = job
            self.condition.notify_all()
            return self.status(job.data["job_id"])

    def get(self, identifier):
        if not isinstance(identifier, str) or identifier not in self.jobs:
            raise ValueError("Job is unknown, foreign or released")
        return self.jobs[identifier]

    def overview(self):
        with self.condition:
            self.expire_pending()
            fields = ["job_id", "kind", "state", "phase", "key", "access", "writes", "active_pids", "dependencies"]
            return dict(
                workers=self.workers,
                queue_limit=self.queue_limit,
                record_limit=self.record_limit,
                closed=self.closed,
                jobs=[{field: copy.deepcopy(job.data[field]) for field in fields} for job in self.jobs.values()],
            )

    def status(self, identifier):
        with self.condition:
            self.expire_pending()
            job = self.get(identifier)
            result = copy.deepcopy(job.data)
            if result["state"] not in TERMINAL:
                result["elapsed_ms"] = round((time.monotonic() - job.created) * 1000, 3)
            result["cancel_requested"] = job.cancel_requested
            return result

    def cancel(self, identifier):
        with self.condition:
            job = self.get(identifier)
            if job.data["state"] not in TERMINAL:
                job.cancel_requested = True
                if job.committing:
                    job.data["late_cancel"] = True
                if job.data["state"] == "queued":
                    self.finish(job, "canceled")
                self.condition.notify_all()
            return self.status(identifier)

    def release(self, identifier):
        with self.condition:
            job = self.get(identifier)
            if job.data["state"] not in TERMINAL:
                raise RuntimeError("Cancel and wait for cleanup before releasing an active job")
            if any(
                identifier in child.data["dependencies"] and child.data["state"] not in TERMINAL
                for child in self.jobs.values()
            ):
                raise RuntimeError("Job still has active dependents")
            del self.jobs[identifier]
            return dict(released=True, job_id=identifier)

    def finish(self, job, state, error=None):
        job.data["state"] = state
        job.data["error"] = error
        job.data["phase"] = state
        job.data["elapsed_ms"] = round((time.monotonic() - job.created) * 1000, 3)
        if state == "completed":
            job.data["late_cancel"] = job.cancel_requested
            job.data["deadline_exceeded_after_commit"] = job.data["commit_started"] and time.monotonic() >= job.deadline
        job.function = None
        job.context = None
        self.condition.notify_all()

    @staticmethod
    def conflicts(first, second):
        a, b = first.data, second.data
        if a["key"] != b["key"] or a["access"] == b["access"] == "read":
            return False
        if a["writes"] is None or b["writes"] is None:
            return True
        return bool(set(a["writes"]) & set(b["writes"]))

    def select(self):
        self.expire_pending()
        running = [job for job in self.jobs.values() if job.data["state"] == "running"]
        waiting = []
        for job in self.jobs.values():
            if job.data["state"] != "queued":
                continue
            try:
                job.check()
            except JobCancelled:
                self.finish(job, "canceled")
                continue
            except JobTimedOut:
                self.finish(job, "timed_out")
                continue
            parents = [self.jobs[identifier] for identifier in job.data["dependencies"]]
            if any(parent.data["state"] in TERMINAL - {"completed"} for parent in parents):
                self.finish(job, "dependency_failed", "A dependency did not complete successfully")
                continue
            # Dependency-blocked writers must not block the readers they depend on.
            if any(parent.data["state"] != "completed" for parent in parents):
                continue
            if any(self.conflicts(job, other) for other in running + waiting):
                waiting.append(job)
                continue
            job.data["state"] = "running"
            job.data["phase"] = "starting"
            job.data["queue_ms"] = round((time.monotonic() - job.created) * 1000, 3)
            return job
        return None

    def expire_pending(self):
        for job in self.jobs.values():
            if job.data["state"] != "queued":
                continue
            if job.cancel_requested:
                self.finish(job, "canceled")
            elif time.monotonic() >= job.deadline:
                self.finish(job, "timed_out")
            elif any(
                self.jobs[identifier].data["state"] in TERMINAL - {"completed"}
                for identifier in job.data["dependencies"]
            ):
                self.finish(job, "dependency_failed", "A dependency did not complete successfully")

    def work(self):
        while True:
            with self.condition:
                job = self.select()
                while job is None:
                    if self.closed:
                        return
                    pending = any(row.data["state"] == "queued" for row in self.jobs.values())
                    self.condition.wait(0.05 if pending else None)
                    job = self.select()
            started = time.monotonic()

            def execute():
                token = current_job.set(job)
                try:
                    job.check()
                    journal.emit("job_started", job_id=job.data["job_id"])
                    try:
                        result = job.function()
                        if not job.data["commit_started"]:
                            job.check()
                    except BaseException as error:
                        journal.emit("job_failed", job_id=job.data["job_id"], error_type=type(error).__name__)
                        raise
                    journal.emit("job_completed", job_id=job.data["job_id"])
                    return result
                finally:
                    current_job.reset(token)

            state, error, result = "completed", None, None
            try:
                result = job.context.run(execute)
            except JobCancelled as exception:
                state, error = "canceled", str(exception)
            except (JobTimedOut, TimeoutExpired) as exception:
                state, error = "timed_out", str(exception)
            except BaseException as exception:
                state, error = "failed", type(exception).__name__ + ": " + str(exception)[:2000]
            with self.condition:
                job.data["result"] = result
                job.data["run_ms"] = round((time.monotonic() - started) * 1000, 3)
                self.finish(job, state, error)

    def close(self):
        with self.condition:
            self.closed = True
            for job in self.jobs.values():
                if job.data["state"] not in TERMINAL:
                    job.cancel_requested = True
            self.condition.notify_all()
        for thread in self.threads:
            thread.join(timeout=15)
        if any(thread.is_alive() for thread in self.threads):
            raise RuntimeError("Engine job cleanup is still in progress")
