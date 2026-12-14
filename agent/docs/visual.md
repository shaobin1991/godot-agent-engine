# Frame inspection and recording

English | [简体中文](visual.zh.md)

[Documentation](README.md)

Start with [a paused scene](sessions.md). For geometry checks, use `inspect_layout`. For pixels, open with `rendering: true` and use `observe` to read state and image at the same tick.

With `rendering=true`, `capture` returns actual root-viewport PNG pixels and metadata, optionally with up to eight `inspect` queries using the `get` shape. It checks that inspected state did not change while drawing. Drawing does not advance physics/process frames; normal rendering notifications and pending deferred work can execute. Windows uses a hidden OpenGL window. [Linux](linux.md) uses a private Xvfb display with OpenGL. Headless sessions reject capture rather than returning a blank image.

## Ordered observations and targeted images

`observe` runs explicit `steps` (0–600, default 0), then reads `inspect` property queries (up to eight, using the `get` shape) and `layout_handles` (up to eight Controls). Optional `image` is a capture-options object; omit it for no rendering. The existing session serializes this entire operation, avoiding client-dependent ordering between separate step/read/capture calls.

```json
{"operation":"observe","params":{"steps":12,"inspect":[{"handle":"<state-handle>","properties":["health"]}],"layout_handles":["<ui-handle>"],"image":{"target":"<ui-handle>","padding":8}}}
```

Without an image, observation does not flush deferred work. With an image, capture explicitly flushes deferred work, samples selected state/layout, draws and checks those samples again. Drawing must not change the selected samples, scene generation or native frame counters. Results include `advanced`, frame/version metadata, `deferred_flushed`, `state`, `layout` and optional `image` metadata plus MCP image content. Input shape/handle/property checks precede advancement, but project execution can free a target or otherwise prevent later sampling. Such failures report the number of requested frames already run; simulation is not automatically rolled back. Use declared snapshots when replay needs rollback.

`capture` now accepts either `region: [x,y,width,height]` in rendered root-image pixels or `target: "<Control-handle>"` with optional integer `padding` (0–256). The same options are accepted inside `observe.image`. Regions are clipped to the root image and an empty intersection fails. Metadata reports full dimensions, the requested and returned regions, and cropped dimensions. Target capture uses the transformed Control rectangle, including rotation/scale, and requires its root viewport's logical size to match the image size; nested/custom viewport routing and root stretch need an explicit pixel region instead. Target bounds are not glyph/shader/occlusion bounds. Full capture remains available.

Cropping reduces returned pixels and PNG transfer; the root viewport is still rendered and read back in full. It does not establish reduced GPU work or a particular model-token saving. Rendering callbacks/deferred work retain the capture side effects described below. Run `python agent/tools/verify_development_workflow.py` for context → guarded edit → explicit export/publication, ordered samples, image-region equivalence and failure/cleanup checks.

## UI geometry without images

`inspect_layout` accepts `handles` (1–8 distinct Control handles) and optional `tolerance` (0–16, default 0.5 viewport units). It requires a paused session and uses native geometry getters in one serialized request. It does not draw, advance frames or flush deferred callbacks. For example:

```json
{"operation":"inspect_layout","params":{"handles":["<control-handle>"],"tolerance":0.5}}
```

The response identifies the generation, revision, logical tick and native frame counters. Each target reports its own viewport, bounds, per-side `overflow`, rectangle area inside the viewport, `remaining_geometry_area` after supported ancestor clips, `tree_visible`, filtered CanvasItem depths, `issues` and `unknown`. Tolerance only controls the viewport-overflow issue threshold; distances and areas are returned unchanged. Coordinates are logical units of the target's viewport, not desktop pixels. Camera and CanvasLayer transforms come from Godot; target rotation and negative scale use all four corners. A bare Node or `top_level` ends the CanvasItem clip/filter chain.

