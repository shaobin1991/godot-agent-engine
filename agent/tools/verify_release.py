"""Run serial release regression gates and preserve per-check logs and partial results."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import companion
from pathlib import Path

from runtime_projects import ARTIFACTS

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ARTIFACTS / "release-checks"
RELEASE_BINARIES = (
    "godot.windows.editor.x86_64.agent_editor.exe",
    "godot.windows.editor.x86_64.agent_editor.console.exe",
    "godot.windows.template_debug.x86_64.agent.exe",
    "godot.windows.template_debug.x86_64.agent.console.exe",
)
CHECKS = [
    "verify_release_tools",
    "verify_unified_mcp",
    "verify_host_platform",
    "verify_native_platform",
    "verification_workers",
    "verify_owned_directories",
    "verify_artifact_root",
    "verify_large_capture",
    "verify_transaction_candidate",
    "verify_development_workflow",
    "verify_authoring",
    "verify_saved_context_batch",
    "verify_offscreen",
    "verify_native",
    "verify_event_loop",
    "verify_tasks",
    "verify_stdio",
    "verify_websocket",
    "verify_bindings",
    "verify_objects",
    "verify_snapshots",
    "verify_mcp",
    "verify_external_mcp",
    "verify_editor",
    "verify_engine_preflight",
    "verify_controlled_loop",
    "verify_scene_values",
    "verify_runtime_projects",
    "verify_import",
    "verify_visual",
    "verify_visual_cases",
    "verify_project_files",
    "verify_file_copy",
    "verify_editor_docs",
    "verify_project_preview",
    "verify_preview_workflow",
    "verify_project_workflow",
    "verify_tracing",
    "verify_resource_transaction",
    "verify_resource_batch",
    "verify_scene_sessions",
    "verify_query_replay",
    "verify_session_startup",
    "verify_session_reuse",
    "verify_scene_layout",
    "verify_session_input",
    "verify_gui_imports",
    "verify_engine_jobs",
    "verify_resource_parallel",
    "verify_resource_batches",
    "release_smoke",
]


def private_check(command, log, timeout):
    """Run one gate on an inactive desktop with a kill-on-close owned process tree."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    import win32con
    import win32event
    import win32job
    import win32process

    user = ctypes.WinDLL("user32", use_last_error=True)
    user.CreateDesktopW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    user.CreateDesktopW.restype = wintypes.HANDLE
    user.CloseDesktop.argtypes = [wintypes.HANDLE]
    name = "AgentReleaseCheck_" + str(os.getpid())
    desktop = user.CreateDesktopW(name, None, None, 0, 0x01FF, None)
    if not desktop:
        raise ctypes.WinError(ctypes.get_last_error())
    job = win32job.CreateJobObject(None, "")
    limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    limits["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
    process = thread = None
    try:
        with open(os.devnull, "rb") as null:
            info = win32process.STARTUPINFO()
            info.lpDesktop = name
            info.dwFlags = win32con.STARTF_USESTDHANDLES
            info.hStdInput = msvcrt.get_osfhandle(null.fileno())
            info.hStdOutput = info.hStdError = msvcrt.get_osfhandle(log.fileno())
            for handle in (info.hStdInput, info.hStdOutput):
                os.set_handle_inheritable(handle, True)
            process, thread, _, _ = win32process.CreateProcess(
                command[0],
                subprocess.list2cmdline(command),
                None,
                None,
                True,
                win32con.CREATE_SUSPENDED | win32con.CREATE_NO_WINDOW,
                dict(os.environ),
                str(ROOT),
                info,
            )
            win32job.AssignProcessToJobObject(job, process)
            win32process.ResumeThread(thread)
            if win32event.WaitForSingleObject(process, int(timeout * 1000)) != win32con.WAIT_OBJECT_0:
                raise TimeoutError("Private desktop verification timed out")
            return win32process.GetExitCodeProcess(process)
    finally:
        job.Close()
        if thread:
            thread.Close()
        if process:
            process.Close()
        user.CloseDesktop(desktop)


def inputs():
    files = list((ROOT / "agent/tools").glob("*.py")) + list((ROOT / "agent/workers").rglob("*.gd"))
    files += list((ROOT / "agent/api").glob("*.json"))
    files += list((ROOT / "agent/examples").glob("*.json"))
    files += [ROOT / "agent/workers/preview_override.cfg", ROOT / "agent/LICENSE",
              ROOT / "LICENSE.txt", ROOT / "COPYRIGHT.txt", ROOT / "AUTHORS.md"]
    files += list((ROOT / "agent/docs").glob("*.md"))
    files += list((ROOT / "agent/release").glob("*.md"))
    files += [ROOT / name for name in ("README.md", "README.zh.md", "agent/README.md", "agent/README.zh.md")]
    files += [
        ROOT / name
        for name in [
            "agent/mcp/servers.example.json",
            "agent/mcp/package-lock.json",
            "agent/mcp/package.json",
            "agent/baseline.json",
            "agent/release/version.json",
            "agent/requirements-agent-lock.txt",
            "setup-release.bat",
        ]
    ]
    files += [ROOT / "bin" / name for name in RELEASE_BINARIES]
    hashes = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    for name, path in companion.sources().items():
        hashes["agent/mcp/unified/" + name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def passed_prefix(report, fingerprint):
    """Reuse only consecutive successful gates in the current order."""
    rows = report.get("checks")
    if report.get("inputs_sha256") != fingerprint or not isinstance(rows, list):
        return []
    passed = []
    for name, row in zip(CHECKS, rows):
        if not isinstance(row, dict) or row.get("name") != name:
            break
        if row.get("status") != "passed" or row.get("exit_code") != 0:
            break
        passed.append(row)
    return passed


def release_ready(report, fingerprint):
    return (report.get("status") == "passed"
            and len(passed_prefix(report, fingerprint)) == len(CHECKS)
            and len(report["checks"]) == len(CHECKS))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--resume", action="store_true", help="Keep passed checks only when all tested inputs still match"
    )
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    target = OUTPUT / "verification.json"
    fingerprint = inputs()
    previous = json.loads(target.read_text(encoding="utf-8")) if args.resume and target.exists() else {}
    results = passed_prefix(previous, fingerprint)
    passed = {c["name"] for c in results}
    report = dict(status="running", inputs_sha256=fingerprint, checks=results)
    for name in CHECKS:
        if name in passed:
            continue
        started = time.monotonic()
        print("Checking", name, flush=True)
        log_path = OUTPUT / (name + ".log")
        try:
            with log_path.open("wb") as log:
                command = [sys.executable, str(ROOT / "agent/tools" / (name + ".py"))]
                if name == "verify_resource_transaction":
                    command += ["--editor", str(ROOT / "bin/godot.windows.editor.x86_64.agent_editor.exe")]
                code = private_check(command, log, 300 if name == "verify_offscreen" else 900)
            ok = code == 0
            result = dict(name=name, status="passed" if ok else "failed", exit_code=code)
        except Exception as error:
            result = dict(name=name, status="failed", error=str(error))
        result.update(seconds=round(time.monotonic() - started, 3), log=str(log_path))
        results.append(result)
        target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if result["status"] != "passed":
            report["status"] = "failed"
            target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            raise SystemExit("Release gate failed: " + name + "; inspect " + str(log_path))
    if inputs() != fingerprint:
        raise SystemExit("Release inputs changed during verification. Run the checks again.")
    report["status"] = "passed"
    target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Release regression passed:", len(results), "checks", flush=True)


if __name__ == "__main__":
    main()
