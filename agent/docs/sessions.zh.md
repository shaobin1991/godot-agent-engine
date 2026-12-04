# 真实场景会话

[English](sessions.md) | 简体中文

现有原生 MCP 适配器最多管理两个真实工程会话。每个会话导入独立工程副本，使用完整编辑器和 `AgentSceneTree` 启动，并在初始化后暂停。工程脚本与扩展按可信代码执行。应用数据、编辑器设置、缓存和临时文件均属于该 worker；关闭时终止其进程树并移除私有工作区，源工程文件、缓存与存档保持隔离。

## 启动与关闭

调用 `engine_session_open(project_path, scene, physics_hz=60, rendering=false, width=320, height=180)`。`scene` 使用规范的 `res://` 场景路径。物理频率为 1–240 Hz，同时配置引擎固定帧驱动和工程副本的物理设置。工程自行改变物理频率或有效时间倍率后，受控推进停止。返回会话 ID、源文件和编辑器哈希、阶段、进程 ID 及初始运行状态。启动会执行工程初始化；控制暂停位于初始化之后、首个受控帧之前。

`engine_session_control(operation="list")` 列出正在启动或已就绪的会话。`operation="close", session_id=...` 关闭指定会话；适配器退出时关闭全部会话。`operation="logs"` 分页读取有界诊断日志，支持 `cursor` 和 `limit`（1–200）。游标会过期且仅属于一个 worker。引擎使用 `--quiet` 抑制普通 `print()`，避免污染 STDIO RPC；错误和 `printerr()` 仍可读取。日志与验证产物保留在本地，不进入源码 Git。

`engine_session_call(session_id, operation, params={}, timeout_seconds=30)` 在指定会话中串行执行调用，不同会话可以并行。超时范围 0.1–120 秒；超时会关闭所属进程树，避免属性 setter 或回调卡死。工程副本不是代码沙箱，可信工程代码仍能访问机器。

关闭会话时会停止其音频播放器，释放隔离场景和 autoload 子节点，并推进原生清理迭代，用弱引用最多等待两秒确认播放实例退出。这些是最后一次观测后的关闭清理帧，不是额外回放样本。清理错误仍按失败报告，再终止所属进程；不据此宣称硬件声音或设备延迟已验证。

关闭 worker 后即使报告错误，仍释放已关闭会话的名额。适配器关闭时先尝试清理所有会话，再报告清理错误；工作区清理失败的会话仍保留用于诊断。

## 对象与数据类型

`describe` 返回允许创建的节点、资源类和限制；`status` 返回状态；`find` 使用场景内相对 `path`；`nodes` 支持 `parent`、`offset`、`limit`（1–32）。对象描述包含会话范围内的句柄。`get` 接受 `handle` 和最多 16 个 `properties`；`set` 接受 `handle`、`property`、`value`。属性来自真实运行时属性列表，禁止修改 `script`、`owner`、`scene_file_path` 和只读字段，赋值后会回读检查。不提供任意方法调用。

节点操作：`create_node` 接受 `class`、`name`、可选 `parent`；`free_node` 接受 `handle`；`reparent` 接受 `handle`、`parent`。禁止删除场景根节点。资源操作：`create_resource` 接受 `class`；`load_resource` 的 `resource` 使用规范工程路径，支持 `.res`、`.tres`、`.tscn`；`release_resource` 释放会话持有的资源引用和句柄。`release_handle` 只释放标识，不删除场景节点。句柄使用弱引用，节点属性等真实引用可以继续保活资源。创建限制为 512 个场景节点、128 个会话持有资源及 1,024 个句柄。已删除、已释放、其他会话和恢复前的句柄均明确拒绝。

