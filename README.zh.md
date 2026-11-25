# Godot Agent Engine

[English](README.md) | 简体中文

面向编程 Agent 的实验性 Godot 定制引擎。通过结构化调用、受控执行和图像反馈，让 Agent 能查询引擎、修改实验状态、检查结果并处理失败。模型规划与对话由外部 Agent 宿主提供，本项目负责引擎侧的执行与反馈。

## 已实现的 AI / Agent 改造

| 改造 | 当前实现 |
|---|---|
| 引擎服务化 | C++ 原生 `AgentMainLoop`，通过 CLI 启动 headless 常驻服务；空闲时等待事件，请求或任务完成时唤醒；诊断任务支持有界队列、状态查询和协作取消 |
| 后台任务与并发查询 | 在现有 MCP 适配器中提交真实导入、资源事务和渲染任务。两个 worker 并行处理独立工程，同一工程串行执行，支持有界排队、依赖、取消、截止时间和进程树清理。 |
| 统一远程调用 | TCP、STDIO、WebSocket 共用 JSON-RPC 校验和分派，支持请求 ID、批量请求、通知及明确的错误响应 |
| 受控引擎接口 | 从实际 ClassDB 导出元数据，按白名单生成接口描述和 C++ 调用包装，检查类型、默认参数和方法签名 |
| 受控对象操作 | 创建独立的 `Node`/`Node2D`，检查与修改白名单属性，管理父子关系并释放子树；进程内句柄拒绝失效或其他实例的引用，错误信息定位失败操作 |
| MCP 接入 | Coding-Solo/godot-mcp 提供通用工程工具，Python 薄适配器提供原生引擎查询、受控对象、实验快照、组合操作及隔离预览 |
| 编辑反馈与追踪 | 上游场景编辑通过新鲜度检查、候选导入和像素验证进入刷新流程。刷新失败保留旧副本；有界请求追踪关联原生工具阶段，不记录资源内容。 |
| 资源事务 | 同批准备最多八个 `.tscn`/`.tres`/二进制 `.res` 修改，经完整编辑器导入和验证，保留已有 UID，协调写入方并恢复中断的发布。可选 PCK 打包包含声明及导入依赖，并独立重载验证。 |
| 实验快照与失败回滚 | 使用 PackedScene 保存和恢复隔离的两节点实验状态；组合操作失败后恢复状态并释放快照 |
| 按需离屏渲染 | 独立 OpenGL 工作进程将 固定 UI 或隔离副本中的 2D 工程场景渲染到视口纹理，无需在屏幕上展示结果；关闭自动渲染循环，由请求显式触发绘制；同一次 MCP 响应返回 PNG 与状态，并核对图像摘要 |
| 预览副本管理 | 检查构建能力和源文件新鲜度，使用隔离副本导入与运行；完整刷新先验证候选副本，失败时恢复旧副本，运行缓存与发布副本分离 |

各进程的引擎调用在各自主线程执行。原生诊断 worker 逐个执行任务；MCP 任务调度器并行运行独立引擎进程，工程租约保护资源发布。

## 使用

Agent 扩展目前面向 Windows x64。构建需要 Visual Studio C++ 工具链、Windows SDK 和 Python；完整命令、原生服务调用、MCP 接入及图像预览见 **[构建与使用说明](agent/README.zh.md)**。

当前上游基线统一记录在 [agent/baseline.json](agent/baseline.json)。升级基线时重新构建和运行回归。

## 实现入口

- [modules/agent_runtime/](modules/agent_runtime/)：原生服务、传输、白名单绑定、任务和实验快照。
- [agent/tools/](agent/tools/)：构建、生成器、RPC 客户端、MCP 适配器和验证脚本。
- [agent/workers/](agent/workers/)：能力探针与图像工作进程。
- [验证工程生成器](agent/tools/verification_project.py)：在已忽略的产物目录准备预览与刷新检查所需的临时场景。
- [MCP 接入](agent/docs/mcp.zh.md)：已固定版本的上游工程工具与原生扩展配置。
- [引擎任务](agent/docs/jobs.zh.md)：真实导入、资源事务与捕获的有界调度和取消。
- [受控对象 API](agent/docs/objects.zh.md)：方法、属性类型、归属、生命周期与错误。
- [实现架构](agent/docs/architecture.zh.md)：调用路径、线程与进程边界，以及状态和资源如何流动。
- [验证说明](agent/docs/validation.zh.md)：回归命令和检查范围。

## 当前范围

ClassDB 生成绑定覆盖白名单中的只读单例调用，另有受控对象 API 支持独立的 Node/Node2D 图结构及指定属性。快照仍只覆盖两节点实验，不包含自有对象图或完整游戏状态。固定 UI 可独立验证。

当前离屏渲染使用隐藏的原生 OpenGL drawable；显式启用的 Agent 策略从启动到退出阻止引擎窗口显示或激活，需要受支持的 Windows 图形驱动。原生服务当前不提供活动工程编辑、单步物理、完整场景恢复或模型规划器。资源集合租约协调 Agent 写入方；任意 GUI 读取方或写入方不在多文件一致性保证内。工程预览实例化可信场景后禁用其处理，不提供模拟推进或应用专用的状态构造。

## 上游与许可

本项目基于 [Godot Engine](https://github.com/godotengine/godot)，保留其源码历史、[许可证](LICENSE.txt)与[版权声明](COPYRIGHT.txt)。Godot 的通用功能和文档见[官方文档](https://docs.godotengine.org/)。Agent 层的原始许可证见 [agent/LICENSE](agent/LICENSE)。

本项目独立维护，与 Godot Foundation 无隶属关系。
