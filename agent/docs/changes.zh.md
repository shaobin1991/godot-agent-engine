# 相对原版 Godot 的改动

[English](changes.md) | 简体中文

Godot Agent Engine 0.1.0 基于 Godot 4.7.2。下表按工程工具、运行服务和原生模块说明各层职责。

## 继续复用的能力

Godot 提供图形编辑器、命令行、场景与资源 API、输入模拟和渲染接口。Godot Agent MCP 沿用 [Coding-Solo/godot-mcp](https://github.com/Coding-Solo/godot-mcp/tree/1209744fad78f3998f98c7394fd0f6ef50da5281) 的编辑工具。引擎仓库固定的 0.1.1 版本仅用于兼容性测试。

## 为 Agent 新增的工作流程

Godot Agent MCP 在同一连接提供 **17 个工程工具和 15 个运行工具**。0.1.0 安装包包含相同工具；普通启动不拉起独立诊断服务，显式启用诊断后会额外提供 9 个工具。配置见 [MCP 接入](../docs/mcp.zh.md)。

| 流程 | 本项目新增的内容 |
|---|---|
| 隔离运行会话 | 私有工程副本、用户数据和所属进程；带类型的场景/资源句柄；动作与指针输入；明确推进指定帧数并恢复声明状态。 |
| 开发上下文 | 有界读取运行属性与关联布局；不实例化目标场景地读取源场景继承/实例覆盖；通过源哈希和会话版本检查防止过期修改。 |
| 状态与视觉观测 | 一次顺序请求中推进帧数、采样选定状态/布局并返回真实 PNG。支持完整图像、像素区域和 Control 目标截图；截图不推进物理帧。 |
| 资源发布 | 明确导出运行态修改，最多同批准备八个资源变更，经编辑器导入验证、保留 UID、检查源版本并恢复中断发布。预览刷新失败时保留旧副本。 |
| 任务与并发 | 有界排队、依赖、取消、截止时间与清理；独立进程可重叠执行工作，冲突资源写入排队。这不代表单个进程内的 SceneTree 操作变成并行。 |
| 本地安装 | 离线 Python 依赖、固定 Node 依赖、MCP 配置生成、文件校验及端到端自检；运行产物可放到安装目录外。 |

实现分布在 [Python 工具](../tools/)与 [GDScript worker](../workers/)中，结合公开 API 和下文的原生扩展。具体操作边界见[场景会话](../docs/sessions.zh.md)、[引擎任务](../docs/jobs.zh.md)和[资源事务](../docs/resources.zh.md)。

## 实际修改的原生源码

相对[记录的上游基线](../baseline.json)，原生新增代码位于 `modules/agent_runtime/`；对现有引擎文件的接入修改限定在下表列出的文件中。

| 源码位置 | 已实现的改动 |
|---|---|
| [平台后端](../../modules/agent_runtime/agent_platform.h) | 构建时选择 Windows 或 POSIX 事件与原生 STDIO/TCP 实现；Linux 的进程管理和 Xvfb 渲染由 Python 工具层负责。 |
| [AgentSceneTree](../../modules/agent_runtime/agent_scene_tree.cpp) | 在完整原生迭代之间处理请求，控制帧推进，并协调声明状态与输入快照。 |
| [Input](../../core/input/input.h) | 给 `AgentSceneTree` 增加有限的友元访问，在 Input 锁内恢复已验证的动作缓存，避免恢复时合成新的按下/释放边沿。 |
| [Main](../../main/main.cpp)、[声明](../../main/main.h) | 读取实际解析的固定 FPS，供受控会话校验帧驱动配置。 |
| [MainLoop](../../core/os/main_loop.h)、[Windows OS 循环](../../platform/windows/os_windows.cpp)、[LinuxBSD OS 循环](../../platform/linuxbsd/os_linuxbsd.cpp) | 增加显式启用的服务循环分派与事件等待；普通 SceneTree 仍走既有迭代路径。 |
| [Windows 显示服务](../../platform/windows/display_server_windows.cpp)、[Windows OS](../../platform/windows/os_windows.cpp)、[离屏策略](../../modules/agent_runtime/agent_offscreen_windows.h) | Agent 渲染时显式抑制引擎窗口显示、抢焦点、全屏切换和模态弹窗；仍需真实 OpenGL drawable 与显卡驱动。 |
| [资源元数据桥接](../../modules/agent_runtime/agent_resource_info.cpp) | 读取 UID，在无 SceneTree 的读取流程中声明 autoload 名称，不构造运行态 autoload。 |

启用 `--diagnostics` 后，运行服务会启动独立的原生诊断进程，并增加 9 个工具。此时共有 24 个扩展工具。

详见[架构](architecture.zh.md)和[验证说明](validation.zh.md)。

## 编辑器构建差异与限制

编辑器保留 3D、2D/3D 物理、Vulkan 和 OpenGL，关闭 Direct3D 12、ANGLE 和 AccessKit。独立的 `.agent.exe` 只负责诊断，不提供渲染。详见[构建选项](../README.zh.md)。

运行会话在独立进程中打开可信工程副本。快照只能恢复声明的状态，无法撤销外部副作用。
