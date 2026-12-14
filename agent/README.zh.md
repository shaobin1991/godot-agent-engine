# 构建与使用

使用 Windows x64 运行包请参阅[安装说明](release/README.zh.md)。以下步骤用于从源码构建。

[Linux x64 安装与验证](docs/linux.zh.md)

[文档目录](docs/README.zh.md)

[English](README.md) | 简体中文

项目能力概览见[根 README](../README.zh.md)，当前上游版本和提交见 [baseline.json](baseline.json)。以下命令均在仓库根目录执行。

## 环境与构建

以下命令在仓库根目录执行，需要 Windows x64、Visual Studio 2022 C++ 工具链和 Windows SDK。Python 工具使用独立虚拟环境：

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r agent/requirements-agent-lock.txt
npm ci --prefix agent/mcp --ignore-scripts
npm ci --prefix ../godot-agent-mcp --ignore-scripts
npm run build --prefix ../godot-agent-mcp
.venv\Scripts\python.exe agent/tools/build_editor.py
```

默认MCP模式使用完整编辑器，不需要独立诊断服务。只有运行旧RPC/实验回归或`--diagnostics`时，才另行构建：

```powershell
.venv\Scripts\python.exe agent/tools/build_native.py --bootstrap-bindings
.venv\Scripts\python.exe agent/tools/generate_bindings.py --from-runtime
.venv\Scripts\python.exe agent/tools/build_native.py
```

首次构建先导出目标引擎实际的 ClassDB 元数据，再生成白名单包装并重新编译。不要用其他引擎版本生成的签名冒充本版本接口。

## 验证与 MCP

普通模式只需构建编辑器和同级目录下的 Godot Agent MCP 0.1.0。执行 `.venv\Scripts\python.exe agent/tools/verify_unified_mcp.py --install` 验证单入口。完整回归还需要诊断程序。

```powershell
.venv\Scripts\python.exe agent/tools/verify_native.py
.venv\Scripts\python.exe agent/tools/verify_event_loop.py
.venv\Scripts\python.exe agent/tools/verify_tasks.py
.venv\Scripts\python.exe agent/tools/verify_stdio.py
.venv\Scripts\python.exe agent/tools/verify_websocket.py
.venv\Scripts\python.exe agent/tools/verify_bindings.py
.venv\Scripts\python.exe agent/tools/verify_objects.py
.venv\Scripts\python.exe agent/tools/verify_snapshots.py
.venv\Scripts\python.exe agent/tools/verify_mcp.py
```

客户端只需配置 Godot Agent MCP。工程编辑由 Node 处理，会话和任务由内部 Python 进程管理。配置见 [MCP 接入](docs/mcp.zh.md)。

手动使用 TCP 时，先在一个终端启动服务：

```powershell
.venv\Scripts\python.exe agent/tools/runtime_projects.py
bin\godot.windows.template_debug.x86_64.agent.console.exe --headless --path agent/artifacts/runtime/native --main-loop AgentMainLoop -- --transport tcp --port 9876
```

在另一个终端查询并正常关闭：

```powershell
.venv\Scripts\python.exe agent/tools/rpc_client.py --method engine.info
.venv\Scripts\python.exe agent/tools/rpc_client.py --method object.describe
.venv\Scripts\python.exe agent/tools/rpc_client.py --method godot.class_exists --params-file agent/examples/godot-class.json
.venv\Scripts\python.exe agent/tools/rpc_client.py --method godot.format_unix_time --params-file agent/examples/godot-epoch.json
.venv\Scripts\python.exe agent/tools/rpc_client.py --method server.shutdown
```

预览导入与渲染统一构建完整编辑器：

```powershell
.venv\Scripts\python.exe agent/tools/build_editor.py
.venv\Scripts\python.exe agent/tools/verify_import.py
.venv\Scripts\python.exe agent/tools/verify_visual.py
.venv\Scripts\python.exe agent/tools/verify_visual_cases.py
```

可执行文件固定在仓库 `bin/` 下：原生服务使用 `.agent.exe`，工程工具与预览使用 `.agent_editor.exe`。逻辑检查支持 headless；实际图像捕获需要受支持的 Windows OpenGL 驱动。

## 标准功能编辑器

```powershell
.venv\Scripts\python.exe agent/tools/build_editor.py
```

这个独立构建档位启用默认模块、3D 和真实的 2D/3D 物理，并保留 Agent 能力。产物为 `bin/godot.windows.editor.x86_64.agent_editor.exe` 及对应的 console 启动器。为避免可选 SDK 依赖，该档位关闭 Direct3D 12、ANGLE 和 AccessKit，保留 Vulkan 与 OpenGL。这是常规原生编辑器，不是 .NET 编辑器。

构建命令在打包前验证编辑器导入、场景保存/重载、两种维度的重力与地面碰撞，以及 Agent STDIO 启停。`agent/artifacts/editor/` 下的 ZIP 包含两个可执行文件、许可证、哈希、构建选项和验证结果。临时验证工程仅保存在已忽略的产物目录。游戏导出模板单独构建，不包含在这个编辑器包中。

常规构建验证使用 headless。可选的 `verify_editor.py --graphical` 图形启动检查需要 Windows 图形会话，仅在明确选择时运行。

可运行 `agent/tools/verify_editor.py` 重复检查，无需重新编译。预览导入与渲染使用完整的 `.agent_editor`；`build_visual.py` 仅保留为维护者诊断使用的可选精简构建档位。

维护者可用[构建档位检查](docs/capabilities.zh.md)进行回归诊断。正常 MCP 使用按示例配置选择完整编辑器，不需要额外手动预检。

工程资源的单文件验证与发布见[资源发布](docs/resources.zh.md)。

## 受控对象

原生`object.*` API保留为独立对象诊断，不是默认工程编辑入口；其MCP包装`engine_objects`需要`node build/index.js --diagnostics`。通用编辑使用Godot Agent MCP，真实场景状态使用`engine_session_call`。见[受控对象](docs/objects.zh.md)和[MCP模式](docs/mcp.zh.md)。

## 后台任务与离屏渲染

RPC 方法 `tasks.submit`、`tasks.get`、`tasks.stats`、`tasks.cancel` 和 `tasks.release` 用于管理异步诊断任务。提交时可使用 `agent/examples/tasks-delay.json`，后续通过返回的任务 ID 查询、取消或释放。工作线程与客户端查询并行，队列内诊断任务逐个执行，最多 8 个待执行任务和 32 条保留记录；任务完成后释放记录以回收容量。

预览工作进程按需将画面渲染到视口纹理，通过管道返回 PNG。自动渲染已关闭，启动前启用原生后台窗口策略，阻止窗口显示或激活；仍需要受支持的 Windows OpenGL 驱动。

## 工程场景预览

默认预览场景由脚本生成在已忽略的 `agent/artifacts/verification/preview/` 目录中，不需要外部应用。worker 的工程配置也由客户端自动准备在 `agent/artifacts/runtime/` 中。准备并验证隔离场景预览：

```powershell
.venv\Scripts\python.exe agent/tools/prepare_project_preview.py --import-with-editor
.venv\Scripts\python.exe agent/tools/verify_project_preview.py
.venv\Scripts\python.exe agent/tools/verify_preview_workflow.py
```

MCP 客户端先调用 `project_preview_refresh`，再调用 `project_preview`，传入 `res://` 场景路径及整数尺寸（宽度 64..1920，高度 64..1080）。通过 `project_preview_status` 查询新鲜度，通过 `project_preview_close` 释放工作进程。截图为静态结果：执行可信场景初始化后禁用场景处理。

