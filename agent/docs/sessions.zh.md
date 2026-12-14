# 真实场景会话

[English](sessions.md) | 简体中文

现有原生 MCP 适配器最多管理两个真实工程会话。每个会话准备独立工程副本，使用完整编辑器和 `AgentSceneTree` 启动，并在初始化后暂停。工程脚本与扩展按可信代码执行。应用数据、编辑器设置、缓存和临时文件均属于该 worker；关闭时终止其进程树并移除私有工作区，源工程文件、缓存与存档保持隔离。

[文档目录](README.zh.md) · [视觉观测](visual.zh.md) · [快照回放](snapshots.zh.md)

## 启动与关闭

调用 `engine_session_open(project_path, scene, physics_hz=60, rendering=false, width=320, height=180, startup_timeout_seconds=30, reuse_import=false)`。`scene` 使用规范的 `res://` 场景路径。物理频率为 1–240 Hz，同时配置引擎固定帧驱动和工程副本的物理设置。工程自行改变物理频率或有效时间倍率后，受控推进停止。返回会话 ID、源文件和编辑器哈希、阶段、进程 ID 及初始运行状态。启动会执行工程初始化；控制暂停位于初始化之后、首个受控帧之前。

视口尺寸须显式指定：每轴为64..4096的整数，总像素不超过8,388,608；默认仍为320x180。全景可用3840x1280渲染会话及现有capture/observe，一张图来自单个视口，无需工程自定义分块。PNG文件12 MiB上限仍保留，高熵图即使像素预算合法也可能被拒绝。大视口占用更多渲染资源，不承诺GPU或token节省。

打开后可用 `startup_ms` 排查启动耗时。单位为毫秒，`total` 从准备工作目录计至场景首次就绪，不含客户端通信和首次截图。首次打开可看复制和导入的 `copy`、`import`，命中时看恢复副本的 `restore`。`capabilities` 记录引擎能力检查时间，`spawn` 包含进程启动准备，`ready` 记录等待场景就绪的时间。

`capabilities_reused` 为真时，当前导入副本同时复用了已经通过的引擎类和编译特性检查。切换渲染模式、改变离屏设置、所需类或检查脚本都会重新检查。每次仍校验编辑器文件并启动独立运行进程。

在同一个 MCP 连接内，连续打开同一工程的不同场景时也可以复用导入。首次和后续调用均需传入 `reuse_import: true`。关闭会话会释放运行进程，导入副本保留至被替换、对该工程禁用复用或连接关闭。每次都重新执行场景初始化，运行态修改、存档和对象句柄不会带入下一次会话。

| `import_status` | 含义 |
| --- | --- |
| `disabled` | 默认值。清除该工程的缓存并重新导入。 |
| `stored` | 完成导入并保存一份运行前的副本。 |
| `hit` | 工程路径、源内容摘要和编辑器摘要一致，跳过导入。 |
| `bypassed` | 完成导入，但副本超出限制或不适合缓存。 |

每个连接仅保留一个工程，导入后文件内容上限为 64 MiB，文件和目录合计最多 8192 项。依赖外部文件、环境变量、绝对路径或其他运行时输入的自定义导入器应保持默认设置。启动就绪超时不包含工程复制、缓存恢复或导入时间。

`engine_session_control(operation="list")` 列出正在启动或已就绪的会话。`operation="close", session_id=...` 关闭指定会话；适配器退出时关闭全部会话。`operation="logs"` 分页读取有界诊断日志，支持 `cursor` 和 `limit`（1–200）。游标会过期且仅属于一个 worker。引擎使用 `--quiet` 抑制普通 `print()`，避免污染 STDIO RPC；错误和 `printerr()` 仍可读取。日志与验证产物保留在本地，不进入源码 Git。

`engine_session_call(session_id, operation, params={}, timeout_seconds=30)` 在指定会话中串行执行调用，不同会话可以并行。超时范围 0.1–120 秒；超时会关闭所属进程树，避免属性 setter 或回调卡死。工程副本不是代码沙箱，可信工程代码仍能访问机器。

关闭会话时会停止其音频播放器，释放隔离场景和 autoload 子节点，并推进原生清理迭代，用弱引用最多等待两秒确认播放实例退出。这些是最后一次观测后的关闭清理帧，不是额外回放样本。清理错误仍按失败报告，再终止所属进程；不据此宣称硬件声音或设备延迟已验证。

