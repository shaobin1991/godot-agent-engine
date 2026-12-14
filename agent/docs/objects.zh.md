# 受控对象

本页是旧的独立对象诊断。MCP包装需要显式`node build/index.js --diagnostics`，默认工具列表不暴露；已保存场景编辑使用Godot Agent MCP，隔离运行场景使用会话工具。

[English](objects.md) | 简体中文

`object.*` JSON-RPC 方法管理由单个服务进程拥有的一组原生节点。节点始终位于活动 SceneTree 之外，不运行游戏脚本，也不修改已打开的工程、快照实验或预览工作进程。

## 方法

所有方法都要求命名参数，并拒绝未知参数。通过 `engine.capabilities` 发现方法，通过 `object.describe` 查询当前类与属性策略、对象数量及上限。

| 方法 | 参数 | 返回 |
|---|---|---|
| `object.describe` | `{}` | 类、属性、方法、作用范围、`max_objects`、`live_objects` |
| `object.create` | `class`，可选 `name` | 包含新 `handle` 的对象状态 |
| `object.inspect` | `handle` | 类、父句柄或 null、有序子句柄及允许读取的属性 |
| `object.set` | `handle`、`property`、`value` | 更新后的对象状态 |
| `object.attach` | `handle`、`parent` | 更新后的对象状态；null 表示脱离父节点，其他自有句柄表示挂接或重新挂接 |
| `object.release` | `handle` | 该子树全部 `released` 句柄及剩余 `live_objects` |

对象状态包含 `handle`、`class`、`parent`、`children` 和 `properties`。挂接保持本地属性不变。重复兄弟节点名称及循环关系会在修改图结构前被拒绝；重命名同样检查兄弟节点名称。被拒绝的操作不改变原状态。

## 类与属性策略

仅可创建原生 `Node` 和 `Node2D`。构造与修改使用明确白名单；此接口不开放任意反射调用、脚本、对象参数、资源访问或引擎单例。

| 类 | 属性 | JSON 值 |
|---|---|---|
| 两者 | `name` | 非空字符串，最多 64 个 UTF-8 字节；不允许首尾空白、控制/替换字符、Godot 节点名非法字符、`.` 或 `..` |
| `Node2D` | `position` | `{"x": number, "y": number}` |
| `Node2D` | `rotation` | 弧度数值 |
| `Node2D` | `scale` | `{"x": number, "y": number}`；每个分量的绝对值至少为 0.0001 |
| `Node2D` | `visible` | 布尔值 |

数值必须有限且位于 -1000000..1000000，布尔值不作为数值接受。向量必须恰好包含 `x` 和 `y`。值按引擎原生精度存储。

## 生命周期与归属

- 每个进程最多拥有 64 个节点，释放子树后回收容量。
- 句柄是不透明字符串，包含随机进程命名空间和递增计数。释放后不复用；来自其他服务实例的句柄会被拒绝。
- 同一服务的客户端共享对象句柄，句柄不是客户端权限。客户端断开不会释放节点。
- 释放父节点会删除后代并使全部对应句柄失效。脱离父节点保留子树及其生命周期。
- 正常关闭会释放全部剩余节点。节点不持久化，也不属于另一套实验快照的保存范围。

服务属于可信本机接口。对象句柄不提供身份认证，也不为其他方法提供沙箱。

## 示例

按[构建与使用](../README.zh.md)启动 TCP 服务后，查询策略：

```powershell
.venv\Scripts\python.exe agent/tools/rpc_client.py --method object.describe
```

以下 JSON-RPC 请求展示生命周期。将 `<root>` 和 `<child>` 替换为前两次创建响应返回的句柄；每次收到响应后再发送下一条。

```json
{"jsonrpc":"2.0","id":1,"method":"object.create","params":{"class":"Node","name":"Root"}}
{"jsonrpc":"2.0","id":2,"method":"object.create","params":{"class":"Node2D","name":"Player"}}
{"jsonrpc":"2.0","id":3,"method":"object.set","params":{"handle":"<child>","property":"position","value":{"x":12,"y":-4}}}
{"jsonrpc":"2.0","id":4,"method":"object.attach","params":{"handle":"<child>","parent":"<root>"}}
{"jsonrpc":"2.0","id":5,"method":"object.inspect","params":{"handle":"<root>"}}
{"jsonrpc":"2.0","id":6,"method":"object.release","params":{"handle":"<root>"}}
```

同一组原生方法可通过 TCP、STDIO 和 WebSocket 使用。MCP 的 `engine_objects` 工具仅做薄适配：传入 `operation`（`describe`、`create`、`inspect`、`set`、`attach` 或 `release`）及对应的 `params` 对象；校验和归属管理由原生实现负责。

## 错误与验证

对象错误保留 JSON-RPC 请求 ID，增加 `error.data.method`，以及请求中长度合规的字符串 `handle`、`property` 和 `parent` 字段，不回显属性值。此上下文用于定位失败的对象操作，不是通用请求追踪系统。

| 错误码 | 含义 |
|---|---|
| `-32601` | 方法未列入白名单 |
| `-32602` | 参数非法、缺失或未知 |
| `-32603` | 内部失败或执行线程错误 |
| `-32040` | 未知、已释放或其他实例的句柄 |
| `-32041` | 对象达到上限 |
| `-32042` | 不允许的类/属性、重复兄弟名称或循环关系 |

运行 `agent/tools/verify_objects.py`，检查三种传输下的真实对象操作、写入拒绝、图结构约束、失效/外部句柄、容量恢复及关闭清理。`agent/tools/verify_mcp.py` 通过 MCP SDK 检查适配器生命周期与错误。