支持 JSON 基本类型和数组。向量、颜色和变换使用标签，例如 `{"$type":"Vector3","values":[1,2,3]}`、`{"$type":"Color","values":[0,1,0,1]}`。支持 Vector2/3/4 及整数类型、Rect2/Rect2i、Quaternion、Basis、Transform2D、Transform3D，分量须有限且位于 ±1,000,000 内。StringName/NodePath 使用 `value` 字符串；精确 64 位整数使用 `{"$type":"Int64","value":"9007199254740993"}`。节点与资源引用使用 `{"$type":"Object","handle":"..."}`，空资源引用使用 JSON null。Packed 数组使用 Godot 类型名与 `items`，非字符串键字典可用 `{"$type":"Dictionary","items":[[key,value]]}`。容器最多 64 项、嵌套八层，字符串最多 8,192 UTF-8 字节；嵌套读取还受总计 2,048 项和估算 128 KiB 预算约束，原生响应最多 48,000 字节。带类型的属性在赋值前检查元素类型。容器中的整数即使较小也使用 Int64 标签，避免通过 Godot JSON 后变为浮点数；顶层安全范围内的标量整数仍使用普通 JSON 数字。

## 结构化开发上下文

`context` 接受 `targets`（1–8 个对象）、`ancestors`（0–4，默认 1）和 `children`（0–8，默认 0）。每个目标必须且只能选择已有 `handle` 或场景内相对 `path`，可指定 `properties`（最多 16 个）。Control 默认提供位置、尺寸、最小尺寸、锚点、偏移、尺寸标志和鼠标过滤；其他默认值覆盖 Node2D/Node3D 变换、Node 基础字段或 Resource 名称。结果包含带类型的数据、属性元数据、有界祖先上下文、子节点描述和 Control 布局证据，相对节点被截断时明确标记。响应限 40000 字节，超限时减少目标或字段。

```json
{"operation":"context","params":{"targets":[{"path":"HUD/Panel"}],"ancestors":1,"children":4}}
```

该接口用于创建节点前理解父节点/容器，选择坐标和属性，以及编辑后重读结果；编辑复用 `create_node`、`set`、`apply`，源工程的一般编辑仍交给上游 MCP。`set` 和 `apply` 可传上下文中的 `expected_generation`、`expected_revision`，不匹配时在编辑前拒绝；`context`、`observe` 也支持这些可选保护。这些计数跟踪控制器变化，不认证布局已结算或任意脚本状态完全相同；待处理回调或工程代码可能改变数据时，应重读相关字段。

单属性 `set` 保持已有setter语义，不创建整个场景的回滚快照；`apply` 无法快照该场景时，可用它修改受支持的单项属性。版本检查不会新增回滚能力，也不能撤销任意setter副作用。`apply` 仍保留声明快照的范围限制。

上下文要求暂停，不主动推进帧或结算布局。与 `get` 一样，属性列表钩子和 getter 可能执行受信任工程代码。元数据描述类型和只读标志，不保证 setter 接受任意数值；受保护属性策略保持不变。

返回值标明 `scope: "isolated_runtime"`、`saved_to_source: false`、打开时的 `source_snapshot_sha256` 和 `source_freshness: "not_rechecked"`。这是私有运行副本，不是已有 GUI 或刚重新扫描的源工程；消费后来保存的源变化需要重开会话。需要保存时明确执行导出和资源发布，运行态查询/编辑本身不保存源文件。

## 受控执行

冷态会话导入会暂缓隔离副本 `project.godot` 中的 `gui/theme/custom_font` 和 `gui/theme/custom`，先生成导入数据，再让 ThemeDB 加载资源。无论成功失败均恢复原文件字节。运行阶段使用原设置，缺失或无效的 GUI 资源仍会正常报错。

`step` 接受 `steps`（1–600）和可选 `delta`，后者必须等于 `1/physics_hz`。每步执行一次完整原生主循环迭代，包含且仅包含一个真实物理帧，以及脚本回调、2D/3D 物理和正常延迟处理。返回实际推进数量。`resume` 按频率运行，`pause` 仅在完整迭代之间确认暂停。控制暂停独立于游戏自身的 `SceneTree.paused`；暂停时请求不会自动推进物理或处理回调。

`input` 排队注入已知 InputMap `action`、布尔 `pressed`、可选 `strength`（0–1），最多 64 个事件，在下一个受控帧之前送达。它用于动作级回放，不模拟全部操作系统输入设备。

