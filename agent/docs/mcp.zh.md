# MCP 接入

预构建运行包的安装见[发布指南](release.zh.md)。上游包仍固定为 0.1.1，overrides 选择 SDK 1.32.2 与 Zod 4.6.7；修改时同时更新 npm 锁文件并通过真实集成验证。

[English](mcp.md) | 简体中文

通用工程操作使用 [Coding-Solo/godot-mcp](https://github.com/Coding-Solo/godot-mcp)。精确发布版本声明在 [package.json](../mcp/package.json)，传递依赖及完整性摘要记录在 [package-lock.json](../mcp/package-lock.json)。上游服务作为依赖安装，实现代码不复制进引擎模块。

## 安装与配置

安装包含 npm 的 Node.js 20 或更高版本（锁定依赖树的要求），按[构建与使用](../README.zh.md)构建配套编辑器，再从仓库根目录执行：

```powershell
npm ci --prefix agent/mcp --ignore-scripts
.venv\Scripts\python.exe agent/tools/build_editor.py
.venv\Scripts\python.exe agent/tools/verify_external_mcp.py
```

将 [servers.example.json](../mcp/servers.example.json) 的条目复制到 MCP 客户端配置，把每处 `C:/path/to/godot-agent-engine` 替换为仓库绝对路径，再按客户端要求重启或重新加载。本仓库不会自动修改全局客户端配置。

`godot` 条目通过 Node 启动已固定版本的上游服务，`GODOT_PATH` 指向我们的配套编辑器。纯原生服务程序不能代替它：上游工程工具执行 GDScript 操作，需要编辑器构建。

示例配置和集成检查统一使用完整的 `.agent_editor.exe`，通用工程操作默认选择它。预览导入和渲染也使用完整编辑器，保持版本及资源、物理模块一致。现有客户端配置需要更新 `GODOT_PATH` 并重载服务后才会切换编辑器。

如需手动启动服务，先将 `GODOT_PATH` 设为编辑器绝对路径，再运行：

```powershell
npm start --prefix agent/mcp
```

MCP 使用 STDIO，仅在终端启动不会发出工具调用。`verify_external_mcp.py` 提供真实 MCP 客户端进行集成检查。

## 服务职责

| 服务条目 | 职责 |
|---|---|
| `godot` | 上游工程工具，包括 `get_project_info`、`create_scene`、`add_node` 和 `save_scene` |
| `godot-agent-runtime` | 补充真实场景会话、受控执行/截图、资源验证发布、任务、预览及追踪；默认15个工具 |

扩展使用Python MCP SDK，负责所属会话、任务和预览进程；普通启动不拉起独立诊断服务。上游工具启动各自的编辑器/运行进程；两个服务不共享活动对象句柄或场景模型。预览需要显式刷新，会话需要重新打开，才能消费之后保存的源码变更。

## 默认与诊断工具

默认15个工具包括：`engine_session_open/call/control`、`project_preview/close/status/refresh`、`engine_publish_resource`、`engine_resource_transaction/recover/batch`、`engine_job_submit/control/result`及`engine_trace_events`。通用创建和编辑继续使用开源MCP。

旧实验夹具、独立对象、版本查询和固定UI回归工具，需要显式运行`agent/tools/mcp_server.py --diagnostics`。它额外启用9个工具：`engine_version`、`engine_objects`、`fixture_state`、`fixture_set`、`snapshot_create/restore/release`、`apply_change`和`ui_preview`；只有此模式启动独立原生服务。默认配置不启用它。真实场景的快照与恢复仍可通过默认的`engine_session_call`使用。

真实工程流程为：上游保存修改，扩展在隔离会话里打开该场景，注入输入/推进帧，查询选定状态并获取PNG，必要时恢复声明状态。`release_smoke.py`在同一个场景上使用两个服务，并验证上游添加的节点进入会话；结果返回选定属性和图像，不传回整个场景树。工具集成与是否必须改内核是两个独立问题。

上游服务会写入工具参数指定的工程路径，应作为可信本机编辑工具配置和使用。它不继承原生适配器的预览副本隔离或对象策略。

原生适配器提供单文件 `.tscn`/`.tres` 发布工具 `engine_publish_resource`，以及支持二进制 `.res`、导入依赖、恢复和 PCK 打包的资源集合工具 `engine_resource_transaction` / `engine_resource_recover`。输入、写入协调和边界参见[资源发布](resources.zh.md)。

## 验证与升级

`verify_external_mcp.py` 通过 MCP SDK 初始化上游服务，检查工具发现及定制编辑器版本，查询临时工程、创建 2D/3D 场景、添加带属性节点并另存副本，再由引擎重载核对，包括三维刚体。不存在的工程必须被拒绝。临时工程及报告均位于已忽略的 `agent/artifacts/`。

此检查只覆盖实际调用的工程流程，不代表全部上游工具、编辑器图形自动化或任意 Godot 工程均已兼容。原生扩展继续通过 `verify_mcp.py` 及其他[验证脚本](validation.zh.md)检查。

升级依赖时修改精确版本，用 npm 重新生成锁文件，并在使用新版本前重跑集成检查。`node_modules` 不进入 Git。上游服务及安装的依赖保留各自许可证声明。

## 编辑与反馈的关联追踪

使用上游工具编辑明确指定的可信工程，然后在原生适配器调用 `project_preview_status` 和 `project_preview_refresh`。刷新成功前，已有预览保持为旧快照；导入或场景验证失败会保留最后发布的副本。刷新导入使用独立的编辑器可执行文件、编辑器配置目录和应用数据、缓存、临时目录，不共享用户正在运行的编辑器配置。每次导入需要复制可执行文件；这不是运行不可信脚本的沙箱。

原生工具接受可选的 `trace_id`（1–64 个 ASCII 字母、数字、`_` 或 `-`），同一工作流可重复使用。`engine_trace_events` 返回阶段、请求、原生调用和耗时元数据，不记录参数、资源文本或图像内容。使用 `next_cursor` 继续读取。日志仅在当前进程保留 512 条事件，过期或其他进程的游标会明确报错。追踪不会改变工具返回值。上游 MCP 是独立服务，不会自动继承关联标识。

`verify_project_workflow.py` 验证上游场景编辑和保存、旧预览检测、刷新后的像素变化、发布冲突、失败导入保留和恢复。它验证离线工程操作，不验证接管已打开的 GUI 编辑器。`verify_tracing.py` 验证关联、游标边界、内容隐私，以及真实资源验证期间引擎查询仍能响应。

同一个原生适配器通过 `engine_job_submit`、`engine_job_control` 和 `engine_job_result` 提供真实导入、资源事务与捕获。`engine_resource_batch` 收集成员草稿，并显式合成一次事务进行刷新。依赖顺序、取消、进程归属和测量方法见[引擎任务](jobs.zh.md)。

## 真实场景会话

同一原生 MCP 适配器提供 `engine_session_open`、`engine_session_call`、`engine_session_control`。对象/资源生命周期、导出、精确物理步进、声明回滚、2D/3D 捕获和验证命令见[真实场景会话](sessions.zh.md)。会话使用私有配置、工程副本和所属进程树；快照不包含 VM 调用栈、接触/求解器缓存、GPU 和外部状态。
