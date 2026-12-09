# Host platform backends

English | [简体中文](platforms.zh.md)

The architecture targets Windows, Linux and macOS hosts. Windows x64 remains the only host with full scene-session regression coverage and a package setup workflow; publication still requires the release gates. Shared-module importability is not proof that scene sessions, rendering or native transports work on another host.

| Facility | Windows | Linux | macOS |
|---|---|---|---|
| Host file leases | `msvcrt` byte lease | POSIX `flock` | POSIX `flock`; not machine-verified |
| Private paths and environment | AppData/cache/temp | HOME/XDG/temp | HOME/Library-compatible layout; not machine-verified |
| Executable lookup | Windows executable names | LinuxBSD names | macOS names; application-bundle packaging pending |
| Owned worker process trees | Job Object, suspended start and kill-on-close | Not implemented | Not implemented |
| Native diagnostic service | Implemented and verified | GCC headless build and native transport tests verified in WSL | Shared POSIX implementation; not machine-verified |
| No-show rendered scene sessions | Implemented and verified | Pending | Pending |
| Native service build recipe | Visual Studio | GCC/Clang headless profile | Apple toolchain recipe; not machine-verified |
| Full Editor distribution setup | Windows package workflow | Pending | Pending |

`host_platform.py` selects host facilities through the Windows or POSIX adapter. Shared scheduling, resource transactions and session code use those facilities rather than importing native DLLs or file-lock APIs. Windows process ownership lives in `owned_process_windows.py`; `owned_process.py` retains the common process interface, cancellation/deadline loop and output bounds. Resource validation and the diagnostic STDIO client also use owned processes.

File leases exclude independent opens in the same process and competing processes. They remain held until the owning stream closes. POSIX uses `flock`, not process-associated record locks whose release behavior differs when another descriptor closes. These leases coordinate cooperating local writers; they are not a promise about arbitrary network filesystems or uncooperative editors.

Workers get private user data, cache and temporary paths. Linux uses HOME/XDG variables. macOS derives its Library paths from a private HOME under the worker's user-data directory, matching Godot's OS backend. POSIX copies preserve executable permissions. The host naming helper chooses source-build filenames; it does not install a missing binary or construct a macOS application bundle.

Worker launch is explicitly refused on hosts without an implemented owned-process-tree backend. This is an implementation gap, not a claim that Linux or macOS cannot provide the capability. There is no fallback to an unowned process, process-group-only cleanup, visible windows or another platform's executable. The native module selects Windows or POSIX sources at build time. Enabling it on Linux/macOS does not establish rendered sessions or trusted-project worker ownership.

Run `python agent/tools/verify_host_platform.py` on each host to check shared imports, file leases, private directories and the ownership boundary. Windows runtime regressions must additionally exercise actual scenes, rendering, cancellation and descendants. POSIX utility checks do not replace those runtime gates; macOS requires an actual macOS environment.

## Native transport backends

`AgentPlatform` provides manual-reset wakeups and bounded waits: Windows uses kernel events and the message queue where required; POSIX uses nonblocking close-on-exec pipes and `poll`, retaining the timeout budget across interrupted waits. TCP exposes read/write interest without leaking socket types into shared dispatch. STDIO uses a backend factory, cancellable pipe threads on Windows and nonblocking descriptors with separate cancellation wakeups on POSIX. Closed consumers and output bounds are explicit failure cases.

`build_native.py` selects the local desktop toolchain. Its diagnostic, renderer-free profile does not replace the full Editor. `verify_native_platform.py --binary PATH --output DIRECTORY` checks the same transport contracts, including an independent WebSocket client. CLI fixtures do not establish the still-pending POSIX trusted-project ownership contract.
