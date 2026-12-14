"""Native Windows file copies with cooperative cancellation and independent destinations."""

import ctypes
import os
import shutil
from ctypes import wintypes

from worker_control import checkpoint

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
progress_type = ctypes.WINFUNCTYPE(
    wintypes.DWORD,
    *([ctypes.c_longlong] * 4),
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
    wintypes.HANDLE,
    ctypes.c_void_p,
)
kernel.CopyFileExW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    progress_type,
    ctypes.c_void_p,
    ctypes.POINTER(wintypes.BOOL),
    wintypes.DWORD,
]
kernel.CopyFileExW.restype = wintypes.BOOL


def native_path(path):
    value = os.path.abspath(path)
    if value.startswith("\\\\?\\"):
        return value
    return "\\\\?\\UNC\\" + value[2:] if value.startswith("\\\\") else "\\\\?\\" + value


def copy_file(source, destination):
    checkpoint()
    failed = []

    @progress_type
    def progress(*_args):
        try:
            checkpoint()
            return 0
        except BaseException as error:
            # Exceptions cannot cross the native callback boundary.
            failed.append(error)
            return 1

    success = kernel.CopyFileExW(native_path(source), native_path(destination), progress, None, None, 0)
    code = ctypes.get_last_error()
    if failed:
        raise failed[0]
    if not success:
        error = ctypes.WinError(code)
        error.filename, error.filename2 = str(source), str(destination)
        raise error
    checkpoint()
    shutil.copystat(source, destination)
