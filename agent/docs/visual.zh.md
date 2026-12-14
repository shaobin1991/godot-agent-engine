# 视觉观测与录制

[English](visual.md) | 简体中文

[文档目录](README.zh.md)

先[打开暂停的场景](sessions.zh.md)。只检查几何布局时用 `inspect_layout`。需要像素时，打开会话时设置 `rendering: true`，用 `observe` 同时读取同一帧的状态与画面。

开启 `rendering=true` 后，`capture` 返回真实根视口 PNG 和元数据，可附带最多八个使用 `get` 格式的 `inspect` 查询，并检查绘制期间这些状态未变。绘制不推进物理/处理帧，但正常渲染通知和待处理延迟任务仍可能执行。Windows 通过隐藏的 OpenGL 窗口绘制。[Linux](linux.zh.md) 使用独立的 Xvfb 显示器和 OpenGL。无渲染会话会拒绝截图，不返回空白图。

## 有序观测与目标图像

`observe` 先执行显式 `steps`（0–600，默认 0），然后读取 `inspect` 属性查询（最多八项，格式同 `get`）和 `layout_handles`（最多八个 Control）。可选 `image` 是捕获选项对象，省略则不渲染。现有会话串行执行整个组合，避免客户端对分开的推进/读取/截图调用顺序处理不一致。

```json
{"operation":"observe","params":{"steps":12,"inspect":[{"handle":"<state-handle>","properties":["health"]}],"layout_handles":["<ui-handle>"],"image":{"target":"<ui-handle>","padding":8}}}
```

没有图像时不刷新延迟队列；带图像时，捕获明确刷新延迟工作，采样选定状态/布局、绘制并重读检查。绘制不得改变选定样本、场景 generation 或原生帧计数。结果包含 `advanced`、帧/版本标识、`deferred_flushed`、`state`、`layout` 及可选 `image` 元数据和 MCP 图像内容。输入格式、句柄和属性检查位于推进之前，但执行工程代码可能释放目标或导致后续采样失败；此时错误说明已经执行的请求帧数，不自动回滚模拟。需要回放恢复时使用声明快照。

`capture` 可选择渲染后根图像像素区域 `region: [x,y,width,height]`，或 `target: "<Control-handle>"` 与可选整数 `padding`（0–256）；`observe.image` 支持相同选项。区域与根图像求交，完全无交集则失败；元数据给出完整尺寸、请求/实际区域和裁剪尺寸。目标截图使用变换后的 Control 矩形，包含旋转/缩放；要求所属根视口的逻辑尺寸与图像尺寸一致。嵌套/自定义视口路由或根视口拉伸需要改用明确的图像像素区域。目标矩形不代表字形/Shader/遮挡边界，完整截图仍可使用。

裁剪减少返回像素和 PNG 传输，根视口仍完整绘制、读回，不能据此断言 GPU 工作或模型 token 按特定比例下降。渲染回调和延迟工作的副作用同下方捕获说明。运行 `python agent/tools/verify_development_workflow.py` 验证上下文→版本保护编辑→明确导出/发布、有序采样、裁剪像素等价及失败/清理行为。

## 无需图像的 UI 几何检查

`inspect_layout` 接受 `handles`（1–8 个不同的 Control 句柄）和可选的 `tolerance`（0–16，默认 0.5 视口单位）。要求会话暂停，在一次串行请求中调用原生几何 getter，不绘图、不推进帧、不刷新延迟回调。例如：

```json
{"operation":"inspect_layout","params":{"handles":["<control-handle>"],"tolerance":0.5}}
```

响应包含 generation、revision、logical_tick 和原生帧计数。每个目标返回所属视口、包围框、各方向 `overflow`、矩形位于视口内的面积、支持的祖先裁剪后 `remaining_geometry_area`、`tree_visible`、被过滤的 CanvasItem 层级深度、`issues` 和 `unknown`。容差仅控制视口越界问题的报告阈值，距离和面积不变。坐标属于目标自身视口的逻辑单位，不是桌面像素；相机和 CanvasLayer 变换由 Godot 提供，目标旋转和负缩放使用全部四角计算。裸 Node 或 `top_level` 会结束 CanvasItem 裁剪/过滤父链。

