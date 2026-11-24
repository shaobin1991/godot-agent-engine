# 资源发布

[English](resources.md) | 简体中文

`engine_publish_resource` 在明确指定的可信本地工程中验证并发布单个 `.tscn` 或 `.tres` 文件，使用完整编辑器的 ResourceLoader/ResourceSaver。场景构建可继续使用已固定版本的上游 MCP 工具，在临时工程中生成资源文本后，再交给本工具发布。

| 输入 | 含义 |
|---|---|
| `project_path` | 包含 `project.godot` 的现有本地目录 |
| `resource` | 规范的 `res://` 路径，父目录必须已存在 |
| `content` | 非空资源文本，最多 2 MiB |
| `expected_sha256` | 替换时提供当前文件 SHA256；null 或省略表示只能新建文件 |

工具拒绝隐藏路径、目录穿越、备用数据流、Windows 保留设备名及重定向目标。复制的源文件必须位于工程内且没有链接；工程不能与事务工作目录重叠。

返回结果包含修改前后文件哈希、编辑器哈希、资源类型、UID 和依赖路径。发布的是 Godot 保存后的文本，格式可能与输入不同。替换时保留已有资源 UID，即使提交的文本省略了它；新文件分配新 UID，避免复制文本造成资源身份重复。

## 验证与发布

按目标路径取得租约，协调本工具的写入。在已忽略的 `agent/artifacts/resource-transactions/` 下复制工程源码及相关导入缓存。子进程还使用临时 Windows 数据与缓存目录，将常规 `user://` 写入与原游戏存档分开。在副本内解析最多 256 个依赖，加载候选资源，在同目录保存后再次加载。依赖缺失、引擎错误或超时都会拒绝修改；操作结束后清理候选工程。

发布前再次核对工程源码和编辑器哈希。在目标旁写入验证后的字节、刷新数据，再通过重命名替换目标。验证失败、冲突或替换失败时保留原目标并清理临时文件；其他文件和导入缓存不会发布。

仅用于可信工程和可信资源文本，验证过程中可能运行工程或工具代码；工程副本不构成代码沙箱。发布前关闭目标的其他写入方，包括 GUI 编辑器。租约协调本工具，独立程序仍可能与最后的文件操作竞争，或在之后覆盖结果。

当前是单文件事务，尚不包含多资源联合提交、崩溃或断电恢复、增量导入、活动编辑器会话同步及通用原生资源句柄。原生受控对象与工程资源仍然分开。

## CLI 与验证

```powershell
.venv\Scripts\python.exe agent/tools/resource_transaction.py --project C:/projects/example --resource res://world.tscn --content-file C:/changes/world.tscn --editor bin/godot.windows.editor.x86_64.agent_editor.exe
```

以上命令新建文件；替换现有文件时添加 `--expected-sha256 <current-file-hash>`。MCP 工具使用仓库内固定的 `.agent_editor.exe` 路径。

```powershell
.venv\Scripts\python.exe agent/tools/verify_resource_transaction.py --editor bin/godot.windows.editor.x86_64.agent_editor.exe
```

验证脚本生成临时工程，创建及替换场景和资源，由真实引擎重载核对内容，检查已有/缺失依赖和非法路径，注入租约冲突、源文件并发修改及发布失败，并通过 MCP SDK 调用工具。工程本体与报告均留在已忽略的产物目录。
