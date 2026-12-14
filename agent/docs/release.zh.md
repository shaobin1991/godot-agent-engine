# 制作 Windows 运行包

将 Godot Agent MCP 0.1.0 放在引擎同级目录 `godot-agent-mcp/`，或通过 `GODOT_AGENT_MCP_DIR` 指向其根目录。在该目录运行 `npm ci --ignore-scripts` 和 `npm run build`。回归和打包使用同一组构建文件及许可证。

[English](release.md) | 简体中文

本指南供从源码制作 Windows x64 运行包的维护者使用。下载 ZIP 后请按[安装说明](../release/README.zh.md)操作。

## 构建与打包

版本号由 `agent/release/version.json` 指定。测试版本使用 `0.x.y`，首版标签为 `v0.1.0`。按[构建说明](../README.zh.md)安装锁定依赖，构建编辑器和原生诊断服务。在仓库根目录运行以下命令。

```powershell
.venv\Scripts\python.exe agent/tools/verify_release.py
.venv\Scripts\python.exe agent/tools/package_release.py
```

构建、回归和打包默认写入 `agent/artifacts/`。可在运行上述命令前将 `GODOT_AGENT_ARTIFACT_ROOT` 设为仓库外的专用空目录绝对路径。所有步骤使用同一路径，下文产物位置相对于该目录。

请先提交本地改动，在干净工作区用当前提交构建两个程序。打包会核对程序版本中的提交标识，并检查全部回归项的名称、顺序、退出码与输入指纹。每次打包都重新创建临时依赖目录。

回归检查按顺序执行，首次失败时停止。日志位于 `agent/artifacts/release-checks/`。使用 `--resume` 时，只有输入摘要一致才会复用已通过的检查。

打包程序核对回归输入、下载 Python 依赖并运行 npm 审计。项目脚本和文档从 Git 已跟踪的文件中选取。程序校验 ZIP 的 CRC 和逐文件摘要，将运行包和 SHA-256 文件写入 `agent/artifacts/release-package/`。

## 发布前核对

1. 对照 `release-manifest.json` 核对版本、源码提交和引擎构建，另行检查可执行文件的签名状态。
2. 在新的可写目录解压，执行 `setup-release.bat --verify`，检查编辑、输入、图像和快照恢复。
3. 按[客户端和独立机器验收指南](acceptance.zh.md)验证实际客户端与图形环境。发布说明只列出可复现的能力、安装要求和已知限制。
