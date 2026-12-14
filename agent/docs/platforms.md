# Host platform backends

English | [简体中文](platforms.zh.md)

Windows and Linux x64 have separate installation workflows. See the [Linux guide](linux.md) for runtime dependencies and verification. macOS support is incomplete.

The Linux development build was exercised on Ubuntu 24.04 x86_64 under WSL 1 with Xvfb and Mesa llvmpipe. Native desktop GPU rendering and Wayland remain unverified.

| Facility | Windows | Linux | macOS |
|---|---|---|---|
| Host file leases | `msvcrt` byte lease | POSIX `flock` | POSIX `flock`; not machine-verified |
| Private paths and environment | AppData/cache/temp | HOME/XDG/temp | HOME/Library-compatible layout; not machine-verified |
| Executable lookup | Windows executable names | LinuxBSD names | macOS names; application-bundle packaging pending |
| Owned worker process trees | Job Object, suspended start and kill-on-close | Child subreaper per worker | Not implemented |
| Native diagnostic service | Implemented and verified | GCC headless build and native transport tests verified in WSL | Shared POSIX implementation; not machine-verified |
| No-show rendered scene sessions | Implemented and verified | Xvfb and OpenGL | Pending |
| Native service build recipe | Visual Studio | GCC/Clang headless profile | Apple toolchain recipe; not machine-verified |
| Full Editor distribution setup | Windows package workflow | Development tarball, online setup | Pending |

`host_platform.py` selects host facilities through the Windows or POSIX adapter. Shared scheduling, resource transactions and session code use those facilities rather than importing native DLLs or file-lock APIs. Windows process ownership lives in `owned_process_windows.py`; `owned_process.py` retains the common process interface, cancellation/deadline loop and output bounds. Resource validation and the diagnostic STDIO client also use owned processes.

File leases exclude independent opens in the same process and competing processes. They remain held until the owning stream closes. POSIX uses `flock`, not process-associated record locks whose release behavior differs when another descriptor closes. These leases coordinate cooperating local writers; they are not a promise about arbitrary network filesystems or uncooperative editors.

Workers get private user data, cache and temporary paths. Linux uses HOME/XDG variables. macOS derives its Library paths from a private HOME under the worker's user-data directory, matching Godot's OS backend. POSIX copies preserve executable permissions. The host naming helper chooses source-build filenames; it does not install a missing binary or construct a macOS application bundle.

On Linux, `owned_process_linux.py` registers a dedicated child subreaper before launching each command. A control socket signals cancellation or owner exit. The supervisor adopts and reaps detached descendants, including children that started new sessions. Process IDs in job logs identify supervisors. Workers clear desktop display variables. Graphical launches get their own Xvfb server with TCP disabled.

Run `python agent/tools/verify_host_platform.py` on each host to check shared imports, file leases, private directories and the ownership boundary. Windows runtime regressions must additionally exercise actual scenes, rendering, cancellation and descendants. POSIX utility checks do not replace those runtime gates; macOS requires an actual macOS environment.

## Native transport backends

`AgentPlatform` provides manual-reset wakeups and bounded waits: Windows uses kernel events and the message queue where required; POSIX uses nonblocking close-on-exec pipes and `poll`, retaining the timeout budget across interrupted waits. TCP exposes read/write interest without leaking socket types into shared dispatch. STDIO uses a backend factory, cancellable pipe threads on Windows and nonblocking descriptors with separate cancellation wakeups on POSIX. Closed consumers and output bounds are explicit failure cases.

`build_native.py` selects the local desktop toolchain. Its diagnostic, renderer-free profile does not replace the full Editor. `verify_native_platform.py --binary PATH --output DIRECTORY` checks the same transport contracts, including an independent WebSocket client.