如需预览另一个可信工程，在已忽略的 `agent/local.json` 中配置：

```json
{"preview_project": "C:/path/to/YourProject", "preview_scene": "res://scenes/main.tscn"}
```

可选的 `preview_workspace` 指定 `agent/artifacts/` 下独立的工作目录名：以小写字母开头，仅含小写字母、数字、下划线和连字符，最多 64 个字符。预览验证会生成独立场景并使用专门的验证工作区，不占用实际工程预览的锁。

相对工程路径以引擎仓库根目录为基准，也可通过 `GODOT_AGENT_CONFIG` 选择另一份本地 JSON 配置。更换源工程或默认场景后需刷新。预览回归脚本显式选用生成的临时工程配置，不依赖本机应用资源。

配套编辑器通过 `--import` 导入候选副本，检查退出、错误、扫描中断和实际场景渲染后才发布；不含纹理的工程同样有效。刷新失败时保留旧发布副本，运行缓存使用可丢弃副本。原工程文件、导入缓存和存档不作为工具的写入目标；工程脚本属于可信代码，不受沙箱隔离。

`agent/artifacts/`、`.venv/`、`bin/` 和导入缓存不提交。调用路径与组件职责见[实现架构](docs/architecture.zh.md)，检查范围见[验证说明](docs/validation.zh.md)。

本项目基于 Godot，独立维护，与 Godot Foundation 无隶属关系。保留上游许可证及版权声明；Agent 层原始许可证见 [LICENSE](LICENSE)。


## Windows 后台渲染

