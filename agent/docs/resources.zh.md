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

使用与资源集合事务共享的工程租约，并按目标路径取得租约，协调本工具的写入。在已忽略的 `agent/artifacts/resource-transactions/` 下复制工程源码及相关导入缓存。子进程还使用临时 Windows 数据与缓存目录，将常规 `user://` 写入与原游戏存档分开。在副本内解析最多 256 个依赖，加载候选资源，在同目录保存后再次加载。依赖缺失、引擎错误或超时都会拒绝修改；操作结束后清理候选工程。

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

## 资源集合、二进制资源与打包

多 Agent 显式收集草稿并统一调度刷新可使用 `engine_resource_batch`，参见[引擎任务](jobs.zh.md#显式资源批次)。

`engine_resource_transaction(project_path, changes, package=false)` 同批准备 1–8 个修改。每项包含 `resource`、`content`，以及可选的 `expected_sha256` 和 `encoding`。路径和预期哈希含义与上文相同。`encoding` 默认是 `utf8`；已有二进制 `.res` 内容使用 `base64`。每个资源解码后不超过 2 MiB。替换时通过编辑器资源加载器保留原 UID，新资源分配不同的 UID。验证引用时，所有候选资源都已就位，包括同一事务内新建的依赖。

完整编辑器在独立配置、数据和缓存目录中导入候选工程，再由 ResourceLoader 与 ResourceSaver 加载、保存、重载整个集合。返回资源类型、UID、依赖路径、打包文件哈希和编辑器可执行文件哈希。`editor_docs_seeded` 表示私有配置收到原生文档快照，不表示复用工程导入缓存。仅发布验证后的资源文件，源工程导入缓存保持不变。

设置 `package=true` 时，PCKPacker 收集声明的依赖闭包（最多 256 个资源）、导入重映射、导入产物及资源/类缓存。第二个引擎进程在空工程挂载 PCK，核对文件哈希并加载根资源。返回位于已忽略的 `agent/artifacts/resource-sets/packages/` 下的本地 PCK 路径和哈希；按需保留或清理这些产物。不推断脚本动态加载和任意应用文件；这是资源级打包，不是平台游戏导出。

资源集合的准备与验证可以并行。工程租约保护源快照，并将发布与遵守协议的单文件写入串行化。发布前源版本发生变化时，基于最新副本重新导入/验证，任务截止时间内最多三次。目标文件的预期哈希仍须匹配，冲突修改会失败而非覆盖。每次尝试分别记录诊断日志，最后的目录通过 `logs` 返回。每个文件替换是原子的，整个集合并不是文件系统级的一次原子替换。需要一致多文件视图时，应关闭 GUI 写入方和读取方。引擎验证与 PCK 重载使用同一个独立候选副本，不读取发布中间状态。

替换源文件前，工具将原文件备份和恢复日志刷入已忽略的 `agent/artifacts/resource-sets/`。普通发布失败会回滚整个集合。进程中断会留下 prepared 日志，并阻止后续 Agent 写入；调用 `engine_resource_recover(project_path)` 执行回滚。恢复时核对当前文件与修改前后哈希，拒绝覆盖无关编辑或使用损坏备份。保留日志、处理报告的外部冲突后再重试。prepared 日志存在时不要删除事务存储。这是进程中断恢复，不保证突然断电或文件系统损坏后仍可恢复。

```powershell
.venv\Scripts\python.exe agent/tools/verify_resource_batch.py
```

验证使用真实二进制资源、同批依赖和导入纹理像素，独立重载 PCK 的属性与引用，注入第二个文件替换失败，强制退出发布进程，再验证恢复、外部编辑拒绝和 MCP 调用。

重试准备只在同一个事务的私有目录内复用。每轮依据当前完整输入清单同步候选：源文件须SHA-256相同才复用，变化文件重新复制，额外生成的源文件移除；仅 .tscn/.tres/.res 输入变化时可保留Godot导入缓存。复用前对照导入后的快照检查导入产物哈希与生成的 .import/.uid 元数据，并核对关联源文件哈希；缓存字节变化会使复用失效。只保留已核验的 .godot/imported 产物与匹配的生成源元数据，其余编辑器/UID索引删除后重新生成。其他输入变化会清空缓存。每轮仍使用全新私有编辑器配置执行导入及资源加载/保存/重载验证，完整源版本和目标哈希发布保护保留，验证结果不复用。事务结束后丢弃候选状态。`candidate_preparation` 返回已完成同步的复制/复用字节及文件数，不代表端到端加速保证。