关闭 worker 后即使报告错误，仍释放已关闭会话的名额。适配器关闭时先尝试清理所有会话，再报告清理错误；工作区清理失败的会话仍保留用于诊断。

### 启动就绪等待预算

`engine_session_open(..., startup_timeout_seconds=30)` 接受 0.1–120 秒的数值超时。Python 管理器对应参数为 `SceneSessions.open(..., startup_timeout=30)`。可信场景的初始化确实超过默认值时，可显式增加预算。会话元数据返回所选的 `startup_timeout_seconds`。

该预算覆盖场景进程启动后的运行就绪 RPC 等待，包括场景加载和初始化；不替换复制、导入各自的预算，也不是整个 open 请求的总超时。超时仍关闭所属进程树并清理私有工作目录，等待期间仍可取消。增加预算不会加快初始化，也不提供阻塞脚本内部的加载进度。工程自己的分阶段加载可继续复用已有显式调用，不回退到显示窗口。

MCP 客户端自身也需要给整个请求留下足够的复制、导入与就绪等待时间；此参数不会延长宿主或客户端的请求期限。

## 受控执行

冷态会话导入会暂缓隔离副本 `project.godot` 中的 `gui/theme/custom_font` 和 `gui/theme/custom`，先生成导入数据，再让 ThemeDB 加载资源。无论成功失败均恢复原文件字节。运行阶段使用原设置，缺失或无效的 GUI 资源仍会正常报错。

`step` 接受 `steps`（1–600）和可选 `delta`，后者必须等于 `1/physics_hz`。每步执行一次完整原生主循环迭代，包含且仅包含一个真实物理帧，以及脚本回调、2D/3D 物理和正常延迟处理。返回实际推进数量。`resume` 按频率运行，`pause` 仅在完整迭代之间确认暂停。控制暂停独立于游戏自身的 `SceneTree.paused`；暂停时请求不会自动推进物理或处理回调。

`input` 排队注入已知 InputMap `action`、布尔 `pressed`、可选 `strength`（0–1），最多 64 个事件，在下一个受控帧之前送达。它用于动作级回放，不模拟全部操作系统输入设备。

### 指针事件

`pointer` 排队注入视口 `x`、`y`、布尔 `pressed` 及可选 `button`（1 左键、2 右键、3 中键），省略 `pressed` 和 `button` 表示移动；移动携带相对位移及保持的按键掩码，同一帧内移出再返回仍保留事件顺序。坐标必须在配置的视口内。鼠标与动作共享 64 个事件的队列，在下一帧前交给原生输入路径。按下和释放需要显式配对。它不移动桌面光标，不虚拟化物理光标轮询，也不认证操作系统／设备输入。由于鼠标设备状态不属于快照范围，建立／恢复快照前必须推进完全部鼠标事件并释放按键。

滚轮手势使用 `pointer`，传入 `x`、`y`、`wheel: "up"|"down"|"left"|"right"` 和可选 `factor`（有限数，范围(0,10]，默认1）。不能同时传button或pressed，factor只能与wheel一起使用。一次手势占共享队列的一个位置，在下一物理帧前按序送达按下/释放事件对，不改变已有鼠标按键保持状态。待送达手势与其他指针事件一样阻止快照。它不移动桌面光标，走原生滚动/缩放处理路径；小数强度的效果由接收控件决定。

## 对象与数据类型

`describe` 返回允许创建的节点、资源类和限制；`status` 返回状态；`find` 使用场景内相对 `path`；`nodes` 支持 `parent`、`offset`、`limit`（1–32）。对象描述包含会话范围内的句柄。`get` 接受 `handle` 和最多 16 个 `properties`；`set` 接受 `handle`、`property`、`value`。属性来自真实运行时属性列表，禁止修改 `script`、`owner`、`scene_file_path` 和只读字段，赋值后会回读检查。不提供任意方法调用。

节点操作：`create_node` 接受 `class`、`name`、可选 `parent`；`free_node` 接受 `handle`；`reparent` 接受 `handle`、`parent`。禁止删除场景根节点。资源操作：`create_resource` 接受 `class`；`load_resource` 的 `resource` 使用规范工程路径，支持 `.res`、`.tres`、`.tscn`；`release_resource` 释放会话持有的资源引用和句柄。`release_handle` 只释放标识，不删除场景节点。句柄使用弱引用，节点属性等真实引用可以继续保活资源。创建限制为 512 个场景节点、128 个会话持有资源及 1,024 个句柄。已删除、已释放、其他会话和恢复前的句柄均明确拒绝。

