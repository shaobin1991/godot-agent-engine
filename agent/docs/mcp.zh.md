# Godot Agent MCP 接入

[English](mcp.md) | 简体中文

通过一个 STDIO 服务连接工程编辑、运行会话与图像反馈。Node 启动内部 Python 进程并通过私有管道调用引擎工具。客户端只配置 `godot-agent`。

## 安装与配置

- 运行包用户执行 `setup-release.bat --verify`，从 `agent/artifacts/release/` 选择 `mcp-servers.json` 或 [Codex 配置](codex.zh.md)。运行包已包含 MCP 程序。
- 源码用户按[构建指南](../README.zh.md)准备同级的 Godot Agent MCP 0.1.0 和编辑器。替换[配置示例](../mcp/servers.example.json)中的绝对路径。若两个仓库不相邻，验证脚本可通过 `GODOT_AGENT_MCP_DIR` 定位 MCP 工程。
- 停用旧的编辑和运行服务条目，重新加载客户端。只操作可信本地工程。编辑直接写入指定工程，会话加载已保存的副本，后续编辑需重新打开会话。
- 只设置 `GODOT_PATH` 时可使用 17 个工程工具。配置 `GODOT_AGENT_ROOT` 后需要配套编辑器和 Python 环境，默认共 32 个工具。诊断模式共 41 个工具。
- 上述数量包含无需启动编辑器的 `list_project_files`。0.1.0 安装包也包含相同的 17 个工程工具：默认共 32 个工具，启用诊断后共 41 个。

## 运行工具

默认启用的 15 个运行工具包括：`engine_session_open/call/control`、`project_preview/close/status/refresh`、`engine_publish_resource`、`engine_resource_transaction/recover/batch`、`engine_job_submit/control/result`及`engine_trace_events`。

旧实验夹具、独立对象、版本查询和固定UI回归工具，需要显式运行`node build/index.js --diagnostics`。它额外启用9个工具：`engine_version`、`engine_objects`、`fixture_state`、`fixture_set`、`snapshot_create/restore/release`、`apply_change`和`ui_preview`；只有此模式启动独立原生服务。默认配置不启用它。真实场景的快照与恢复仍可通过默认的`engine_session_call`使用。

原生适配器提供单文件 `.tscn`/`.tres` 发布工具 `engine_publish_resource`，以及支持二进制 `.res`、导入依赖、恢复和 PCK 打包的资源集合工具 `engine_resource_transaction` / `engine_resource_recover`。输入、写入协调和边界参见[资源发布](resources.zh.md)。

在引擎根目录运行 `.venv\Scripts\python.exe agent/tools/verify_unified_mcp.py`，对照 [Godot MCP](https://github.com/Coding-Solo/godot-mcp) 和运行层的工具定义，并验证单连接编辑、输入、截图与回滚。完整检查需要诊断构建，追加 `--install` 可只测默认流程。


## 编辑与反馈的关联追踪

使用工程工具编辑明确指定的可信工程，然后在原生适配器调用 `project_preview_status` 和 `project_preview_refresh`。刷新成功前，已有预览保持为旧快照；导入或场景验证失败会保留最后发布的副本。刷新导入使用独立的编辑器可执行文件、编辑器配置目录和应用数据、缓存、临时目录，不共享用户正在运行的编辑器配置。每次导入需要复制可执行文件；这不是运行不可信脚本的沙箱。

原生工具接受可选的 `trace_id`（1–64 个 ASCII 字母、数字、`_` 或 `-`），同一工作流可重复使用。`engine_trace_events` 返回阶段、请求、原生调用和耗时元数据，不记录参数、资源文本或图像内容。使用 `next_cursor` 继续读取。日志仅在当前进程保留 512 条事件，过期或其他进程的游标会明确报错。追踪不会改变工具返回值。工程编辑工具不会自动继承运行层的关联标识。

`verify_project_workflow.py` 验证上游场景编辑和保存、旧预览检测、刷新后的像素变化、发布冲突、失败导入保留和恢复。它验证离线工程操作，不验证接管已打开的 GUI 编辑器。`verify_tracing.py` 验证关联、游标边界、内容隐私，以及真实资源验证期间引擎查询仍能响应。

同一个原生适配器通过 `engine_job_submit`、`engine_job_control` 和 `engine_job_result` 提供真实导入、资源事务与捕获。`engine_resource_batch` 收集成员草稿，并显式合成一次事务进行刷新。依赖顺序、取消、进程归属和测量方法见[引擎任务](jobs.zh.md)。

## 真实场景会话

同一原生 MCP 适配器提供 `engine_session_open`、`engine_session_call`、`engine_session_control`。对象/资源生命周期、导出、精确物理步进、声明回滚、2D/3D 捕获和验证命令见[场景会话](sessions.zh.md) · [视觉观测](visual.zh.md) · [快照](snapshots.zh.md)。会话使用私有配置、工程副本和所属进程树；快照不包含 VM 调用栈、接触/求解器缓存、GPU 和外部状态。
