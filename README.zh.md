# Godot Agent Engine

[English](README.md) | 简体中文

**基于 Godot 的 AI 原生游戏引擎，为 AI Agent 提供更全面的引擎能力，让游戏开发与验证更高效。**

[快速开始](#start) · [文档目录](agent/docs/README.zh.md) · [源码构建](agent/README.zh.md) · [性能测量](agent/docs/benchmarks.zh.md)

[参与贡献](agent/docs/contributing.zh.md) · [版本说明](agent/release/NOTES.zh.md) · [MIT 许可](LICENSE.txt) · [第三方声明](COPYRIGHT.txt)

## 更全面的引擎能力

Godot Agent Engine 基于 Godot 4.7.2，保留完整的图形编辑器。一个 MCP 连接复用 Godot Agent MCP 的工程编辑工具，并加入场景、资源和运行时工作流。引擎改动集中在普通 MCP 调用无法控制的完整迭代、物理帧步进、运行状态恢复和离屏捕获。开发者可以继续在编辑器中工作；Agent 可在独立的工程副本中运行游戏，通过工具控制和检查结果，无需操作桌面界面。

**从场景文件追踪到实际画面。** Agent 可以检查节点继承关系和属性覆盖，读取运行时节点状态与 UI 布局，再对照同一帧的渲染结果，定位问题来自资源配置、运行逻辑还是界面布局。

**从一次运行到可重复测试。** Agent 可以注入输入、控制物理模拟、保存场景快照，再从同一起点尝试不同操作。开发版还支持按固定帧间隔录制动画，便于检查连续变化。

**从资源修改到验证发布。** Agent 可以将资源导入、场景预览和打包安排为有依赖关系的任务。引擎在写回前检查资源依赖和源文件版本，支持中断恢复。开发者可以沿同一条调用记录查看阶段耗时和运行错误。

### 运行时控制与视觉反馈

| 能力 | 实现与效果 |
| --- | --- |
| [精确步进与输入](agent/docs/sessions.zh.md) | 原生 `AgentSceneTree` 在完整引擎迭代之间等待指令。动作、鼠标和滚轮事件在下一步前送达；暂停期间查询和截图不推进物理帧。 |
| [离屏渲染与布局检查](agent/docs/visual.zh.md) | 在同一帧读取属性、控件布局和实际像素。可选完整视口、局部区域或指定控件。 |
| [状态快照与回滚](agent/docs/snapshots.zh.md) | 恢复节点图、声明属性、共享资源关系、动作输入和刚体运动状态；还支持恢复 Timer 倒计时及暂停状态。 |
| [场景查询与属性来源](agent/docs/modules.zh.md) | 检查运行节点和父级布局，读取源场景的继承关系与实例覆盖。开发版可按类型、分组和名称组合筛选。 |

### 工程隔离与资源管理

| 能力 | 实现与效果 |
| --- | --- |
| [隔离运行](agent/docs/sessions.zh.md) | 每个会话使用独立的工程副本、用户数据和缓存。 |
| [资源事务与打包](agent/docs/resources.zh.md) | 每批最多验证 8 项变更，保留已有资源 UID，支持中断恢复。可将声明的依赖打入 PCK，再启动独立引擎进程挂载并验证加载。 |

### 接口与诊断

- **[统一 MCP 入口](agent/docs/mcp.zh.md)**：一个服务包含 17 个工程工具和 15 个运行时工具；另有 9 个诊断工具可显式开启。
- **[原生通信](agent/docs/architecture.zh.md)**：MCP 仍是客户端唯一入口；按需启动的原生诊断进程属于 MCP 内部组件，不是第二个 MCP 服务。它通过 STDIO、TCP 和 WebSocket 提供同一组 JSON-RPC 2.0 方法，空闲时等待事件唤醒。
- **[API 绑定生成](agent/tools/generate_bindings.py)**：根据 ClassDB 签名和白名单生成调用代码与接口描述。开发版覆盖 10 个只读方法，可查询类继承、实例化能力、方法和信号。
- **[调用追踪](agent/docs/modules.zh.md)**：用同一个 `trace_id` 关联多次调用，通过 `engine_trace_events` 查看阶段耗时，并结合会话日志定位运行错误。

[相对上游 Godot 的源码改动](agent/docs/changes.zh.md) · [验证方法](agent/docs/validation.zh.md)

## 更高效的开发与验证

引擎把查询与汇总留在 Godot 内，减少 MCP 往返和重复传输；导入缓存与任务调度则减少重复工作、提高独立任务吞吐量。下面是已记录的实测数据，具体环境、样本和限制见[性能测量](agent/docs/benchmarks.zh.md)。

| 工作负载 | 基线 | 优化后 | 实测变化 |
| --- | --- | --- | --- |
| 统计 100 个子节点中的敌人 | 分页读取，4 次调用、14,748 字节、44.32 ms | 引擎内计数，1 次调用、292 字节、10.67 ms | 响应文本减少 98%，耗时中位数减少 76% |
| 批量统计四种条件 | 分别查询，4 次调用、1,166 字节、44.86 ms | 引擎内单次遍历，1 次调用、279 字节、10.88 ms | 调用数减少 75% |
| 重复检查未变化画面 | 2 次调用，传输 717 字节 PNG，42.20 ms | 1 次调用，不重复传图，20.29 ms | 状态仍返回，图像只回传元数据 |
| 复用未变化的工程导入 | 完整导入 18.11 秒 | 命中缓存 10.10 秒 | 打开耗时减少 44% |
| 并行导入独立工程副本 | 串行 0.096 项/秒 | 双 worker 0.161 项/秒 | 吞吐量达到 1.67 倍 |

前三项来自 Windows x64 开发版的受控场景；后两项来自 Godot Agent Engine 0.1.0。它们衡量特定工作流，不代表每类操作都更快。普通添加节点并保存场景的对照中，原版 Godot 与上游 MCP 的中位数为 632 ms，本项目为 624 ms，样本范围重叠，不能据此声称常规编辑普遍加速。

任务调度最多同时运行两个 worker；依赖和冲突写入会排队，同一场景内的操作保持串行。资源导入、预览和打包只有在任务依赖允许时才会并行。

<a id="start"></a>

## 快速开始

运行包包含 Godot 编辑器和 Godot Agent MCP。安装 Python 3.12 和 Node.js 20+，将运行包解压到可写目录，在解压根目录运行对应自检命令。

**[Windows x64 · ZIP](agent/release/README.zh.md)** 需要 Python Launcher 和 OpenGL 驱动，支持离线安装。

```powershell
.\setup-release.bat --verify
```

**[Linux x64 · tar.gz 开发包](agent/docs/linux.zh.md)** 需要 npm、Python venv、Xvfb、xauth 和 OpenGL 依赖。首次安装需要联网。

```bash
python3.12 agent/tools/setup_linux.py --verify
```

### 连接 MCP 客户端

1. 在 `agent/artifacts/` 下找到生成的配置。Windows 使用 `release/mcp-servers.json` 或 `release/codex-mcp.toml`；Linux 使用 `linux/mcp-servers.json`。
2. 将 `godot-agent` 条目合并到客户端配置并重新加载。
3. 调用 `get_godot_version` 确认编辑器版本，再用 `{"operation":"list"}` 调用 `engine_session_control`。没有活动会话时应返回 `"sessions": []`。

**仅运行可信工程。** 运行时会话使用独立副本；工程编辑工具会直接修改所选工程。

## 兼容性与限制

- **Windows x64**：已提供编辑器、运行服务和 ZIP 安装包。截图通过隐藏的 OpenGL 窗口生成，仍需要图形会话。
- **Linux x64**：开发版 tar.gz 已在 WSL 1 的 Ubuntu 24.04 x86_64 上通过 Xvfb 和 Mesa llvmpipe 验证，可无桌面运行；原生桌面 GPU 渲染和 Wayland 尚未验证。
- **macOS 与其他架构**：暂无经过验证的运行包。[平台支持与回放测试](agent/docs/platforms.zh.md)
- **运行时**：纯逻辑 `--headless` 会话不返回图像；快照只恢复已声明的状态。[场景会话说明](agent/docs/sessions.zh.md)
- **发行包**：编辑器未签名，不含 .NET 编辑器和游戏导出模板。[构建选项](agent/README.zh.md)

## 参与贡献

请在对应组件的仓库中提交可复现的问题或改进建议。[参与贡献](agent/docs/contributing.zh.md) · [版本说明](agent/release/NOTES.zh.md)

## 许可

本项目基于 [Godot Engine](https://github.com/godotengine/godot)，保留其[许可证](LICENSE.txt)和[第三方声明](COPYRIGHT.txt)。Agent 层许可见 [agent/LICENSE](agent/LICENSE)，上游版本与提交记录在 [agent/baseline.json](agent/baseline.json)。

本项目独立维护，与 Godot Foundation 无隶属关系。
