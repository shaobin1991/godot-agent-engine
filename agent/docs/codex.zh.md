# 使用 Codex 开始开发

[English](codex.md) | 简体中文

使用支持 STDIO MCP 和图像的 Codex 客户端连接 Godot Agent MCP，运行可编辑示例并检查图像。

## 安装与接入

1. 将运行 ZIP 解压到可写目录，安装 Python 3.12 x64（含 Launcher）、Node.js 20+ 和 OpenGL 驱动。
2. 在解压目录运行 `setup-release.bat --verify`，离线安装 Python 依赖并完成 SDK 自检。
3. 将 `agent/artifacts/release/codex-mcp.toml` 中的 `godot-agent` 配置合并到 `~/.codex/config.toml`。停用旧的 Godot 编辑和运行服务，保留其他配置。
4. 重载客户端，使用 CLI 的 `/mcp` 检查 `godot-agent` 是否可用。安装器不会修改全局配置。

## 运行第一个示例

安装器会打印可编辑工程路径，默认位于 `agent/artifacts/client-example`。将 `agent/artifacts/release/first-prompt.zh.txt` 粘贴到 Codex。提示词已填好实际路径，要求模型：

1. 通过Godot Agent MCP 添加标记节点并保存场景。
2. 在带渲染的运行会话中打开该结果，检查标记节点。
3. 截图并创建声明状态快照。
4. 发送输入、推进 3+1 帧，观察矩形移动和 counter 值 4。
5. 恢复快照，核对 counter 为 0、图像恢复，再关闭会话。

应确认模型收到 PNG 内容，而不只是报告文件名。重复安装会保留已有示例修改。需要全新示例时执行：

```powershell
.venv\Scripts\python.exe agent/tools/prepare_client_example.py --output D:/Temp/another-agent-example
```

将输出的工程路径用于提示词。Godot Agent MCP 编辑的是这个临时示例；运行会话另用私有副本。

## 审批与故障

生成配置默认使用 `prompt`。允许编辑或执行前，检查工具及目标工程路径。若非交互模式使用 `never`，需要审批的工具将无法执行。可信自动验收可使用兼容客户端的 `codex exec --approve-for-me`，由客户端审核审批请求，不要同时传 `--sandbox`。不要因此全局关闭权限控制。

旧 CLI 若无法解析现有 Codex 设置，应使用兼容该设置的客户端，不要为修复 MCP 删除无关配置。渲染仍需图形会话与 OpenGL 驱动。大工程除场景启动等待外，也可能需要调高客户端工具期限。

失败时[导出诊断包](support.zh.md)，记录客户端版本和操作步骤。工具契约另见 [MCP 模式](mcp.zh.md)和[会话边界](sessions.zh.md)。
