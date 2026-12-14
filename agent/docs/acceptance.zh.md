# 发布验收

[English](acceptance.md) | 简体中文

本清单用于模型客户端及另一台 Windows 机器验收。SDK 回归不能代替这两项检查。带日期的记录、截图和日志放在 Git 外，与被测压缩包及校验文件一起保留。

## 模型客户端

1. 执行 `setup-release.bat --check`、`setup-release.bat --verify` 安装运行包，将 `agent/artifacts/release/mcp-servers.json` 的 `godot-agent` 条目导入客户端。记录客户端版本和模型，不启用诊断模式。
2. 使用带 InputMap 动作和可见移动节点的临时工程，让模型通过Godot Agent MCP 修改并保存，再用 `engine_session_open`、`rendering=true` 打开同一保存结果。
3. 请求图像并让模型描述画面，再发送输入、推进指定帧数并观测。确认客户端将真实 PNG 内容交给模型，只有文件路径或 JSON 摘要不足以通过；将模型描述与实际图片核对。
4. 创建声明状态快照，修改后恢复并观测，核对恢复的属性和像素，随后关闭会话与服务。

保留提示词、相关工具调用、返回图像、模型描述和结果，区分客户端支持问题、模型错误与运行时故障。服务初始化成功不等于验收通过。

## 独立机器

1. 在另一台 Windows x64 机器安装文档要求的 Python、Node 和显卡驱动。只传递 ZIP 和校验文件，不复制源码、旧 `.venv`、缓存或生成配置。
2. 核对 SHA-256，解压到含空格的可写路径，执行 `setup-release.bat --check`、`setup-release.bat --verify`；Python 安装应通过 `--no-index` 使用随包 wheel。
3. 确认生成路径属于本机，启动编辑器并重复模型客户端流程，或明确记录模型验收仍是独立待办。
4. 关闭并重新打开服务，再次自检。记录驱动、运行库、路径及防护软件问题；程序被隔离时按文档恢复步骤处理。

## 证据记录

记录包版本、源码提交、ZIP SHA-256、系统/CPU、Python/Node 版本、GPU/驱动、解压路径、客户端/模型和命令退出码。附安装日志、`agent/artifacts/release/smoke.json`、图像和各步骤的通过/失败/未运行状态。失败时提供复现步骤及源文件是否变化。

另见[发布准备](release.zh.md)、[安装与恢复](../release/README.zh.md)及[会话边界](sessions.zh.md)。公开发布元数据必须对应被测提交和压缩包。
