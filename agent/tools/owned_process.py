"""Owned process factory and platform-independent deadlines/output handling."""

import os
import subprocess
import tempfile
import time

from host_platform import process_backend
from worker_control import checkpoint


class OwnedProcess:
    def __init__(self, command, *, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=None):
        self.backend = process_backend().OwnedProcess(command, stdin=stdin, stdout=stdout, stderr=stderr, env=env)

    @property
    def process(self):
        return self.backend.process

    def measure(self):
        return self.backend.measure()

    def close(self):
        self.backend.close()


def metrics(process):
    return process_backend().metrics(process)


def resume(pid):
    return process_backend().resume(pid)


def run(command, *, input=b"", timeout=120, env=None, output_limit=8 * 1024 * 1024):
    checkpoint()
    started = time.monotonic()
    # File-backed input cannot block cancellation while a worker is still initializing.
    with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as output:
        source.write(input)
        source.seek(0)
        owner = OwnedProcess(command, stdin=source, stdout=output, stderr=subprocess.STDOUT, env=env)
        process = owner.process
        try:
            try:
                while process.poll() is None:
                    checkpoint()
                    if time.monotonic() - started >= timeout:
                        raise subprocess.TimeoutExpired(command, timeout)
                    if os.fstat(output.fileno()).st_size > output_limit:
                        raise RuntimeError("Owned engine output exceeded its byte limit")
                    time.sleep(0.02)
            except BaseException as error:
                owner.close()
                if isinstance(error, subprocess.TimeoutExpired):
                    output.seek(0)
                    error.output = output.read(output_limit)
                raise
            owner.close()
            output.seek(0)
            captured = output.read(output_limit + 1)
            if len(captured) > output_limit:
                raise RuntimeError("Owned engine output exceeded its byte limit")
            return subprocess.CompletedProcess(command, process.returncode, captured, b"")
        finally:
            owner.close()
