# 0.1.0 发布说明

[English](NOTES.md) | 简体中文

Godot Agent Engine 0.1.0 基于 Godot 4.7.2，提供 Windows x64 编辑器和 MCP 运行服务。支持在隔离会话中回放输入、逐帧检查状态并获取截图。环境要求见[安装说明](README.zh.md)。

## 包含内容

- 普通图形编辑器和一个 Godot Agent MCP 入口，包含 17 个工程工具和 15 个运行工具；另有 9 个诊断工具可显式开启。
- 隔离场景会话，支持带类型的上下文、布局检查、动作/指针输入、帧控制、声明状态快照和 PNG 观测。
- 经验证的资源发布、事务恢复、有界任务、取消及独立 worker 并发。
- 离线 Python 依赖、固定 Node 依赖、MCP 配置生成及文件校验。

## 开始使用

- 运行 `setup-release.bat --verify`，使用生成的 `codex-mcp.toml` 或 `mcp-servers.json` 接入客户端。
- 粘贴生成的首条提示词，完成示例的编辑、运行、观测和恢复；配置与审批步骤见 [Codex 接入](../docs/codex.zh.md)。
- 自己的游戏可按[真实工程流程](../docs/real-project.zh.md)验证，反馈问题时导出[诊断 ZIP](../docs/support.zh.md)。

## 已知限制

截图需要图形会话和 OpenGL 驱动。快照只恢复声明的状态。运行服务使用独立进程，不连接已打开的编辑器。程序尚未签名，包内不含 .NET 编辑器和游戏导出模板。
