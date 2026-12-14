# 实现架构

运行包由 `package_release.py` 在串行回归通过后生成，包含两种引擎程序及离线工具依赖，并提供明确文件清单与 SHA-256 文件。`setup_release.py` 先核对解压文件，再安装本地环境、生成配置，不改宿主的全局设置。打包不能代替引擎构建，也不代表模型宿主验收通过；见[发布指南](release.zh.md)。

[English](architecture.md) | 简体中文

## 调用路径

```mermaid
flowchart LR
    Client[AI client] -->|MCP STDIO| Node[Godot Agent MCP]
    Node -->|Project edits| Editor[Godot editor]
    Node -->|Private JSON pipe| MCP[Python runtime]
    MCP -->|Isolated import| Editor
    MCP -->|Sessions and PNG| Visual[Engine workers]
    MCP -.->|Diagnostics| Native[AgentMainLoop]
    RPC[RPC client] -->|TCP / STDIO / WebSocket| Native
```

只有 Node 对客户端提供 MCP。编辑工具写入指定工程，运行进程读取已保存文件并创建隔离副本。会话不共享编辑器中的活动对象。见 [MCP 接入](mcp.zh.md)。

模型与工具选择由外部宿主负责。Python 适配器将工具调用转成引擎请求，管理子进程和预览副本，并将结构化状态或 PNG 返回给 MCP 客户端。

## 原生服务与线程边界

[AgentMainLoop](../../modules/agent_runtime/agent_main_loop.cpp) 由 `--main-loop AgentMainLoop` 显式选择。Windows 运行入口通过 MainLoop 的服务标记选择等待与分派路径；普通 SceneTree 继续使用原来的帧循环。

TCP、STDIO 和 WebSocket 共用 [agent_rpc.cpp](../../modules/agent_runtime/agent_rpc.cpp) 的协议校验与分派。引擎调用在主线程执行；单独的任务线程目前处理可取消的诊断任务。工作线程与请求处理并行，长诊断任务不会阻塞其他客户端的查询。当前只有一个工作线程，队列内任务依次执行，最多容纳 8 个待执行任务和 32 条保留记录。任务接口支持提交、状态查询、统计、协作取消和释放；输入大小也有限制。任务完成与关闭会唤醒服务。该工作线程不执行 SceneTree、资源或渲染调用。

## 受控绑定

[白名单](../api/allowlist.json) 声明允许暴露的单例方法。运行程序通过 `api.metadata` 导出实际 ClassDB 签名；[生成器](../tools/generate_bindings.py) 检查参数、类型和默认值，生成接口描述与编译包装。更换引擎版本或白名单后，需要重新导出并构建。

生成绑定覆盖白名单中的只读单例调用。另一套[受控对象 API](objects.zh.md) 位于 [agent_objects.cpp](../../modules/agent_runtime/agent_objects.cpp)，在主线程管理独立的 Node/Node2D 图结构，使用明确的类与属性策略约束修改。不透明句柄映射到 ObjectID，每次调用通过 ObjectDB 解析；随机命名空间拒绝其他进程的句柄，释放子树时先使后代句柄失效，再删除节点。服务最多拥有 64 个节点，正常关闭时清理。接口不开放任意反射调用或活动工程访问。

MCP 适配器使用 MCP SDK，通过一个 `engine_objects` 工具转发原生对象操作；原生策略和生命周期独立于 MCP。

## 实验状态与回滚

[agent_snapshots.cpp](../../modules/agent_runtime/agent_snapshots.cpp) 将隔离的两节点实验状态保存为 PackedScene。MCP 的组合操作先创建快照，执行修改，在失败时恢复并释放快照。范围限于该实验状态，不包括活动游戏、GPU、物理或外部文件。

## 离屏渲染与资源副本

工程快照在遍历时跳过已排除的元数据目录，包括 `.git`、`.codex` 和 `__pycache__`。纯源文件扫描跳过 `.godot`；包含缓存的扫描保留声明的导入缓存。参与快照的文件仍逐个计算内容哈希并检查解析后的路径边界，继续检测源文件变化与路径重定向。

