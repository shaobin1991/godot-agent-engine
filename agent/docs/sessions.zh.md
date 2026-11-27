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

## 受控执行

冷态会话导入会暂缓隔离副本 `project.godot` 中的 `gui/theme/custom_font` 和 `gui/theme/custom`，先生成导入数据，再让 ThemeDB 加载资源。无论成功失败均恢复原文件字节。运行阶段使用原设置，缺失或无效的 GUI 资源仍会正常报错。

`step` 接受 `steps`（1–600）和可选 `delta`，后者必须等于 `1/physics_hz`。每步执行一次完整原生主循环迭代，包含且仅包含一个真实物理帧，以及脚本回调、2D/3D 物理和正常延迟处理。返回实际推进数量。`resume` 按频率运行，`pause` 仅在完整迭代之间确认暂停。控制暂停独立于游戏自身的 `SceneTree.paused`；暂停时请求不会自动推进物理或处理回调。

`input` 排队注入已知 InputMap `action`、布尔 `pressed`、可选 `strength`（0–1），最多 64 个事件，在下一个受控帧之前送达。它用于动作级回放，不模拟全部操作系统输入设备。

## 声明快照与回滚

`pointer` 排队注入视口 `x`、`y`、布尔 `pressed` 及可选 `button`（1 左键、2 右键、3 中键），省略 `pressed` 和 `button` 表示移动；移动携带相对位移及保持的按键掩码，同一帧内移出再返回仍保留事件顺序。坐标必须在配置的视口内。鼠标与动作共享 64 个事件的队列，在下一帧前交给原生输入路径。按下和释放需要显式配对。它不移动桌面光标，不虚拟化物理光标轮询，也不认证操作系统／设备输入。由于鼠标设备状态不属于快照范围，建立／恢复快照前必须推进完全部鼠标事件并释放按键。

`snapshot_create` 可接受 `properties: [{"handle":"...","properties":["runtime_counter"]}]`，最多 32 个目标、每目标 32 个字段。节点存储属性自动捕获；实验需要的非存储脚本字段和资源字段须显式声明。动作快照最多支持 512 个 InputMap 动作。最多保留八个快照，图最多 512 节点、256 资源，文件及估算资源图预算为 32 MiB。节点引用映射到快照根节点内；通过一次 Godot 深复制保留可变资源的共享关系，脚本继续引用原工程路径。

`snapshot_restore(snapshot_id)` 验证文件哈希、重建节点图，并恢复存储/声明属性、处理标记、分组、原始节点 owner、共享资源、保持及待注入动作输入和重新定位的按下/释放帧标记、逻辑步数和刚体变换、线速度、角速度、睡眠状态。重建图不会重放原来的 `_ready()`、`_enter_tree()`，但可能执行构造函数和 setter。构造函数或 setter 改变记录的节点路径、类型或数量时会拒绝恢复。重建失败时保留旧根节点；成功后增加代数，使全部旧节点/资源句柄失效，需按路径重新查找。引擎物理帧号保持递增，只有 `logical_tick` 回退。`snapshot_release` 删除保留的快照。

这是声明范围内的场景状态回滚，不包含脚本调用栈/协程、任意延迟队列、autoload 与根节点外对象、接触/求解器缓存、全局资源缓存身份、GPU 状态、外部文件、网络及线程，也无法撤销任意 setter 的外部副作用。不包含物理设备状态及原输入事件对象 ID。动作缓存在 Input 锁内直接恢复，不伪造按下/释放边缘；帧标记按当前持续递增的原生计数重新定位。密集接触或自定义求解器回放可能存在差异，应为实验声明状态并设置物理误差容限。捕获前会刷新待处理的延迟初始化，因此可能调用工程代码。运行副本代码变化后，快照和导出操作会拒绝执行，需要重新打开会话。

`apply` 接受 1–8 项包含 `handle`、`property`、`value` 的 `changes`。先检查类型并创建临时声明快照；setter 拒绝赋值时恢复快照。须同时检查 `applied` 与 `rolled_back`，恢复失败会明确报告。回滚同样使原句柄失效。

## 资源发布与图像

`export_resource` 接受 `handle` 和可选 `format`（默认 `res`，也支持 `tres`）；`export_scene` 导出当前节点图为 `.tscn`。使用 Godot 深复制、保存、分配新 UID、重载验证，输出最多 2 MiB，包含内容、编码和哈希。将内容交给[资源发布](resources.zh.md)接口，在真实工程中验证并发布；已有文件的 UID 保留和并发保护由发布操作负责，单独导出不会写入源工程。

开启 `rendering=true` 后，`capture` 返回真实根视口 PNG 和元数据，可附带最多八个使用 `get` 格式的 `inspect` 查询，并检查绘制期间这些状态未变。绘制不推进物理/处理帧，但正常渲染通知和待处理延迟任务仍可能执行。需要支持 Windows OpenGL 的显卡驱动和 Agent 离屏编辑器；原生策略防止引擎所属绘制窗口在启动、捕获及关闭过程中显示、聚焦或激活。无渲染会话会拒绝截图，不返回空白图。

使用仓库 Python 运行 `agent/tools/verify_scene_values.py`、`agent/tools/verify_controlled_loop.py`、`agent/tools/verify_scene_sessions.py`，可用 `--editor` 指定候选完整编辑器。验证使用一次性通用场景，覆盖真实 2D/3D 刚体、脚本字段、输入、资源和像素。结果是本地测量，不代表所有平台的性能保证。
