# Godot Agent Engine · Linux x64

[English](linux.md) | 简体中文

Linux 开发包适用于可信本地工程。以下流程面向 Ubuntu 24.04 x86_64，使用 Python 3.12、Node.js 20+ 和 npm。首次安装需要联网下载 Python 和 Node 依赖。

## 安装预编译包

先安装 Node.js 和 npm，使用普通用户在压缩包所在的可写目录执行以下命令。

```sh
sudo apt install python3.12-venv xvfb xauth mesa-utils libgl1 libgl1-mesa-dri libxrandr2 libxi6 libxcursor1 libxinerama1 libxrender1 libxkbcommon0 libfontconfig1
tar -xzf godot-agent-engine-linux-x86_64.tar.gz
cd godot-agent-engine-linux-x86_64
python3.12 agent/tools/setup_linux.py --verify
```

把 `agent/artifacts/linux/mcp-servers.json` 生成的 `godot-agent` 配置合并到客户端，重启后先调用 `get_godot_version`，再用 `{"operation":"list"}` 调用 `engine_session_control`。设置过 `GODOT_AGENT_ARTIFACT_ROOT` 时，配置位于指定目录下的 `linux/`。

安装器检查文件哈希、创建本地虚拟环境并安装锁定版本的依赖。传入 `--verify` 才会验证进程清理、OpenGL、编辑器导入与物理、原生通信、MCP 编辑、画面捕获及快照回放。

## 无桌面渲染

每个渲染会话使用独立的 Xvfb 显示器，通过 X11 和 OpenGL 绘制，无需登录桌面。用 `xvfb-run -a glxinfo -B` 检查驱动，Mesa llvmpipe 使用 CPU 渲染。纯逻辑会话使用 `--headless`，不能截图。也可在 X11 桌面直接打开编辑器。当前验收不覆盖 GPU 加速和 Wayland。

## 从源码构建

将 `godot-agent-engine` 与 `godot-agent-mcp` 的完整源码检出到同级目录。在上述运行依赖之外还需编译器和开发库。以下命令从引擎仓库根目录运行。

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

打包命令会先在临时目录做全新安装验证，通过后将压缩包写到 `agent/artifacts/linux-package/`。包中包含编辑器、原生诊断服务和 MCP 构建产物，不含导出模板、个人工程和本地环境。