Windows worker 与预览副本使用原生文件复制的进度回调检查取消，并支持长 Unicode 路径；其他平台保留分块 Python 复制。副本仍相互独立、保留文件元数据，并接受原有的目标/源内容校验；这项优化不共享工程缓存或应用存档。

私有编辑器配置可使用成功导入后捕获的原生文档进行初始化。适配器在内存中最多保留两份不可变快照，每份不超过 16 MiB，按编辑器可执行文件的精确哈希区分。每个 worker 都收到经过校验的私有副本，Godot 还会检查原生文档版本。不共享工程脚本/扩展文档、编辑器设置、应用数据和工程导入缓存。快照缺失或不受支持时照常冷初始化，适配器重启后快照丢失。

[visual_client.py](../tools/visual_client.py) 管理固定 UI 的 OpenGL 工作进程，检查请求状态、修订号、PNG 格式与摘要。无界面服务与使用完整 Editor 的预览渲染器运行在独立进程中。两种预览工作进程均关闭自动渲染循环，收到请求后调用 `RenderingServer.force_draw(false)`。固定 UI 使用设为 `UPDATE_ONCE` 的 SubViewport，读取纹理并编码为 PNG；项目预览读取根视口纹理。Windows 原生 Agent 后台策略从创建开始阻止窗口显示或激活，OpenGL 仍需要受支持的 Windows 图形驱动。图像返回不依赖截图文件中转。

[project_visual_client.py](../tools/project_visual_client.py) 与 [prepare_project_preview.py](../tools/prepare_project_preview.py) 管理一份已配置的工程副本，默认源是由[验证工程生成器](../tools/verification_project.py)准备在已忽略目录中的临时场景。[runtime_projects.py](../tools/runtime_projects.py)也在已忽略的产物目录准备 worker 工程配置，实际 worker 实现保留在源码中。源文件摘要用于识别新鲜度，候选副本通过能力检查、配套编辑器导入及场景渲染后才替换发布副本。失败时保留旧副本，实际渲染使用可丢弃副本，避免运行缓存修改发布资源。

[scene_preview.gd](../workers/scene_preview.gd) 实例化指定 PackedScene，禁用其处理，等待布局通知后读取视口纹理，不包含应用专用的状态构造。场景初始化仍可能执行工程代码，因此接口只面向可信本机工程。

导入使用 `--import`，检查退出、错误和扫描中断。固定服务/UI 工程没有全局脚本类，可初始化空类缓存；已配置的工程副本仍需编辑器导入。无纹理场景也可预览；[导入验证](validation.zh.md) 另外使用小型资源测试工程检查纹理产物。

## Linux 运行时

[LinuxBSD 主循环](../../platform/linuxbsd/os_linuxbsd.cpp)在常规引擎迭代前分派服务请求。暂停时，查询和截图不推进模拟帧，显式步进才进入原生迭代。[工作进程监督器](../tools/owned_process_linux.py)负责管理进程树，图形任务由 Xvfb 提供显示环境。

## Windows 后台渲染

预览导入和渲染统一使用完整 Editor。Agent 渲染器在创建进程前启用 `GODOT_AGENT_OFFSCREEN=1`，原生窗口创建阶段移除可见和激活样式，之后的引擎显示、焦点调用持续被抑制；全屏请求保持窗口模式，原生模态对话框不可用。后台绘制仍使用隐藏的原生 OpenGL drawable，需要受支持的 Windows 图形驱动；不等于使用空渲染器的 `--headless`，也不是不可信代码沙箱。

## 真实引擎任务

现有 MCP 适配器管理有界的双 worker 调度器，将请求关联复制到工作上下文，允许同工程读取任务或不重叠的资源写入并行，冲突任务排队，并在分发前检查保留的依赖结果。每个引擎进程在各自主线程执行 Godot 操作。独立编辑器配置和工程副本隔离任务，共享工程租约保护源文件复制与发布，导入和验证在租约外执行。并行资源集合在源版本变化时重新导入最新工程副本，并重载修改的根资源及其依赖，最多三次尝试；发布与恢复保持互斥。Windows Job Object 在子进程恢复执行前接管挂起的进程，并管理其后续子进程的完成与取消。文件准备使用流式哈希/复制和取消检查；资源提交保护区完成发布或回滚后才报告终态。有界草稿收集器暂存成员修改，不占用 worker 线程；显式 flush 封闭批次，将资源并集交给同一事务并检查捕获的源版本，完成后只清除该批次的脏路径。生命周期见[引擎任务](jobs.zh.md)，恢复边界见[资源发布](resources.zh.md)。

