# Godot Agent Engine 0.1.0-alpha.2

[English](README.md) | 简体中文

面向可信本地工程的 Windows x64 开发者预览版。包内包含编辑器、原生 Agent 服务、Python 工具、固定版本的 Node MCP 工具和 Python 离线依赖，无需自行编译 Godot。

## 安装与检查

先安装 **Python 3.12 x64（含 Python Launcher）**、**Node.js 20 或更新版本**，并确保 Windows OpenGL 显卡驱动可用。解压到可写目录；配置生成后保留目录位置，因为 MCP 配置包含绝对路径。不要放在只读系统目录中。

在解压目录运行：

```powershell
.\setup-release.bat --check
.\setup-release.bat --verify
```

第一条检查包内文件摘要及环境；第二条创建 `.venv`，从包内离线依赖安装，生成 `agent/artifacts/release/mcp-servers.json`，并执行真实 MCP 检查。示例会修改和重载临时场景、注入输入并推进物理帧、获取像素变化的 PNG，再验证恢复。报告及图片在 `agent/artifacts/release/`。

把生成文件里的两个服务条目复制到MCP客户端配置并重新加载。脚本不修改全局配置。版本查询使用上游`get_godot_version`；默认扩展提供15个补充工具，可通过`engine_session_control`管理会话，配置可信场景后用`project_preview_refresh`和`project_preview`获取画面。9个旧诊断工具需要显式`--diagnostics`。本地自检通过SDK客户端执行，不代表具体模型宿主已接收图像。

双击 `bin/godot.windows.editor.x86_64.agent_editor.exe` 使用普通图形编辑器。包内不含游戏导出模板；`.agent` 是原生适配器使用的独立服务程序。

## 选择自己的工程

创建 `agent/local.json`，填写绝对路径：

```json
{"preview_project":"C:/Projects/MyGame","preview_scene":"res://main.tscn"}
```

未配置时，工具自动生成独立示例工程。详细说明见 [MCP 接入](../docs/mcp.zh.md)、[场景会话](../docs/sessions.zh.md)与[资源发布](../docs/resources.zh.md)。运行包保留 `agent/docs/` 布局。

## 范围与恢复

- 首版支持 Windows x64 和可信本地代码；不包含模型、连接现有编辑器、手机宿主接入、macOS/Linux 发行包或导出模板。
- 图像采集仍需要 Windows 图形会话和 OpenGL 驱动；隐藏渲染不是不依赖图形后端。
- 快照恢复声明的场景状态，不包含 VM 栈、GPU 状态、外部服务或所有 autoload。隔离副本不是不可信代码沙箱；上游 MCP 工程工具会直接修改调用者指定的工程路径。
- 正式存档与临时预览状态分开保存；与 GUI 编辑器同时写工程前，先阅读资源事务边界。
- 程序被隔离时，请检查防护软件记录。脚本不自动恢复、不添加排除项，也不通过换路径绕过检测。
- 摘要检查失败时重新解压。替换包前关闭 MCP 服务；保留旧包用于回退。换目录后重建环境并重新生成配置，不复制旧 `.venv`。

上游基线为 Godot 4.7.2 stable，可执行文件尚未进行代码签名。`release-manifest.json` 记录源码来源、逐文件摘要、回归检查和包版本。ZIP 旁的 `.zip.sha256` 可用于核对可信渠道获得的文件；摘要不等于发布者签名。

Godot 与第三方声明在 `LICENSE.txt`、`COPYRIGHT.txt`；Agent 代码许可在 `agent/LICENSE`，Node 依赖的声明保留在各包目录。本项目独立维护，与 Godot Foundation 无隶属关系。