普通轴对齐 Control 祖先矩形裁剪可进行几何计算。旋转/倾斜祖先裁剪、CanvasGroup 和 CanvasItem `clip_children` 遮罩返回未知裁剪，剩余面积为 null；CanvasLayer 路由到其他自定义视口时拒绝检查。每条 CanvasItem 链最多 64 个节点；裁剪证据最多返回八个名称/深度，同时给出总数和截断标记。坐标必须有限且位于 ±10000000 视口单位内。目标数量、无效/过期/外部句柄和不支持类型会导致整次请求失败。

`layout_settlement: "not_certified"` 表示待执行的容器排序仍可能改变布局。检查读取当前状态，不隐含结算；显式推进帧或图像捕获可能执行待处理工作；延迟回调可能在不推进原生帧计数或控制器 revision 的情况下改变布局，计数相同不代表布局相同。`pixel_visibility`、`input_hit_test` 始终为 `not_evaluated`：矩形计算不涵盖栅格舍入、插值、自定义绘制/Shader 和遮挡。嵌套视口只计算其局部坐标，不断言最终屏幕呈现。隐藏或被渲染层过滤的节点仍可能具有非零几何面积。外观检查使用图像，交互检查使用输入回放。

运行 `python agent/tools/verify_scene_layout.py`，通过默认 MCP 验证暂停读取、延迟回调、裁剪/变换、无效句柄、预算及源隔离。

**以下示例仅适用于开发版**，需要配套的 MCP 和引擎。

## 开发分支的筛选与录制

通过 `engine_session_call` 发送以下操作。场景须暂停。

```json
{"session_id":"<id>","operation":"query","params":{"class":"Node2D","group":"actors","name_contains":"Enemy","limit":0}}
```

```json
{"session_id":"<id>","operation":"record","params":{"frames":5,"stride":2}}
```

`query` 按广度优先顺序筛选最多 4,096 个节点，包含根节点。可选条件同时生效，类型包含原生子类，名称区分大小写。结果为相对路径和类名，默认 16 项。使用 `offset` 和 `limit`（0–64）分页，传回 `expected_generation` 和 `expected_revision` 可拒绝过期页。不会为匹配项分配句柄。

只需要多项统计时，传入 `{"counts":[{"name_contains":"Enemy"},{"class":"Timer"},{"group":"actors"},{"class":"Control"}]}` 作为 `query` 的 `params`。返回的 `counts` 数组与筛选条件一一对应。一次可传 1–16 组，每组支持上述三个筛选键，空对象匹配所有节点。各组可重叠。批量计数只可与版本检查参数同用，不接受分页或外层筛选条件。

`record` 要求开启渲染。第一帧取当前画面，之后每隔 `stride` 步采样。示例推进 8 帧，返回本机 APNG 路径、哈希、逻辑步数列表和最后一帧 PNG。每次 2–60 张，间隔 1–60 步，最多推进 600 步，总采样不超过 2,400 万像素。录制不含音频。失败不会撤销已推进的帧，建议先创建快照。快照还会保存 Timer 节点的剩余时间和暂停标志，SceneTreeTimer 不在范围内。

## 只传变化的画面

首次用 `capture` 保存 PNG 和 `sha256`。下一次用 `capture` 的 `if_sha256` 或 `observe` 的 `image.if_sha256` 传入该值。省略条件会返回完整 PNG。示例中的占位符须换成实际会话 ID 和 64 位十六进制摘要。

```json
{"session_id":"<id>","operation":"observe","params":{"steps":2,"counts":[{"group":"actors"}],"image":{"if_sha256":"<sha256>"}}}
```

引擎先步进，再读取属性、布局和视口，最后执行计数。结果中的 `counts` 与 `query` 顺序相同。图片一致时 `image.unchanged` 为真，响应仍含新状态和截图区域，不附图片。画面一致时节点属性、布局和计数仍可能改变。裁剪位置移动也可能产生相同像素，应读取当次区域。

每个会话只缓存上一张图的原始像素或其 SHA-256 摘要。超过 8 MiB 时只保留摘要。尺寸、格式、像素内容和指定 PNG 哈希均匹配时跳过 PNG 编码和文件写入。其他情况编码后再核对 SHA-256。每次都实际绘制。录制也会复用连续相同的图像，保留每帧时序。

`snapshot_restore` 可加 `image` 请求恢复后的截图，只接受 `region` 和 `if_sha256`。恢复后旧句柄失效。若场景已恢复但绘制失败，结果会包含 `restored: true`、新根句柄和 `image_error`，此时可重试截图。

[再次录制前恢复快照](snapshots.zh.md)
