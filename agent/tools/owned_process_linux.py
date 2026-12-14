"""One Linux child subreaper per worker, independent of the client's process group."""

import ctypes
import json
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path


def _children():
    pid = os.getpid()
    try:
        return Path(f"/proc/self/task/{pid}/children").read_text().split()
    except FileNotFoundError:
        # WSL 1 and kernels without CONFIG_CHECKPOINT_RESTORE omit children.
        # Read the actual PPid, never the process name or a process group.
        Path("/proc/self/status").read_text()
        owned = []
        for status in Path("/proc").glob("[0-9]*/status"):
            try:
                fields = status.read_text(errors="replace").splitlines()
            except (FileNotFoundError, PermissionError, ProcessLookupError):
                continue
            if any(line.startswith("PPid:") and line.split()[1:] == [str(pid)] for line in fields):
                owned.append(status.parent.name)
        return owned


def _drain():
    # Single-threaded supervisor. Never reap between listing and signalling:
    # even a child that exits in that interval retains its PID as a zombie.
    grace = time.monotonic() + 0.35
    notified = set()
    while True:
        try:
            if os.waitpid(-1, os.WNOHANG)[0]:
                continue
        except ChildProcessError:
            return
        for pid in _children():
            try:
                if time.monotonic() >= grace:
                    os.kill(int(pid), signal.SIGKILL)
                elif pid not in notified:
                    os.kill(int(pid), signal.SIGTERM)
                    notified.add(pid)
            except ProcessLookupError:
                pass
        # A killed parent can leave newly adopted children, including setsid workers.
        select.select([], [], [], 0.01)


def _supervise(channel, command):
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
        raise OSError(ctypes.get_errno(), "Cannot own worker descendants")
    _children()  # Reject systems without the required procfs support before spawning.
    if channel.recv(1) != b"G":
        return 1
    try:
        child = subprocess.Popen(command)
        channel.sendall(str(child.pid).encode())
        for fd in (0, 1, 2):
            os.close(fd)
        while True:
            pid, status, usage = os.wait4(child.pid, os.WNOHANG)
            if pid:
                child.returncode = os.waitstatus_to_exitcode(status)
                break
            if select.select([channel], [], [], 0.02)[0]:
                try:
                    os.kill(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                _, status, usage = os.wait4(child.pid, 0)
                child.returncode = os.waitstatus_to_exitcode(status)
                break
        try:
            channel.sendall(json.dumps(dict(
                root_cpu_seconds=round(usage.ru_utime + usage.ru_stime, 6),
                root_peak_working_set_bytes=usage.ru_maxrss * 1024,
            )).encode())
        except BrokenPipeError:
            pass
        return child.returncode if child.returncode >= 0 else 128 - child.returncode
    finally:
        _drain()


if __name__ == "__main__":
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET, 0, fileno=int(sys.argv[1])) as channel:
        sys.exit(_supervise(channel, sys.argv[2:]))


def metrics(process):
    if hasattr(process, "usage"):
        return process.usage
    if process.poll() is not None:
        packet = process.channel.recv(1024)
        if not packet:
            raise RuntimeError("Linux worker closed without reporting resource usage")
        process.usage = json.loads(packet)
        return process.usage
    root = Path(f"/proc/{process.worker_pid}")
    try:
        fields = (root / "stat").read_text().rsplit(")", 1)[1].split()
        status = (root / "status").read_text().splitlines()
        peak = next((int(line.split()[1]) for line in status if line.startswith("VmHWM:")), 0)
        return dict(root_cpu_seconds=(int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"),
                    root_peak_working_set_bytes=peak * 1024)
    except (FileNotFoundError, ProcessLookupError):
        process.wait(timeout=5)
        return metrics(process)


def virtual_display():
    for name in ("Xvfb", "xauth", "xvfb-run"):
        if not shutil.which(name):
            raise RuntimeError(f"Linux rendering requires {name}. Install xvfb, xauth and Mesa OpenGL.")
    return ["xvfb-run", "-a", "-s", "-screen 0 1920x1080x24 -nolisten tcp"]


class OwnedProcess:
    def __init__(self, command, *, stdin, stdout, stderr, env):
        from worker_control import checkpoint, current_job

        checkpoint()
        if env and env.get("GODOT_AGENT_OFFSCREEN") == "1" and "--rendering-driver" in command:
            command = [*virtual_display(), command[0], "--display-driver", "x11", *command[1:]]
        self.lock = threading.RLock()
        self.control = current_job.get()
        self.registered = False
        self.measured = None
        self.process = None
        self.channel, peer = socket.socketpair(type=socket.SOCK_SEQPACKET)
        try:
            with peer:
                self.process = subprocess.Popen(
                    [sys.executable, "-I", __file__, str(peer.fileno()), *command],
                    stdin=stdin, stdout=stdout, stderr=stderr, env=env,
                    pass_fds=(peer.fileno(),), start_new_session=True,
                )
            if self.control is not None:
                self.control.process_started(self.process.pid)
                self.registered = True
            self.channel.settimeout(5)
            self.channel.sendall(b"G")
            pid = self.channel.recv(32)
            if not pid:
                raise RuntimeError("Linux worker failed to start")
            self.process.worker_pid = int(pid)
            self.process.channel = self.channel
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
            if self.channel.fileno() < 0:
                return
            if self.process is None:
                self.channel.close()
                return
            self.channel.shutdown(socket.SHUT_WR)
            self.process.wait(timeout=5)
            try:
                if hasattr(self.process, "worker_pid"):
                    self.measure()
            finally:
                self.channel.close()
                if self.registered:
                    self.control.process_stopped(self.process.pid)
                    self.registered = False
