"""Bounded request metadata shared by MCP tools and their worker threads."""

from __future__ import annotations

import contextvars
import re
import threading
import time
import uuid
from collections import deque
from contextlib import contextmanager

current_trace: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar("engine_trace", default=None)


class TraceJournal:
    def __init__(self, capacity=512):
        if type(capacity) is not int or capacity < 1:
            raise ValueError("Trace capacity must be positive")
        self.records = deque(maxlen=capacity)
        self.lock = threading.Lock()
        self.epoch = uuid.uuid4().hex
        self.sequence = 0
        self.origin = time.monotonic()

    def emit(self, phase, **metadata):
        trace = current_trace.get()
        if trace is None:
            return
        with self.lock:
            self.sequence += 1
            self.records.append(
                dict(
                    sequence=self.sequence,
                    trace_id=trace["trace_id"],
                    request_id=trace["request_id"],
                    tool=trace["tool"],
                    phase=phase,
                    elapsed_ms=round((time.monotonic() - self.origin) * 1000, 3),
                    **metadata,
                )
            )

    @contextmanager
    def scope(self, tool, request_id, trace_id=None):
        if trace_id is not None and (
            not isinstance(trace_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", trace_id)
        ):
            raise ValueError("Trace ID must contain 1..64 ASCII letters, digits, underscores or hyphens")
        trace = dict(trace_id=trace_id or uuid.uuid4().hex, request_id=str(request_id)[:128], tool=tool)
        token = current_trace.set(trace)
        start = time.perf_counter()
        self.emit("queued")
        try:
            yield trace["trace_id"]
        except BaseException as error:
            self.emit(
                "failed", error_type=type(error).__name__, duration_ms=round((time.perf_counter() - start) * 1000, 3)
            )
            raise
        else:
            self.emit("completed", duration_ms=round((time.perf_counter() - start) * 1000, 3))
        finally:
            current_trace.reset(token)

    def read(self, cursor=None, limit=100):
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("Trace limit must be an integer from 1 to 200")
        with self.lock:
            oldest = self.records[0]["sequence"] if self.records else self.sequence + 1
            after = oldest - 1
            if cursor is not None:
                if not isinstance(cursor, str):
                    raise ValueError("Invalid trace cursor")
                parts = cursor.split(":")
                if len(parts) != 2 or parts[0] != self.epoch or not parts[1].isdigit():
                    raise ValueError("Trace cursor belongs to another adapter or is malformed")
                after = int(parts[1])
                if after < oldest - 1 or after > self.sequence:
                    raise ValueError("Trace cursor expired or is ahead of the journal; restart without a cursor")
            selected = [dict(row) for row in self.records if row["sequence"] > after][:limit]
            last = selected[-1]["sequence"] if selected else after
            return dict(
                events=selected,
                next_cursor=f"{self.epoch}:{last}",
                oldest_cursor=f"{self.epoch}:{oldest - 1}",
                retained=len(self.records),
                capacity=self.records.maxlen,
            )


journal = TraceJournal()
