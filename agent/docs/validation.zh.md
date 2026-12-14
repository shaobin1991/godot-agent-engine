# 验证

`verify_unified_mcp.py` 对照上游和运行层的工具定义，验证原版模式 17 项、配套模式 32 项、诊断模式 41 项，并在单个连接上完成编辑和运行检查。下文的 15 和 24 只统计运行层。

`verify_mcp.py`在禁止启动诊断服务时检查默认15工具、拒绝9个旧工具，再单独验证显式诊断模式的24工具。固定UI、实验benchmark和原生查询追踪回归显式选择诊断模式。`release_smoke.py`通过上游编辑保存一个场景，再用默认扩展打开该结果，检查真实输入、截图和setter失败回滚，不依赖实验工具。

`verify_release.py` 串行执行发布回归，先在非活动桌面验证原生窗口不显示。`verify_unified_mcp.py --install` 支持解压后的运行包，通过真实 MCP 客户端检查工程编辑、受控输入与步进、PNG 变化和恢复。打包要求当前输入的回归通过；干净目录、另一台机器及模型宿主验收分别记录，见[发布指南](release.zh.md)。

[English](validation.md) | 简体中文

检查命令在仓库根目录执行，构建和依赖安装见[使用说明](../README.zh.md)。当前源码基线见 [baseline.json](../baseline.json)。

## 后台执行

`verify_release_tools.py` 验证 Codex TOML 路径、环境与 Unicode，保留已编辑示例并拒绝无主目录，同时检查诊断隐私、脱敏、大小/数量限制和禁止覆盖。[真实工程流程](real-project.zh.md)用于夹具之外的接入验证，工程专用脚本与结果保留在仓库之外。

图像检查优先使用离屏视口截图，逻辑检查使用 `--headless`。常规验证不展示编辑器或游戏窗口，不占用焦点。需要确认初始化、截图和退出全过程都不展示窗口；将 OpenGL 窗口移到桌面之外，不足以证明启动时不会闪现。尚未确认时，图像检查保留为待验证，继续独立的 headless 检查。

执行前检查所调用的辅助脚本和构建脚本。`verify_editor.py` 默认使用 headless 执行启动、导入、物理和 Agent 检查，`build_editor.py` 沿用该默认行为。可选的 `python agent/tools/verify_editor.py --graphical` 图形启动检查单独运行，仅在明确要求时选择。Headless 成功退出或空白图像不能代替真实渲染像素证据。

`verify_offscreen.py` 在恢复渲染器主线程前安装按进程过滤的 Windows 事件监控，检查直到退出的窗口创建、显示、焦点事件及可见性，并独立核对 PNG 像素。预览 worker 使用显式启用的原生后台策略，仍需要受支持的 Windows 图形驱动；候选版本首次验证应在非活动桌面中执行，确认不会显示后再用于常规桌面。

## 检查范围