预览 worker 使用配套完整 Editor，在启动前设置 `GODOT_AGENT_OFFSCREEN=1`。显式启用的原生策略从初始化开始阻止引擎窗口显示或激活，不再依赖屏幕外坐标。需要受支持的 Windows OpenGL 驱动；不具备 `OS.has_feature("agent_offscreen")` 的旧二进制会在无界面预检阶段被拒绝，不启动渲染器。运行 `python agent/tools/verify_offscreen.py` 可在主线程恢复前安装窗口事件监控，检查创建、显示、焦点、真实 PNG 像素及退出。本功能不隔离可信工程脚本自行启动的外部应用。

## 真实场景会话

请求图像前，可用会话的 `inspect_layout` 操作获取有界 UI 几何摘要。它报告视口越界、祖先矩形裁剪和可见性过滤，不绘图、不推进帧、不刷新延迟队列。布局是否结算以及最终像素可见性不作认证；支持范围与限制见会话指南。

`context` 为明确目标提供带类型的开发数据和相关布局，可用其会话版本保护 `apply`，需要落到源工程时再明确导出/发布。`observe` 组合有序推进和选定采样，并可按需返回图像；`capture`、`observe.image` 支持明确的根图像像素区域或根视口 Control 目标，完整图像仍可使用。这些操作补充已有编辑工具，不新增服务。

同一原生 MCP 适配器提供 `engine_session_open`、`engine_session_call`、`engine_session_control`。对象/资源生命周期、导出、精确物理步进、声明回滚、2D/3D 捕获和验证命令见[真实场景会话](docs/sessions.zh.md)。会话使用私有配置、工程副本和所属进程树；快照不包含 VM 调用栈、接触/求解器缓存、GPU 和外部状态。

保存源上下文任务支持多个场景共用一次导入和同一源版本。非法目标路径、重复目标及字段/亲属参数格式错误，会在复制或导入工程前拒绝，见[引擎任务](docs/jobs.zh.md)。

离屏场景会话和预览任务支持显式尺寸：每轴最多4096、总像素最多8,388,608，包括3840x1280全景；默认保持小尺寸。图像文件及资源限制见[场景会话](docs/sessions.zh.md)。

受控指针回放支持有界四向滚轮手势及滚动强度，在下一受控帧送达，不残留滚轮按住状态，见[场景会话](docs/sessions.zh.md)。

### 私有 worker 目录

启动客户端前设置 `GODOT_AGENT_WORKER_ROOT`，指向专用空目录（或已由本服务初始化的目录）的绝对规范路径。worker 的编辑器副本、自包含编辑器设置、用户数据、缓存和临时文件放在其中；默认仍为 `agent/artifacts/engine-workers`。拒绝非空且无标记的目录以及重定向路径。worker 退出后保留根目录所有权标记；清理只删除具有匹配所有权令牌的单个 worker，不删除配置根目录或相邻目录。这防止意外清理，不防御具有相同文件系统权限的恶意进程。

该设置不迁移任务结果、资源事务存储、生成的运行工程或预览输出，单靠它不能使整个引擎安装目录只读。这些内容仍需使用各自的输出配置及可写 artifacts 目录。

### 外部运行产物目录

启动适配器前设置 `GODOT_AGENT_ARTIFACT_ROOT`，指向引擎安装目录外专用的空目录绝对路径。生成的服务/预览配置、worker 副本、会话/任务输出、预览快照与日志、资源事务日志都会使用该目录。要求规范路径且祖先目录没有重定向；拒绝非空无标记目录及与安装目录重叠的路径。默认仍为 `agent/artifacts`。若设置了 `GODOT_AGENT_WORKER_ROOT`，它会单独覆盖 worker 副本的位置。

冻结安装时还应设置 `PYTHONDONTWRITEBYTECODE=1`，避免 Python 写入字节码。有意发布编辑结果时，源工程仍需可写。这是运行存储配置；编译产物、构建清单、打包及完整研发测试套件仍使用安装/构建路径，也不对受信任工程脚本提供沙箱。

更换根目录不会迁移旧快照和事务日志。仍有待恢复事务时，应继续使用相同的产物与 worker 根目录。恢复拒绝删除所有权令牌缺失或不匹配的 worker；不含令牌的旧日志会在资源回滚后保留工作目录供人工检查。不要通过删除恢复证据来切换配置。

## 宿主平台后端

共用运行流程通过宿主适配器处理文件锁、私有目录、可执行文件定位及所属进程。Windows 与 Linux x64 支持受控场景会话。Linux 使用独立监督进程回收后代进程，并为图形任务启动独立的 Xvfb 显示器。macOS 暂未完成会话适配。实现与验证边界见[宿主平台状态](docs/platforms.zh.md)。
