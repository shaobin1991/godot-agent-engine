"""Cancellation checkpoints shared by real engine jobs and filesystem preparation."""

import contextvars
from contextlib import contextmanager
from typing import Any

from trace_journal import journal

current_job: contextvars.ContextVar[Any] = contextvars.ContextVar("engine_job", default=None)


class JobCancelled(Exception):
    pass


class JobTimedOut(Exception):
    pass


def checkpoint():
    job = current_job.get()
    if job is not None:
        job.check()


def phase(name):
    checkpoint()
    journal.emit(name)
    job = current_job.get()
    if job is not None:
        job.progress(name)


@contextmanager
def commit_fence():
    job = current_job.get()
    if job is not None:
        job.enter_commit()
    try:
        yield
    finally:
        if job is not None:
            job.leave_commit()