| 检查 | 入口 | 验证内容 |
|---|---|---|
| 能力预检 | `verify_engine_preflight.py` | 原生服务与完整编辑器的类/物理差异、已构建时的可选精简档位、非法要求、缺失与未验证模板 |
| 标准编辑器 | `verify_editor.py` | 导入与纹理产物、场景保存/重载、真实 2D/3D 重力和地面碰撞、Agent STDIO 启停 |
| 临时工程生成 | `verify_runtime_projects.py` | 配置生成与可重复性、保留已有设置、预览工作区隔离及非法工作区拒绝 |
| 原生服务 | `verify_native.py`、`verify_event_loop.py`、`verify_tasks.py` | 协议边界、生命周期、事件唤醒、正常帧路径、任务队列与取消 |
| 传输一致性 | `verify_stdio.py`、`verify_websocket.py` | STDIO/TCP/WebSocket 响应、断连、关闭与错误处理 |
| 绑定 | `verify_bindings.py` | 实际签名、白名单、类型、默认参数及生成结果一致性 |
| 上游 MCP 集成 | `verify_external_mcp.py` | SDK 工具发现、定制编辑器选择、场景创建/编辑/保存/重载及不存在工程的拒绝 |
| 编辑反馈与追踪 | `verify_project_workflow.py`、`verify_tracing.py` | 上游编辑/保存、刷新后的真实像素变化、失败保留、追踪关联/游标、独立导入环境和并发查询响应 |
| 资源集合 | `verify_resource_transaction.py`、`verify_resource_batch.py` | 真实保存/重载、二进制 UID 保留、同批/导入依赖、独立 PCK 加载、冲突、回滚与真实发布进程中断恢复 |
| 真实引擎任务 | `verify_engine_jobs.py`、`verify_resource_parallel.py`、`verify_resource_batches.py` | 同工程并行导入与资源修改、源版本重验、显式草稿刷新、批次脏集合隔离、冲突写入互斥、取消不影响并行任务、依赖发布与渲染、有界记录、取消/过期、所属子进程、源文件保留、原生不显示事件与本地测量 |
| 受控对象 | `verify_objects.py` | 三种传输、严格属性类型、图结构约束、失效/外部句柄、对象上限恢复与关闭清理 |
| 快照与 MCP | `verify_snapshots.py`、`verify_mcp.py` | 实验状态恢复、工具发现、严格参数及组合失败回滚 |
| 图像 | `verify_visual.py`、`verify_visual_cases.py` | PNG 与 MCP 数据一致、重复状态、像素检查及非法输入 |
| 导入 | `verify_import.py` | 首次/无变更导入、纹理产物、正常退出及损坏资源诊断 |
| GUI 导入准备 | `verify_gui_imports.py` | 默认/feature 覆盖字体、带引号及不带引号的覆盖键、任务/事务/会话/预览刷新、配置恢复、缺失字体拒绝、旧快照保留与离屏生命周期 |
| 私有文件复制 | `verify_file_copy.py` | 内容/元数据、副本独立、长 Unicode 路径、源缺失报错、取消及部分复制清理 |
| 原生文档复用 | `verify_editor_docs.py` | 二进制哈希区分、有界不可变快照、真实冷/预置导入、缓存未重写、私有设置/存档、修改隔离及清理 |
| 工程快照扫描 | `verify_project_files.py` | 源文件/缓存/导入产物清单、目录剪枝、内容变化、新增/删除、取消及重定向路径边界 |
| 工程预览 | `verify_project_preview.py`、`verify_preview_workflow.py` | 独立场景、像素/尺寸、源工程保护、进程清理、新鲜度及五种刷新失败恢复 |

脚本均位于 `agent/tools/`。预览检查在已忽略的产物目录生成独立临时工程，不需要外部应用资源。检查产生的日志、报告和图像保存在忽略的 `agent/artifacts/`。

`benchmark_minimal.py` 提供小规模查询与 MCP 组合操作计时。运行结果只代表该机器和负载，不能据此推断真实资源导入、渲染或物理性能。

## 运行报告

验证脚本将本地报告写入已忽略的 `agent/artifacts/`。执行日志、截图和按日期记录的结果摘要均不进入 Git。源码、构建选项或资源变化后，应重新运行对应检查。

实际图像检查需要图形会话；静态 PNG 不证明持续帧性能，两节点快照也不证明完整游戏回滚。

## 真实场景会话

`python agent/tools/verify_session_input.py` 另外检查默认字体冷导入、异常后的副本配置恢复、原生 Button 按下／保持／释放、帧内保持按键时的移动顺序、显式JSON按钮编号1..3的整数掩码及正确释放、关闭时有界等待音频播放实例释放、鼠标输入校验及快照边界、源保持和无显示／抢焦点窗口。测试在托管临时工程中使用仓库已有字体。

同一原生 MCP 适配器提供 `engine_session_open`、`engine_session_call`、`engine_session_control`。对象/资源生命周期、导出、精确物理步进、声明回滚、2D/3D 捕获和验证命令见[真实场景会话](sessions.zh.md)。会话使用私有配置、工程副本和所属进程树；快照不包含 VM 调用栈、接触/求解器缓存、GPU 和外部状态。

