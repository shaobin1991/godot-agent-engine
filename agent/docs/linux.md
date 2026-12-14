# Godot Agent Engine · Linux x64

English | [简体中文](linux.zh.md)

Use the Linux development package for trusted local projects. This workflow targets Ubuntu 24.04 x86_64, Python 3.12 and Node.js 20+ with npm. Initial setup downloads Python and Node dependencies.

## Install from a tarball

Install Node.js and npm first. Run the following in a writable directory containing the archive. Use a regular user account.

```sh
sudo apt install python3.12-venv xvfb xauth mesa-utils libgl1 libgl1-mesa-dri libxrandr2 libxi6 libxcursor1 libxinerama1 libxrender1 libxkbcommon0 libfontconfig1
tar -xzf godot-agent-engine-linux-x86_64.tar.gz
cd godot-agent-engine-linux-x86_64
python3.12 agent/tools/setup_linux.py --verify
```

Merge the generated `godot-agent` entry from `agent/artifacts/linux/mcp-servers.json` into your client and restart it. Call `get_godot_version`, then `engine_session_control` with `{"operation":"list"}`. If you set `GODOT_AGENT_ARTIFACT_ROOT`, look under its `linux/` directory instead.

The installer checks file hashes, creates a local virtual environment and installs locked dependencies. With `--verify` it tests process cleanup, OpenGL, editor import and physics, native transports, MCP editing, frame capture and snapshot replay. A successful installation alone does not run these checks.

## Rendering without a desktop

Each rendered session runs on a separate Xvfb display with X11 and OpenGL. A desktop session is optional. Test the driver with `xvfb-run -a glxinfo -B`. Mesa llvmpipe uses the CPU. Logic-only sessions run with `--headless` and cannot capture pixels. The editor can also be launched directly on an X11 desktop. Hardware acceleration and Wayland are outside this test profile.

## Build from source

Use full source checkouts of `godot-agent-engine` and `godot-agent-mcp` in sibling directories. In addition to the runtime packages above, install the compiler and development libraries. Run these commands from the engine repository.

```sh
sudo apt install build-essential git pkg-config libx11-dev libxcursor-dev libxinerama-dev libgl1-mesa-dev libglu1-mesa-dev libasound2-dev libpulse-dev libudev-dev libxi-dev libxrandr-dev libxext-dev libxrender-dev libxfixes-dev libxkbcommon-dev libfontconfig-dev libdbus-1-dev libspeechd-dev
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r agent/requirements-build.txt -r agent/requirements-agent.txt -r agent/requirements-test.txt
npm --prefix ../godot-agent-mcp ci --ignore-scripts
npm --prefix ../godot-agent-mcp run build
python agent/tools/build_native.py
python agent/tools/build_editor.py
python agent/tools/package_linux.py
```

The packaging command verifies a fresh installation before writing the archive under `agent/artifacts/linux-package/`. It includes the editor, diagnostic service and MCP build. It excludes export templates, project data and local environments.
