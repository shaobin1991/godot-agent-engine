"""Run an owned Windows process tree with cancellation, deadlines and bounded output."""

import ctypes
import os
import subprocess
import tempfile
import threading
import time
from ctypes import wintypes

from worker_control import checkpoint, current_job

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)


class ThreadEntry(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("usage", wintypes.DWORD),
        ("thread", wintypes.DWORD),
        ("process", wintypes.DWORD),
        ("base_priority", wintypes.LONG),
        ("delta_priority", wintypes.LONG),
        ("flags", wintypes.DWORD),
    ]


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_int64),
        ("job_time", ctypes.c_int64),
        ("flags", wintypes.DWORD),
        ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t),
        ("active_processes", wintypes.DWORD),
        ("affinity", ctypes.c_size_t),
        ("priority", wintypes.DWORD),
        ("scheduling", wintypes.DWORD),
    ]


class IoCounters(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_uint64)
        for name in ["read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes"]
    ]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", BasicLimits),
        ("io", IoCounters),
        ("process_memory", ctypes.c_size_t),
        ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t),
        ("peak_job_memory", ctypes.c_size_t),
    ]


class MemoryCounters(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("page_faults", wintypes.DWORD)] + [
        (name, ctypes.c_size_t)
        for name in [
            "peak_working_set",
            "working_set",
            "peak_paged_pool",
            "paged_pool",
            "peak_nonpaged_pool",
            "nonpaged_pool",
            "pagefile",
            "peak_pagefile",
        ]
    ]


class Accounting(ctypes.Structure):
    _fields_ = [(name, ctypes.c_int64) for name in ["user", "system", "period_user", "period_system"]] + [
        (name, wintypes.DWORD) for name in ["page_faults", "total", "active", "terminated"]
    ]


kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
kernel.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
kernel.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel.OpenThread.restype = wintypes.HANDLE
kernel.ResumeThread.argtypes = [wintypes.HANDLE]
kernel.ResumeThread.restype = wintypes.DWORD
kernel.CloseHandle.argtypes = [wintypes.HANDLE]
kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
kernel.CreateJobObjectW.restype = wintypes.HANDLE
kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
kernel.QueryInformationJobObject.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.c_void_p,
]
kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(MemoryCounters), wintypes.DWORD]


def resume(pid):
    snapshot = kernel.CreateToolhelp32Snapshot(4, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = ThreadEntry()
        entry.size = ctypes.sizeof(entry)
        found = kernel.Thread32First(snapshot, ctypes.byref(entry))
        while found:
            if entry.process == pid:
                thread = kernel.OpenThread(2, False, entry.thread)
                if not thread:
                    raise ctypes.WinError(ctypes.get_last_error())
                try:
                    if kernel.ResumeThread(thread) != 1:
                        raise RuntimeError("Owned process primary thread was not suspended once")
                finally:
                    kernel.CloseHandle(thread)
                return
            found = kernel.Thread32Next(snapshot, ctypes.byref(entry))
        raise RuntimeError("Owned process primary thread was not found")
    finally:
        kernel.CloseHandle(snapshot)


def metrics(process):
    created, exited, system, user = (wintypes.FILETIME() for _ in range(4))
    if not kernel.GetProcessTimes(
        int(process._handle), ctypes.byref(created), ctypes.byref(exited), ctypes.byref(system), ctypes.byref(user)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    memory = MemoryCounters()
    memory.size = ctypes.sizeof(memory)
    if not psapi.GetProcessMemoryInfo(int(process._handle), ctypes.byref(memory), memory.size):
        raise ctypes.WinError(ctypes.get_last_error())
    ticks = sum((item.dwHighDateTime << 32) + item.dwLowDateTime for item in [system, user])
    return dict(root_cpu_seconds=round(ticks / 10000000, 6), root_peak_working_set_bytes=memory.peak_working_set)


def stop_tree(handle):
    if not kernel.TerminateJobObject(handle, 1):
        raise ctypes.WinError(ctypes.get_last_error())
    deadline = time.monotonic() + 5
    while True:
        accounting = Accounting()
        if not kernel.QueryInformationJobObject(handle, 1, ctypes.byref(accounting), ctypes.sizeof(accounting), None):
            raise ctypes.WinError(ctypes.get_last_error())
        if accounting.active == 0:
            return
        if time.monotonic() >= deadline:
            raise RuntimeError("Owned engine process-tree cleanup timed out")
        time.sleep(0.01)


class OwnedProcess:
    """Own one suspended-start process tree; callers manage its protocol streams."""

    def __init__(self, command, *, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=None):
        checkpoint()
        self.lock = threading.RLock()
        self.process = None
        self.handle = kernel.CreateJobObjectW(None, None)
        self.control = current_job.get()
        self.registered = False
        self.measured = None
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            limits = ExtendedLimits()
            limits.basic.flags = 0x2000
            if not kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                raise ctypes.WinError(ctypes.get_last_error())
            self.process = subprocess.Popen(
                command,
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                env=env,
                creationflags=subprocess.CREATE_NO_WINDOW | 4,
            )
            if not kernel.AssignProcessToJobObject(self.handle, int(self.process._handle)):
                raise ctypes.WinError(ctypes.get_last_error())
            if self.control is not None:
                self.control.process_started(self.process.pid)
                self.registered = True
            resume(self.process.pid)
        except BaseException:
            self.close()
            raise

    def measure(self):
        with self.lock:
            if self.process is not None and self.measured is None:
                self.measured = metrics(self.process)
                if self.registered:
                    self.control.process_finished(self.process.pid, self.measured)
            return self.measured

    def close(self):
        with self.lock:
            if self.handle is None:
                return
            try:
                self.measure()
                stop_tree(self.handle)
            finally:
                kernel.CloseHandle(self.handle)
                self.handle = None
                if self.process is not None:
                    if self.process.poll() is None:
                        self.process.kill()
                    self.process.wait(timeout=5)
                    if self.registered:
                        self.control.process_stopped(self.process.pid)
                        self.registered = False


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
