# Godot Agent Engine 0.1.0

[English](README.md) | 简体中文

[文档目录](../docs/README.zh.md)

面向可信本地工程的 Windows x64 运行包，基于 Godot 4.7.2，支持离屏渲染、精确步进和任务调度。包内包含图形编辑器、Godot Agent MCP、原生诊断程序及离线依赖。

## 包含的工作流程

- 用 Godot Agent MCP 完成通用工程编辑，再把保存结果放入隔离的运行会话。
- 注入动作或指针输入，按指定帧数推进，并恢复声明的场景状态，便于重复实验。
- 按顺序返回选定状态、布局信息和真实 PNG 像素；支持按区域裁剪图像。
- 通过源文件检查、导入验证和事务恢复，验证并发布资源修改。
- 执行可取消且负责清理的后台任务。`GODOT_AGENT_ARTIFACT_ROOT` 可将运行产物放到安装目录外专用的空目录绝对路径；仍有待恢复事务时，应保留该目录。

快照、渲染和启动超时的适用范围见[场景会话](../docs/sessions.zh.md)。

## 安装与检查

先安装 **Python 3.12 x64（含 Python Launcher）**、**Node.js 20 或更新版本**，并确保 Windows OpenGL 显卡驱动可用。解压到可写目录；配置生成后保留目录位置，因为 MCP 配置包含绝对路径。不要放在只读系统目录中。

在解压目录运行：

```powershell
.\setup-release.bat --check
.\setup-release.bat --verify
```

第一条检查包内文件摘要及环境；第二条创建 `.venv`、离线安装 Python wheel，在 `agent/artifacts/release/` 生成 JSON、Codex TOML 配置与首条提示词，并在 `agent/artifacts/client-example/` 准备可编辑工程。随后运行 SDK 的编辑、输入、PNG 和恢复自检，报告及图片保留在本地。

Codex 用户按[配置、审批和首条提示词指南](../docs/codex.zh.md)操作，提示词在 `agent/artifacts/release/first-prompt.zh.txt`。已有示例修改会保留，出错时可[导出诊断包](../docs/support.zh.md)。

将 `codex-mcp.toml` 或 `mcp-servers.json` 中的 `godot-agent` 条目合并到客户端配置并重新加载。安装器保留全局配置。自检通过后，用首条提示词确认客户端能显示 PNG，并检查示例计数器能否从 4 恢复到 0。

双击 `bin/godot.windows.editor.x86_64.agent_editor.exe` 使用普通图形编辑器。包内不含游戏导出模板；`.agent` 是原生适配器使用的独立服务程序。

## 选择自己的工程

创建 `agent/local.json`，填写绝对路径：

```json
{"preview_project":"C:/Projects/MyGame","preview_scene":"res://main.tscn"}
```

未配置时，工具自动生成独立示例工程。详细说明见 [MCP 接入](../docs/mcp.zh.md)、[场景会话](../docs/sessions.zh.md)与[资源发布](../docs/resources.zh.md)。运行包保留 `agent/docs/` 布局。

## 范围与恢复

- 仅运行可信的本地工程。工程编辑工具会直接写入指定目录。运行会话使用独立副本，不连接已打开的编辑器。
- 图像采集仍需要 Windows 图形会话和 OpenGL 驱动；隐藏渲染不是不依赖图形后端。
- 快照恢复声明的场景状态，不包含 VM 栈、GPU 状态、外部服务或所有 autoload。
- 正式存档与临时预览状态分开保存；与 GUI 编辑器同时写工程前，先阅读资源事务边界。
- 程序被隔离时，请检查防护软件记录。脚本不自动恢复、不添加排除项，也不通过换路径绕过检测。
- 摘要检查失败时重新解压。替换包前关闭 MCP 服务；保留旧包用于回退。换目录后重建环境并重新生成配置，不复制旧 `.venv`。

上游基线为 Godot 4.7.2 stable，可执行文件尚未进行代码签名。`release-manifest.json` 记录源码来源、逐文件摘要、回归检查和包版本。ZIP 旁的 `.zip.sha256` 可用于核对可信渠道获得的文件；摘要不等于发布者签名。

Godot 与第三方声明在 `LICENSE.txt`、`COPYRIGHT.txt`；Agent 代码许可在 `agent/LICENSE`，Node 依赖的声明保留在各包目录。本项目独立维护，与 Godot Foundation 无隶属关系。