## 有序观测与目标图像

`observe` 先执行显式 `steps`（0–600，默认 0），然后读取 `inspect` 属性查询（最多八项，格式同 `get`）和 `layout_handles`（最多八个 Control）。可选 `image` 是捕获选项对象，省略则不渲染。现有会话串行执行整个组合，避免客户端对分开的推进/读取/截图调用顺序处理不一致。

```json
{"operation":"observe","params":{"steps":12,"inspect":[{"handle":"<state-handle>","properties":["health"]}],"layout_handles":["<ui-handle>"],"image":{"target":"<ui-handle>","padding":8}}}
```

没有图像时不刷新延迟队列；带图像时，捕获明确刷新延迟工作，采样选定状态/布局、绘制并重读检查。绘制不得改变选定样本、场景 generation 或原生帧计数。结果包含 `advanced`、帧/版本标识、`deferred_flushed`、`state`、`layout` 及可选 `image` 元数据和 MCP 图像内容。输入格式、句柄和属性检查位于推进之前，但执行工程代码可能释放目标或导致后续采样失败；此时错误说明已经执行的请求帧数，不自动回滚模拟。需要回放恢复时使用声明快照。

`capture` 可选择渲染后根图像像素区域 `region: [x,y,width,height]`，或 `target: "<Control-handle>"` 与可选整数 `padding`（0–256）；`observe.image` 支持相同选项。区域与根图像求交，完全无交集则失败；元数据给出完整尺寸、请求/实际区域和裁剪尺寸。目标截图使用变换后的 Control 矩形，包含旋转/缩放；要求所属根视口的逻辑尺寸与图像尺寸一致。嵌套/自定义视口路由或根视口拉伸需要改用明确的图像像素区域。目标矩形不代表字形/Shader/遮挡边界，完整截图仍可使用。

裁剪减少返回像素和 PNG 传输，根视口仍完整绘制、读回，不能据此断言 GPU 工作或模型 token 按特定比例下降。渲染回调和延迟工作的副作用同下方捕获说明。运行 `python agent/tools/verify_development_workflow.py` 验证上下文→版本保护编辑→明确导出/发布、有序采样、裁剪像素等价及失败/清理行为。

## 声明快照与回滚

`pointer` 排队注入视口 `x`、`y`、布尔 `pressed` 及可选 `button`（1 左键、2 右键、3 中键），省略 `pressed` 和 `button` 表示移动；移动携带相对位移及保持的按键掩码，同一帧内移出再返回仍保留事件顺序。坐标必须在配置的视口内。鼠标与动作共享 64 个事件的队列，在下一帧前交给原生输入路径。按下和释放需要显式配对。它不移动桌面光标，不虚拟化物理光标轮询，也不认证操作系统／设备输入。由于鼠标设备状态不属于快照范围，建立／恢复快照前必须推进完全部鼠标事件并释放按键。

`snapshot_create` 可接受 `properties: [{"handle":"...","properties":["runtime_counter"]}]`，最多 32 个目标、每目标 32 个字段。节点存储属性自动捕获；实验需要的非存储脚本字段和资源字段须显式声明。动作快照最多支持 512 个 InputMap 动作。最多保留八个快照，图最多 512 节点、256 资源，文件及估算资源图预算为 32 MiB。节点引用映射到快照根节点内；通过一次 Godot 深复制保留可变资源的共享关系，脚本继续引用原工程路径。

`snapshot_restore(snapshot_id)` 验证文件哈希、重建节点图，并恢复存储/声明属性、处理标记、分组、原始节点 owner、共享资源、保持及待注入动作输入和重新定位的按下/释放帧标记、逻辑步数和刚体变换、线速度、角速度、睡眠状态。重建图不会重放原来的 `_ready()`、`_enter_tree()`，但可能执行构造函数和 setter。构造函数或 setter 改变记录的节点路径、类型或数量时会拒绝恢复。重建失败时保留旧根节点；成功后增加代数，使全部旧节点/资源句柄失效，需按路径重新查找。引擎物理帧号保持递增，只有 `logical_tick` 回退。`snapshot_release` 删除保留的快照。

