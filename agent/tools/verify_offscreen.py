"""Observe native window events from before renderer startup, and verify actual PNG pixels."""

import ctypes
import hashlib
import json
import os
import queue
import threading
import time
from ctypes import wintypes
from unittest.mock import patch

from runtime_projects import ROOT
from verification_project import prepare as prepare_fixture

user = ctypes.WinDLL("user32", use_last_error=True)
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
callback_type = ctypes.WINFUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD
)
user.SetWinEventHook.argtypes = [
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HMODULE,
    callback_type,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
]
user.SetWinEventHook.restype = wintypes.HANDLE
user.UnhookWinEvent.argtypes = [wintypes.HANDLE]
user.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user.GetForegroundWindow.restype = wintypes.HWND
user.IsWindowVisible.argtypes = [wintypes.HWND]
user.IsWindowVisible.restype = wintypes.BOOL
user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
enum_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user.EnumWindows.argtypes = [enum_type, wintypes.LPARAM]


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


kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
kernel.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
kernel.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel.OpenThread.restype = wintypes.HANDLE
kernel.ResumeThread.argtypes = [wintypes.HANDLE]
kernel.ResumeThread.restype = wintypes.DWORD
kernel.CloseHandle.argtypes = [wintypes.HANDLE]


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
                    assert kernel.ResumeThread(thread) == 1
                finally:
                    kernel.CloseHandle(thread)
                return
            found = kernel.Thread32Next(snapshot, ctypes.byref(entry))
        raise RuntimeError("Suspended renderer primary thread was not found")
    finally:
        kernel.CloseHandle(snapshot)


class WindowObserver:
    def __init__(self, pid):
        self.pid = pid
        self.events = []
        self.visible = set()
        self.ready = queue.Queue()
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.observe)
        self.thread.start()
        result = self.ready.get(timeout=5)
        if result is not None:
            raise result

    def observe(self):
        def event(_hook, kind, window, object_id, _child, _thread, _time):
            if object_id == 0 and kind in (3, 0x8000, 0x8002, 0x8005):
                self.events.append(dict(event=kind, window=window))

        def visible(window, _):
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(window, ctypes.byref(pid))
            if pid.value == self.pid and user.IsWindowVisible(window):
                self.visible.add(window)
            return True

        callback = callback_type(event)
        enum = enum_type(visible)
        hook = user.SetWinEventHook(3, 0x8005, None, callback, self.pid, 0, 0)
        if not hook:
            self.ready.put(ctypes.WinError(ctypes.get_last_error()))
            return
        self.ready.put(None)
        try:
            message = wintypes.MSG()
            while not self.done.is_set():
                while user.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                    user.TranslateMessage(ctypes.byref(message))
                    user.DispatchMessageW(ctypes.byref(message))
                user.EnumWindows(enum, 0)
                self.done.wait(0.005)
            while user.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                user.TranslateMessage(ctypes.byref(message))
                user.DispatchMessageW(ctypes.byref(message))
        finally:
            user.UnhookWinEvent(hook)

    def close(self):
        self.done.set()
        self.thread.join(timeout=5)
        assert not self.thread.is_alive()


def main():
    import subprocess

    os.environ["GODOT_AGENT_CONFIG"] = str(prepare_fixture())
    from verify_visual import pixels
    from visual_client import VISUAL_BINARY, VisualClient

    real_popen = subprocess.Popen
    observers = []
    initial_focus = user.GetForegroundWindow()

    def observed_popen(command, *args, **kwargs):
        if "--headless" in command:
            return real_popen(command, *args, **kwargs)
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | 4
        process = real_popen(command, *args, **kwargs)
        try:
            observers.append(WindowObserver(process.pid))
            resume(process.pid)
        except BaseException:
            process.kill()
            process.wait(timeout=5)
            raise
        return process

    captures = []
    worker = None
    try:
        with patch.object(subprocess, "Popen", side_effect=observed_popen):
            worker = VisualClient()
            for value in (25, 75, 25):
                result, png = worker.preview("Agent Offscreen", value)
                width, height, pixel = pixels(png)
                assert (width, height) == (480, 270)
                assert pixel(240, 200) == ((61, 214, 160) if value == 75 else (53, 70, 92))
                assert result["png_sha256"] == hashlib.sha256(png).hexdigest()
                captures.append(result["png_sha256"])
            worker.close()
            worker = None
            from prepare_project_preview import prepare
            from project_visual_client import ProjectVisualClient

            # This texture-free fixture needs no import; import lifecycle has its own check.
            prepare(import_with_editor=False, verbose=False)
            scene_worker = ProjectVisualClient()
            try:
                scene, png = scene_worker.preview(width=320, height=180)
                width, height, pixel = pixels(png)
                assert (width, height) == (320, 180)
                assert pixel(1, 1) == (24, 34, 50) and pixel(20, 20) == (61, 214, 160)
                assert scene["png_sha256"] == hashlib.sha256(png).hexdigest()
            finally:
                scene_worker.close()
    finally:
        if worker is not None:
            worker.close()
        time.sleep(0.05)
        for observer in observers:
            observer.close()
    assert captures[0] == captures[2] != captures[1]
    assert len(observers) == 3
    for observer in observers:
        assert any(item["event"] == 0x8000 for item in observer.events), "Observer must see real native window creation"
        assert not observer.visible, observer.visible
        assert not any(item["event"] in (3, 0x8002, 0x8005) for item in observer.events), observer.events
    report = dict(
        status="passed",
        binary_sha256=hashlib.sha256(VISUAL_BINARY.read_bytes()).hexdigest(),
        platform=os.name,
        captures=captures,
        observed_events=[dict(process=observer.pid, events=observer.events) for observer in observers],
        foreground_unchanged=user.GetForegroundWindow() == initial_focus,
        checks=[
            "observer installed before primary thread startup",
            "native drawable created without visibility/focus events",
            "actual OpenGL PNG pixels and repeatability",
            "fixed UI, project validation and project preview have no activation events through shutdown",
        ],
        scope="Windows Agent-owned drawable, requires the Windows OpenGL driver; trusted code is not sandboxed",
    )
    (ROOT / "artifacts/offscreen-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