`python agent/tools/verify_scene_layout.py` 使用默认适配器、不启动诊断服务，验证批量 Control 越界/裁剪、Camera2D/CanvasLayer 变换、旋转几何与负缩放、局部嵌套视口、不支持的裁剪、暂停读取不执行延迟回调、过期/无效目标、遍历/输出预算与源隔离；发布门禁已包含此项。通用场景不代表模型宿主验收、最终像素可见性或 token 收益。

会话、调度及并行资源任务的清理检查为直接调用和该项 MCP 子进程使用同一个独立验证目录；崩溃恢复则直接核对其日志登记的所属路径，保留生产路径校验。检查严格断言所属目录清空，失败时保留该目录；不把其他客户端的目录变化计入本轮。运行 `python agent/tools/verification_workers.py` 可独立验证该隔离机制。

`verify_transaction_candidate.py` 检查重试输入复用、导入器/验证器写入后的候选重建、源变化和代码变化清缓存。`verify_resource_parallel.py` 增加资源打包重试，保留共享依赖、冲突、取消和合并后重载检查。`verify_development_workflow.py` 验证上下文驱动创建/编辑/发布、旧版本拒绝、精确有序观测、区域/目标裁剪像素等价、headless拒图和推进后失败；两项新检查已接入发布门禁。模型宿主与token验收单独保留。

`verify_authoring.py` 检查已保存源场景继承/实例覆盖、资源/类型元数据、不实例化目标及初始化正对照、源哈希和显式发布；并覆盖属性范围的失败/别名/紧凑数组恢复、无法恢复的setter/已释放目标错误，确认默认scene范围仍严格。

verify_owned_directories.py注入暂态/永久Windows占用错误，验证最终清理、外部父目录拒绝和其他异常传播。开发上下文回归同时检查不构造单例时仍能编译autoload引用，并带运行态初始化正对照。

verify_saved_context_batch.py比较单查/合查保存值与来源哈希，检查总预算、无效/过期/缺失选择及不返回半份结果，并在真实导入/读取路径注入副本输入改写，要求拒绝且原始源文件不变。
同时断言非法单场景/批量参数在创建worker前失败，通过MCP确认这些错误不启动引擎进程，并实际读取合法Unicode目标、null/默认字段和边界亲属数量。

`python agent/tools/verify_large_capture.py`检查尺寸/类型/总像素预算边界，并通过MCP实际采集3840x1280图像，核对RGB区域像素、物理/逻辑帧不推进及源保持。

输入检查还覆盖四向滚轮按下/释放事件对与强度、原生ScrollContainer滚动、同时保持的鼠标掩码、待送达输入的快照拒绝，以及MCP共享队列上限。

### 场景导入复用

`verify_session_reuse.py` 通过统一 MCP 连接比较完整导入和复用的打开时间。检查第 12 帧的状态和 PNG 哈希、纹理变化引发的重新导入、源文件隔离、容量限制及关闭清理。耗时写入产物目录下的 `session-reuse.json`，仅供本机对照。


运行 `python agent/tools/verify_query_replay.py` 验证节点筛选、过期版本拒绝、三种 Timer 状态、录制帧序列与快照恢复后的 APNG 哈希一致性。

## Linux x64

按 [Linux 指南](linux.zh.md)安装或构建运行包。打包脚本先在新目录执行 `setup_linux.py --verify`，通过后才生成压缩包。检查最终压缩包时，解压到另一目录后再次运行相同命令。

- `verify_linux_workers.py --rendering` 验证断连、取消、超时和脱离原会话的后代进程清理。两个并发 OpenGL 探针必须使用不同的显示器。
- `verify_editor.py` 验证普通编辑器启动、场景加载、资源导入以及 2D、3D 物理。原生通信由 `verify_native_platform.py` 验证。
- `verify_unified_mcp.py --install` 验证工程编辑、输入、步进、图像返回和恢复。`verify_query_replay.py` 确认暂停期间查询和截图不会改变计数器，并检查计时器与录制回放结果。
- `verify_runtime_jobs.py` 发布场景，等待依赖完成后生成预览，再取消一个运行中的导入任务。

同一渲染环境内可以比较 PNG 哈希。跨平台时，显卡驱动的颜色舍入可能不同，还应核对几何位置和采样颜色。