这是声明范围内的场景状态回滚，不包含脚本调用栈/协程、任意延迟队列、autoload 与根节点外对象、接触/求解器缓存、全局资源缓存身份、GPU 状态、外部文件、网络及线程，也无法撤销任意 setter 的外部副作用。不包含物理设备状态及原输入事件对象 ID。动作缓存在 Input 锁内直接恢复，不伪造按下/释放边缘；帧标记按当前持续递增的原生计数重新定位。密集接触或自定义求解器回放可能存在差异，应为实验声明状态并设置物理误差容限。捕获前会刷新待处理的延迟初始化，因此可能调用工程代码。运行副本代码变化后，快照和导出操作会拒绝执行，需要重新打开会话。

`apply` 接受 1–8 项包含 `handle`、`property`、`value` 的 `changes`。先检查类型并创建临时声明快照；setter 拒绝赋值时恢复快照。须同时检查 `applied` 与 `rolled_back`，恢复失败会明确报告。回滚同样使原句柄失效。

## 无需图像的 UI 几何检查

`inspect_layout` 接受 `handles`（1–8 个不同的 Control 句柄）和可选的 `tolerance`（0–16，默认 0.5 视口单位）。要求会话暂停，在一次串行请求中调用原生几何 getter，不绘图、不推进帧、不刷新延迟回调。例如：

```json
{"operation":"inspect_layout","params":{"handles":["<control-handle>"],"tolerance":0.5}}
```

响应包含 generation、revision、logical_tick 和原生帧计数。每个目标返回所属视口、包围框、各方向 `overflow`、矩形位于视口内的面积、支持的祖先裁剪后 `remaining_geometry_area`、`tree_visible`、被过滤的 CanvasItem 层级深度、`issues` 和 `unknown`。容差仅控制视口越界问题的报告阈值，距离和面积不变。坐标属于目标自身视口的逻辑单位，不是桌面像素；相机和 CanvasLayer 变换由 Godot 提供，目标旋转和负缩放使用全部四角计算。裸 Node 或 `top_level` 会结束 CanvasItem 裁剪/过滤父链。

普通轴对齐 Control 祖先矩形裁剪可进行几何计算。旋转/倾斜祖先裁剪、CanvasGroup 和 CanvasItem `clip_children` 遮罩返回未知裁剪，剩余面积为 null；CanvasLayer 路由到其他自定义视口时拒绝检查。每条 CanvasItem 链最多 64 个节点；裁剪证据最多返回八个名称/深度，同时给出总数和截断标记。坐标必须有限且位于 ±10000000 视口单位内。目标数量、无效/过期/外部句柄和不支持类型会导致整次请求失败。

`layout_settlement: "not_certified"` 表示待执行的容器排序仍可能改变布局。检查读取当前状态，不隐含结算；显式推进帧或图像捕获可能执行待处理工作；延迟回调可能在不推进原生帧计数或控制器 revision 的情况下改变布局，计数相同不代表布局相同。`pixel_visibility`、`input_hit_test` 始终为 `not_evaluated`：矩形计算不涵盖栅格舍入、插值、自定义绘制/Shader 和遮挡。嵌套视口只计算其局部坐标，不断言最终屏幕呈现。隐藏或被渲染层过滤的节点仍可能具有非零几何面积。外观检查使用图像，交互检查使用输入回放。

运行 `python agent/tools/verify_scene_layout.py`，通过默认 MCP 验证暂停读取、延迟回调、裁剪/变换、无效句柄、预算及源隔离。

## 资源发布与图像

`export_resource` 接受 `handle` 和可选 `format`（默认 `res`，也支持 `tres`）；`export_scene` 导出当前节点图为 `.tscn`。使用 Godot 深复制、保存、分配新 UID、重载验证，输出最多 2 MiB，包含内容、编码和哈希。将内容交给[资源发布](resources.zh.md)接口，在真实工程中验证并发布；已有文件的 UID 保留和并发保护由发布操作负责，单独导出不会写入源工程。