Ordinary axis-aligned Control ancestor clips are evaluated as geometry. Rotated/skewed ancestor clips, CanvasGroup and CanvasItem `clip_children` masks return unknown clipping with a null remaining area. Custom CanvasLayer routing to another viewport is rejected. Each CanvasItem chain is limited to 64 nodes; clip evidence includes at most eight names/depths, with an explicit total and truncation flag. Coordinates must be finite and within ±10000000 viewport units. Target count, invalid/stale/foreign handles and unsupported targets fail the whole request.

`layout_settlement: "not_certified"` means pending container sorts may still change the layout. Inspect reads the current state; it does not settle it implicitly. Explicit frame advancement or image capture may execute pending work. Deferred callbacks can change layout without advancing native frame counters or the controller revision; matching counters do not certify matching layout. `pixel_visibility` and `input_hit_test` are always `not_evaluated`: these rectangles exclude raster rounding, interpolation, custom drawing/shaders and occlusion. Nested viewports are evaluated locally, without claiming their final screen placement. A hidden or layer-filtered node can still have nonzero geometric area. Use images for appearance and input replay for interaction checks.

Run `python agent/tools/verify_scene_layout.py` for the default-MCP regression, including paused reads, deferred callbacks, clipping/transform cases, invalid handles, budgets and source isolation.

**Development builds only.** The examples below require matching development versions of the server and engine.

## Development branch queries and recording

Send these operations to `engine_session_call` with the scene paused.

```json
{"session_id":"<id>","operation":"query","params":{"class":"Node2D","group":"actors","name_contains":"Enemy","limit":0}}
```

```json
{"session_id":"<id>","operation":"record","params":{"frames":5,"stride":2}}
```

`query` scans up to 4,096 nodes in breadth-first order including the root. All supplied filters must match. Native classes include subclasses and names are case-sensitive. It returns relative paths and class names without allocating handles. Page with `offset` and `limit` (0–64, default 16). Pass `expected_generation` and `expected_revision` to reject stale pages.

For several totals, use `{"counts":[{"name_contains":"Enemy"},{"class":"Timer"},{"group":"actors"},{"class":"Control"}]}` as the `query` parameters. The returned `counts` array follows the input order. Supply 1–16 filters using the same three filter keys. An empty object matches every node. Matches can overlap. Only the version checks may accompany `counts`. Pagination and top-level filters are rejected.

`record` requires rendering. It samples the current image first and then every `stride` steps. The example advances eight frames and returns a local APNG path, hash, logical ticks and the last PNG. Record 2–60 samples spaced 1–60 steps apart, up to 600 steps and 24 million sampled pixels in total. There is no audio. Take a snapshot first if needed. Errors do not undo completed steps. Snapshots also preserve Timer node countdowns and pause flags, excluding SceneTreeTimer.

## Send only changed images

Keep the PNG and `sha256` from the first `capture`. Supply that value as `if_sha256` on the next `capture` or as `image.if_sha256` on `observe`. Omit the condition to receive the full PNG. Replace the placeholders with a session ID and a 64-digit hex digest.

```json
{"session_id":"<id>","operation":"observe","params":{"steps":2,"counts":[{"group":"actors"}],"image":{"if_sha256":"<sha256>"}}}
```

The engine steps, samples properties, layout and the viewport, then counts nodes. The `counts` array follows the same order as `query`. On a match, `image.unchanged` is true and the response includes fresh state and region metadata without an image attachment. Properties, layout and counts can still change. Read the current region even if the pixels match, since a crop can move.

Each session keeps the raw pixels of the last capture up to 8 MiB. For larger buffers it stores only their SHA-256 digest. Matching dimensions, format, pixels and requested digest skip PNG encoding and file output. Otherwise the engine checks SHA-256 after encoding. Every call still draws the viewport. Recording reuses identical consecutive images while preserving frame timing.

Add `image` to `snapshot_restore` for a post-restore capture. Only `region` and `if_sha256` are accepted. Old handles expire. If drawing fails after restoration, the result includes `restored: true`, the new root handle and `image_error`. Retry capture with the restored scene.

[Restore a snapshot before repeating a recording](snapshots.md)