支持 JSON 基本类型和数组。向量、颜色和变换使用标签，例如 `{"$type":"Vector3","values":[1,2,3]}`、`{"$type":"Color","values":[0,1,0,1]}`。支持 Vector2/3/4 及整数类型、Rect2/Rect2i、Quaternion、Basis、Transform2D、Transform3D，分量须有限且位于 ±1,000,000 内。StringName/NodePath 使用 `value` 字符串；精确 64 位整数使用 `{"$type":"Int64","value":"9007199254740993"}`。节点与资源引用使用 `{"$type":"Object","handle":"..."}`，空资源引用使用 JSON null。Packed 数组使用 Godot 类型名与 `items`，非字符串键字典可用 `{"$type":"Dictionary","items":[[key,value]]}`。容器最多 64 项、嵌套八层，字符串最多 8,192 UTF-8 字节；嵌套读取还受总计 2,048 项和估算 128 KiB 预算约束，原生响应最多 48,000 字节。带类型的属性在赋值前检查元素类型。容器中的整数即使较小也使用 Int64 标签，避免通过 Godot JSON 后变为浮点数；顶层安全范围内的标量整数仍使用普通 JSON 数字。

## 结构化开发上下文

`context` 接受 `targets`（1–8 个对象）、`ancestors`（0–4，默认 1）和 `children`（0–8，默认 0）。每个目标必须且只能选择已有 `handle` 或场景内相对 `path`，可指定 `properties`（最多 16 个）。Control 默认提供位置、尺寸、最小尺寸、锚点、偏移、尺寸标志和鼠标过滤；其他默认值覆盖 Node2D/Node3D 变换、Node 基础字段或 Resource 名称。结果包含带类型的数据、属性元数据、有界祖先上下文、子节点描述和 Control 布局证据，相对节点被截断时明确标记。响应限 40000 字节，超限时减少目标或字段。

```json
{"operation":"context","params":{"targets":[{"path":"HUD/Panel"}],"ancestors":1,"children":4}}
```

该接口用于创建节点前理解父节点/容器，选择坐标和属性，以及编辑后重读结果；编辑复用 `create_node`、`set`、`apply`，源工程的一般编辑仍交给Godot Agent MCP。`set` 和 `apply` 可传上下文中的 `expected_generation`、`expected_revision`，不匹配时在编辑前拒绝；`context`、`observe` 也支持这些可选保护。这些计数跟踪控制器变化，不认证布局已结算或任意脚本状态完全相同；待处理回调或工程代码可能改变数据时，应重读相关字段。

单属性 `set` 保持已有setter语义，不创建整个场景的回滚快照；`apply` 无法快照该场景时，可用它修改受支持的单项属性。版本检查不会新增回滚能力，也不能撤销任意setter副作用。`apply` 仍保留声明快照的范围限制。

上下文要求暂停，不主动推进帧或结算布局。与 `get` 一样，属性列表钩子和 getter 可能执行受信任工程代码。元数据描述类型和只读标志，不保证 setter 接受任意数值；受保护属性策略保持不变。

返回值标明 `scope: "isolated_runtime"`、`saved_to_source: false`、打开时的 `source_snapshot_sha256` 和 `source_freshness: "not_rechecked"`。这是私有运行副本，不是已有 GUI 或刚重新扫描的源工程；消费后来保存的源变化需要重开会话。需要保存时明确执行导出和资源发布，运行态查询/编辑本身不保存源文件。

## 资源发布

`export_resource` 接受 `handle` 和可选 `format`（默认 `res`，也支持 `tres`）；`export_scene` 导出当前节点图为 `.tscn`。使用 Godot 深复制、保存、分配新 UID、重载验证，输出最多 2 MiB，包含内容、编码和哈希。将内容交给[资源发布](resources.zh.md)接口，在真实工程中验证并发布；已有文件的 UID 保留和并发保护由发布操作负责，单独导出不会写入源工程。

使用仓库 Python 运行 `agent/tools/verify_scene_values.py`、`agent/tools/verify_controlled_loop.py`、`agent/tools/verify_scene_sessions.py`，可用 `--editor` 指定候选完整编辑器。验证使用一次性通用场景，覆盖真实 2D/3D 刚体、脚本字段、输入、资源和像素。结果是本地测量，不代表所有平台的性能保证。