## 真实场景会话

`import_settings.py` 仅在私有副本导入期间暂缓 GUI 资源及声明的 feature 覆盖。公共导入入口恢复原始配置；可能包含 GUI 设置时，在导入配置中检查正常启动。缺失或无效字体/主题在导入、资源事务、预览刷新和会话中仍按失败处理。鼠标输入以有界字典加入动作队列，再作为原生鼠标按钮事件分派，不使用桌面输入自动化。

`AgentSceneTree` 复用原生 STDIO 与 JSON-RPC，在完整的 `Main::iteration()` 之间处理请求。输入在迭代之前送达，使 just-pressed 标记对应本物理帧。小型 `Main::get_fixed_fps()` 访问器用于将实际解析的帧驱动与工程副本物理频率核对，不改变普通 SceneTree 或物理行为。

`scene_sessions.py` 管理已导入的工程副本、私有配置和所属进程树。`runtime_session.gd` 实现明确的对象/资源操作，`scene_values.gd` 检查数据类型。`scene_snapshots.gd` 通过一次原生 Resource 深复制配合 PackedScene、ResourceSaver，保留可变资源共享关系和原始脚本引用。恢复替换声明的节点图，并按代数使旧句柄失效。接口和排除项见[场景会话](sessions.zh.md) · [视觉观测](visual.zh.md) · [快照](snapshots.zh.md)；原有两类预览客户端同样使用私有配置和所属进程树。

动作快照通过 Input 对 AgentSceneTree 的最小友元授权，在原 Input 锁内恢复已验证的动作缓存。按下/释放标记以相对物理/处理帧保存并重新定位，不推进时钟；普通 Input.action_press/release 会产生新边缘，因此不用于快照恢复。原引擎输入行为不变，物理设备状态和事件对象身份仍在声明范围之外。

`scene_layout.gd` 在现有会话请求链路内计算有界 Control 几何，通过原生画布变换、多边形/视口相交及支持的祖先矩形裁剪，分别报告可见性过滤证据。不调用任意对象方法，不刷新延迟布局；未知裁剪与未认证的像素/输入可见性明确返回，无需独立服务或新增原生绑定。

`scene_context.gd` 复用现有对象/属性/布局操作，聚合明确运行态目标、属性类型元数据和有界关联节点，区分运行态与源工程发布。`scene_observation.gd` 对显式推进和选定观测排序，绘制前后验证状态/布局，再生成完整或裁剪图像；`scene_sessions.py` 对嵌套观测图像复用捕获的所属路径/哈希校验。资源重试通过 `transaction_candidate.py` 同步任务内源字节及原生导入缓存，每轮继续完整验证并使用全新私有编辑器配置。

源场景任务复用隔离导入/读取流程，再在无场景树MainLoop中检查SceneState。原生 `AgentResourceInfo.prepare_autoload_metadata` 仅按启动声明阶段登记单例名，拒绝运行SceneTree调用；该读取器不创建运行态autoload。属性级编辑使用scene_property_edits.gd，默认场景快照仍在scene_snapshots.gd。OwnedTemporaryDirectory为worker、任务、会话和事务候选复用有界Windows清理（临时程序/目录锁最多尝试20次，间隔250毫秒；持续失败仍报错）及artifacts规范路径检查。

多场景源读取复用现有saved-scene任务和有界选择列表，共用导入、源版本及总扫描/响应预算。适配器在读取前后检查副本输入一致性，返回前检查原工程版本；原生生成的元数据/缓存与原始输入分别处理。

### 场景导入复用

`session_imports.py` 在导入成功后、写入会话专属配置和启动脚本之前捕获不可变的文件内容。复用时，在工程锁内核对源文件清单和编辑器哈希，将内容写入新的私有目录，随后再次检查源文件。运行进程和用户数据始终独立。缓存仅保存在运行服务进程的内存中。
