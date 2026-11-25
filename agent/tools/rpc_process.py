"""Bounded JSON-RPC client for one owned engine process, with separate diagnostic logs."""

import collections
import itertools
import json
import queue
import threading
import time
import uuid
from pathlib import Path

from owned_process import OwnedProcess
from trace_journal import journal
from worker_control import checkpoint


class RPCProcess:
    def __init__(self, command, log_path, env=None):
        self.identity = uuid.uuid4().hex
        self.lock = threading.RLock()
        self.log_lock = threading.RLock()
        self.close_lock = threading.RLock()
        self.responses = queue.Queue(maxsize=16)
        self.requests = queue.Queue(maxsize=2)
        self.records = collections.deque(maxlen=256)
        self.sequence = 0
        self.ids = itertools.count(1)
        self.closed = False
        self.threads = []
        self.owner = None
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_file = self.log_path.open("wb")
        self.log_bytes = 0
        self.log_truncated = False
        try:
            self.owner = OwnedProcess(command, env=env)
            self.process = self.owner.process
            for stream in ["stdout", "stderr"]:
                thread = threading.Thread(target=self.read, args=(stream,), daemon=True)
                self.threads.append(thread)
                thread.start()
            writer = threading.Thread(target=self.write, daemon=True)
            self.threads.append(writer)
            writer.start()
        except BaseException:
            self.close()
            raise

    def write(self):
        while not self.closed:
            try:
                data = self.requests.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                self.process.stdin.write(data)
                self.process.stdin.flush()
            except OSError:
                if not self.closed:
                    self.record("client", b"Engine input pipe closed")
                    self.owner.close()
                return

    def record(self, stream, line):
        text = line[:4096].decode("utf-8", errors="replace").rstrip()
        with self.log_lock:
            self.sequence += 1
            self.records.append(dict(sequence=self.sequence, stream=stream, text=text, truncated=len(line) > 4096))
            if self.log_bytes < 8 * 1024 * 1024:
                data = (stream + ": " + text + "\n").encode()
                remaining = 8 * 1024 * 1024 - self.log_bytes
                self.log_file.write(data[:remaining])
                self.log_file.flush()
                self.log_bytes += min(len(data), remaining)
                self.log_truncated |= len(data) > remaining
            else:
                self.log_truncated = True

    def read(self, stream):
        source = getattr(self.process, stream)
        try:
            while line := source.readline(65537):
                value = None
                if stream == "stdout" and len(line) <= 65536:
                    try:
                        value = json.loads(line)
                    except (ValueError, UnicodeDecodeError):
                        pass
                if isinstance(value, dict) and value.get("jsonrpc") == "2.0":
                    try:
                        self.responses.put_nowait(value)
                    except queue.Full:
                        self.record("client", b"RPC response queue overflow")
                        self.owner.close()
                        return
                else:
                    self.record(stream, line)
        finally:
            if stream == "stdout":
                try:
                    self.responses.put_nowait(None)
                except queue.Full:
                    pass

    def call(self, method, params=None, timeout=30):
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 0.1 <= timeout <= 120:
            raise ValueError("RPC timeout must be 0.1..120 seconds")
        with self.lock:
            checkpoint()
            if self.closed or self.process.poll() is not None:
                raise RuntimeError("Engine session is closed; inspect " + str(self.log_path))
            identifier = next(self.ids)
            data = (
                json.dumps(
                    dict(jsonrpc="2.0", id=identifier, method=method, params={} if params is None else params),
                    ensure_ascii=False,
                    allow_nan=False,
                )
                + "\n"
            ).encode()
            if len(data) > 65536:
                raise ValueError("Runtime request exceeds the 64 KiB protocol limit")
            started = time.perf_counter()
            try:
                self.requests.put_nowait(data)
                deadline = time.monotonic() + timeout
                while True:
                    checkpoint()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise queue.Empty
                    try:
                        response = self.responses.get(timeout=min(0.05, remaining))
                        break
                    except queue.Empty:
                        if time.monotonic() >= deadline:
                            raise
                if response is None or response.get("id") != identifier:
                    raise RuntimeError("Engine closed or returned a mismatched response; inspect " + str(self.log_path))
            except queue.Empty as error:
                self.close()
                raise TimeoutError("Runtime call timed out; session closed; inspect " + str(self.log_path)) from error
            except BaseException:
                self.close()
                raise
            journal.emit(
                "session_native",
                native_request_id=identifier,
                native_process_id=self.process.pid,
                method=method,
                error_code=response.get("error", {}).get("code"),
                duration_ms=round((time.perf_counter() - started) * 1000, 3),
            )
            return response

    def logs(self, cursor=None, limit=100):
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("Log limit must be an integer from 1 to 200")
        with self.log_lock:
            first = self.records[0]["sequence"] if self.records else self.sequence + 1
            after = first - 1
            if cursor is not None:
                parts = cursor.split(":") if isinstance(cursor, str) else []
                if len(parts) != 2 or parts[0] != self.identity or not parts[1].isdigit():
                    raise ValueError("Invalid or foreign runtime log cursor")
                after = int(parts[1])
                if not first - 1 <= after <= self.sequence:
                    raise ValueError("Runtime log cursor expired or is ahead; restart without a cursor")
            records = [dict(row) for row in self.records if row["sequence"] > after][:limit]
            last = records[-1]["sequence"] if records else after
            return dict(
                events=records,
                next_cursor=f"{self.identity}:{last}",
                capacity=self.records.maxlen,
                log_path=str(self.log_path),
                log_truncated=self.log_truncated,
            )

    def close(self):
        with self.close_lock:
            self._close()

    def _close(self):
        if self.closed:
            return
        self.closed = True
        try:
            if self.owner is not None:
                self.owner.close()
        finally:
            if hasattr(self, "process"):
                for thread in self.threads:
                    if thread is not threading.current_thread():
                        thread.join(timeout=5)
                try:
                    self.process.stdin.close()
                except OSError:
                    pass
                self.process.stdout.close()
                self.process.stderr.close()
            self.log_file.close()
