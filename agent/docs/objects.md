# Owned objects

This is the legacy detached-object diagnostic. Its MCP wrapper requires explicit `node build/index.js --diagnostics`; it is absent from the default tool list. Use Godot Agent MCP for saved-scene editing and session tools for live isolated scenes.

English | [简体中文](objects.zh.md)

The `object.*` JSON-RPC methods manage a bounded set of native nodes owned by one service process. Nodes remain outside the active SceneTree. They do not run game scripts or modify an open project, the snapshot fixture, or a preview worker.

## Methods

All methods require named parameters and reject unknown arguments. Use `engine.capabilities` to discover methods and `object.describe` to read the current class/property policy, object count, and limit.

| Method | Parameters | Result |
|---|---|---|
| `object.describe` | `{}` | Classes, properties, methods, scope, `max_objects`, `live_objects` |
| `object.create` | `class`, optional `name` | Object state with a new `handle` |
| `object.inspect` | `handle` | Class, parent handle or null, ordered child handles, and allowed properties |
| `object.set` | `handle`, `property`, `value` | Updated object state |
| `object.attach` | `handle`, `parent` | Updated object state; null detaches, another owned handle attaches or reparents |
| `object.release` | `handle` | All `released` handles in that subtree and remaining `live_objects` |

State results contain `handle`, `class`, `parent`, `children`, and `properties`. Attachment preserves local properties. Duplicate sibling names and cycles are rejected before changing the graph. Renaming a node also checks sibling names. A rejected operation preserves the previous state.

## Class and property policy

Only native `Node` and `Node2D` instances can be created. Construction and mutation use an explicit allowlist; arbitrary reflection calls, scripts, object arguments, resource access, and engine singletons are not exposed by this API.

| Class | Property | JSON value |
|---|---|---|
| Both | `name` | Nonempty string, at most 64 UTF-8 bytes; no surrounding whitespace, control/replacement characters, invalid Godot node-name characters, `.` or `..` |
| `Node2D` | `position` | `{"x": number, "y": number}` |
| `Node2D` | `rotation` | Number in radians |
| `Node2D` | `scale` | `{"x": number, "y": number}`; each component must have magnitude at least 0.0001 |
| `Node2D` | `visible` | Boolean |

Numbers must be finite and within -1000000..1000000. Booleans are not numbers. Vectors require exactly `x` and `y`. Values are stored using the engine's native precision.

## Lifetime and ownership

- Each process owns at most 64 nodes. Release a subtree to reclaim capacity.
- Handles are opaque strings with a random process namespace and a monotonically increasing counter. Released handles are not reused. Handles from another service instance are rejected.
- Handles are shared by clients connected to the same service; they are not per-client permissions. Disconnecting a client does not release its nodes.
- Releasing a parent deletes its descendants and invalidates every corresponding handle. Detaching a node preserves its subtree and lifetime.
- Normal shutdown releases all remaining nodes. Nodes are not persisted or included in the separate experiment snapshots.

The service is a trusted local interface. Object handles do not provide authentication or a sandbox for other methods.

## Example

After starting the TCP service as described in [Build and usage](../README.md), query the policy:

```powershell
.venv\Scripts\python.exe agent/tools/rpc_client.py --method object.describe
```

The following JSON-RPC requests illustrate the lifecycle. Replace `<root>` and `<child>` with handles returned by the two create responses; send each request after receiving the previous response.

```json
{"jsonrpc":"2.0","id":1,"method":"object.create","params":{"class":"Node","name":"Root"}}
{"jsonrpc":"2.0","id":2,"method":"object.create","params":{"class":"Node2D","name":"Player"}}
{"jsonrpc":"2.0","id":3,"method":"object.set","params":{"handle":"<child>","property":"position","value":{"x":12,"y":-4}}}
{"jsonrpc":"2.0","id":4,"method":"object.attach","params":{"handle":"<child>","parent":"<root>"}}
{"jsonrpc":"2.0","id":5,"method":"object.inspect","params":{"handle":"<root>"}}
{"jsonrpc":"2.0","id":6,"method":"object.release","params":{"handle":"<root>"}}
```

The same native methods are available over TCP, STDIO, and WebSocket. The MCP `engine_objects` tool is a thin adapter: pass an `operation` of `describe`, `create`, `inspect`, `set`, `attach`, or `release`, with the corresponding `params` object. It delegates validation and ownership to the native implementation.

## Errors and verification

Object errors retain the JSON-RPC request ID and add `error.data.method`, plus string `handle`, `property`, and `parent` fields when supplied within the length bound. Values are not echoed. This context locates a failed object operation; it is not a general request tracing system.

| Code | Meaning |
|---|---|
| `-32601` | Method is not allowlisted |
| `-32602` | Invalid, missing, or unknown arguments |
| `-32603` | Internal failure or wrong execution thread |
| `-32040` | Unknown, released, or foreign handle |
| `-32041` | Object limit reached |
| `-32042` | Disallowed class/property, duplicate sibling name, or cycle |

Run `agent/tools/verify_objects.py` for real object operations over all three transports, rejected writes, graph invariants, stale/foreign handles, capacity recovery, and shutdown cleanup. `agent/tools/verify_mcp.py` covers the adapter lifecycle and errors through the MCP SDK.