开启 `rendering=true` 后，`capture` 返回真实根视口 PNG 和元数据，可附带最多八个使用 `get` 格式的 `inspect` 查询，并检查绘制期间这些状态未变。绘制不推进物理/处理帧，但正常渲染通知和待处理延迟任务仍可能执行。需要支持 Windows OpenGL 的显卡驱动和 Agent 离屏编辑器；原生策略防止引擎所属绘制窗口在启动、捕获及关闭过程中显示、聚焦或激活。无渲染会话会拒绝截图，不返回空白图。

使用仓库 Python 运行 `agent/tools/verify_scene_values.py`、`agent/tools/verify_controlled_loop.py`、`agent/tools/verify_scene_sessions.py`，可用 `--editor` 指定候选完整编辑器。验证使用一次性通用场景，覆盖真实 2D/3D 刚体、脚本字段、输入、资源和像素。结果是本地测量，不代表所有平台的性能保证。

## 显式属性级编辑恢复

`apply` 默认仍为 `rollback_scope: "scene"`，保留原快照及句柄代数语义。显式选择 `rollback_scope: "properties"` 时只记录1–8个指定对象/属性对，避免无关材质或不透明状态无法序列化时整场景快照阻断编辑。属性对不可重复，原expected_generation/revision保护仍在修改前检查。

此范围复制容器/紧凑数组的值，保留资源/节点引用身份；写前验证全部输入，全部setter结束后再次核对指定目标值，失败时逆序恢复，再复核整个指定集合。存活对象的句柄可继续用；失败即使恢复成功也会增加revision。必须检查 `applied`、`rolled_back`、`rollback_scope`、`error` 和 `restore_error`；目标被释放或setter拒绝恢复时返回rolled_back:false，需要重新打开或显式恢复实验。

此范围不恢复未选择字段、引用资源内部、节点拓扑、输入、物理及任意getter/setter副作用。读写可能执行工程代码；不会静默替换整场景快照契约，也不会自动降级。导出/发布仍需显式调用。需要且支持更大恢复范围时，继续使用声明场景快照。

视口尺寸须显式指定：每轴为64..4096的整数，总像素不超过8,388,608；默认仍为320x180。全景可用3840x1280渲染会话及现有capture/observe，一张图来自单个视口，无需工程自定义分块。PNG文件12 MiB上限仍保留，高熵图即使像素预算合法也可能被拒绝。大视口占用更多渲染资源，不承诺GPU或token节省。

滚轮手势使用 `pointer`，传入 `x`、`y`、`wheel: "up"|"down"|"left"|"right"` 和可选 `factor`（有限数，范围(0,10]，默认1）。不能同时传button或pressed，factor只能与wheel一起使用。一次手势占共享队列的一个位置，在下一物理帧前按序送达按下/释放事件对，不改变已有鼠标按键保持状态。待送达手势与其他指针事件一样阻止快照。它不移动桌面光标，走原生滚动/缩放处理路径；小数强度的效果由接收控件决定。

### 启动就绪等待预算

`engine_session_open(..., startup_timeout_seconds=30)` 接受 0.1–120 秒的数值超时。Python 管理器对应参数为 `SceneSessions.open(..., startup_timeout=30)`。可信场景的初始化确实超过默认值时，可显式增加预算。会话元数据返回所选的 `startup_timeout_seconds`。

该预算覆盖场景进程启动后的运行就绪 RPC 等待，包括场景加载和初始化；不替换复制、导入各自的预算，也不是整个 open 请求的总超时。超时仍关闭所属进程树并清理私有工作目录，等待期间仍可取消。增加预算不会加快初始化，也不提供阻塞脚本内部的加载进度。工程自己的分阶段加载可继续复用已有显式调用，不回退到显示窗口。

MCP 客户端自身也需要给整个请求留下足够的复制、导入与就绪等待时间；此参数不会延长宿主或客户端的请求期限。
