extends RefCounted

const MAX_TARGETS = 8
const MAX_ANCESTORS = 64


static func inspect(context, params):
	var checked = context._arguments(params, ["handles", "tolerance"], ["handles"])
	if not checked.ok:
		return checked
	if not context.is_controlled_paused():
		return context.values.fail("Pause the session before inspecting layout")
	var targets = params.handles
	var tolerance = params.get("tolerance", 0.5)
	if not targets is Array or targets.is_empty() or targets.size() > MAX_TARGETS:
		return context.values.fail("Layout inspection requires 1..8 Control handles")
	if typeof(tolerance) not in [TYPE_INT, TYPE_FLOAT] or not is_finite(tolerance) or tolerance < 0 or tolerance > 16:
		return context.values.fail("Layout tolerance must be a finite number in 0..16 viewport units")
	var seen = {}
	var result = []
	for handle in targets:
		var resolved = context.resolve(handle)
		if not resolved.ok:
			return resolved
		if seen.has(handle) or not resolved.value is Control:
			return context.values.fail("Layout targets must be distinct Control handles")
		seen[handle] = true
		var row = _inspect_control(resolved.value, tolerance)
		if not row.ok:
			return context.values.fail(row.error)
		row.value.handle = handle
		result.append(row.value)
	return context.values.ok({"generation": context.generation, "revision": context.revision,
		"logical_tick": context.logical_tick, "physics_frames": Engine.get_physics_frames(),
		"process_frames": Engine.get_process_frames(), "coordinate_space": "own_viewport",
		"layout_settlement": "not_certified", "pixel_visibility": "not_evaluated",
		"input_hit_test": "not_evaluated", "tolerance": tolerance, "targets": result})


static func _polygon(control: Control):
	var transform = control.get_global_transform_with_canvas()
	var size = control.get_size()
	return PackedVector2Array([transform * Vector2.ZERO, transform * Vector2(size.x, 0),
		transform * size, transform * Vector2(0, size.y)])


static func _bounds(points):
	var rect = Rect2(points[0], Vector2.ZERO)
	for point in points:
		rect = rect.expand(point)
	return rect


static func _area(points):
	var total = 0.0
	for index in points.size():
		total += points[index].cross(points[(index + 1) % points.size()])
	return absf(total) * 0.5


static func _intersection_area(points, rect):
	if not rect.has_area():
		return 0.0
	var polygon = PackedVector2Array([rect.position, Vector2(rect.end.x, rect.position.y),
		rect.end, Vector2(rect.position.x, rect.end.y)])
	var total = 0.0
	for part in Geometry2D.intersect_polygons(points, polygon):
		total += _area(part)
	return total


static func _rect_array(rect):
	return [rect.position.x, rect.position.y, rect.size.x, rect.size.y]


static func _finite(points):
	for point in points:
		if not point.is_finite() or absf(point.x) > 10000000 or absf(point.y) > 10000000:
			return false
	return true


static func _inspect_control(control: Control, tolerance):
	var points = _polygon(control)
	if not _finite(points):
		return {"ok": false, "error": "Layout coordinates must be finite and within +/-10000000 viewport units"}
	var viewport: Viewport = control.get_viewport()
	var viewport_rect = viewport.get_visible_rect()
	var bounds = _bounds(points)
	var clip = viewport_rect
	var causes = []
	var clip_count = 0
	var unknown = []
	var layers = []
	# Static native calls avoid user scripts shadowing non-virtual geometry getters.
	var item: CanvasItem = control
	var boundary: Node
	var depth = 0
	while item is CanvasItem:
		if depth >= MAX_ANCESTORS:
			return {"ok": false, "error": "Layout CanvasItem chain exceeds 64 nodes"}
		if (item.get_visibility_layer() & viewport.get_canvas_cull_mask()) == 0:
			layers.append(depth)
		if item.get_clip_children_mode() != CanvasItem.CLIP_CHILDREN_DISABLED and not "canvas_item_clip_children" in unknown:
			unknown.append("canvas_item_clip_children")
		if item is CanvasGroup and not "canvas_group" in unknown:
			unknown.append("canvas_group")
		if item.is_set_as_top_level():
			break
		var parent: Node = item.get_parent()
		var parent_control: Control = parent as Control
		if parent_control != null and parent_control.is_clipping_contents():
			var parent_points = _polygon(parent_control)
			if not _finite(parent_points):
				return {"ok": false, "error": "Ancestor layout coordinates exceed the finite coordinate budget"}
			var transform = parent_control.get_global_transform_with_canvas()
			# Rotated clipping and input picking use different rules; do not infer either from a polygon overlap.
			if transform.x.y != 0.0 or transform.y.x != 0.0:
				if not "rotated_or_skewed_ancestor_clip" in unknown:
					unknown.append("rotated_or_skewed_ancestor_clip")
			else:
				clip = clip.intersection(_bounds(parent_points))
			clip_count += 1
			if causes.size() < 8:
				causes.append({"canvas_depth": depth + 1, "name": str(parent_control.get_name()).left(64)})
		boundary = parent
		item = parent as CanvasItem
		depth += 1
	var layer: CanvasLayer = boundary as CanvasLayer
	if layer != null and layer.get_custom_viewport() != null and layer.get_custom_viewport() != viewport:
		return {"ok": false, "error": "Custom CanvasLayer viewport routing is not supported by layout inspection"}
	var overflow = {"left": maxf(viewport_rect.position.x - bounds.position.x, 0),
		"top": maxf(viewport_rect.position.y - bounds.position.y, 0),
		"right": maxf(bounds.end.x - viewport_rect.end.x, 0),
		"bottom": maxf(bounds.end.y - viewport_rect.end.y, 0)}
	var area = _area(points)
	var viewport_area = _intersection_area(points, viewport_rect)
	var remaining_area = _intersection_area(points, clip) if unknown.is_empty() else null
	var issues = []
	if area <= 0.00001:
		issues.append("degenerate_geometry")
	for amount in overflow.values():
		if amount > tolerance:
			issues.append("viewport_overflow")
			break
	if not control.is_visible_in_tree():
		issues.append("hidden_in_tree")
	if not layers.is_empty():
		issues.append("canvas_layer_filter")
	if remaining_area != null and remaining_area + 0.00001 < viewport_area:
		issues.append("ancestor_clipping")
	if not unknown.is_empty():
		issues.append("clipping_not_certified")
	return {"ok": true, "value": {"viewport": str(viewport.get_name()).left(64),
		"viewport_rect": _rect_array(viewport_rect), "bounds": _rect_array(bounds),
		"overflow": overflow, "geometry_area": area, "viewport_intersection_area": viewport_area,
		"remaining_geometry_area": remaining_area, "clip_ancestors": causes,
		"clip_ancestor_count": clip_count, "clip_ancestors_truncated": clip_count > causes.size(),
		"filtered_canvas_depths": layers, "tree_visible": control.is_visible_in_tree(),
		"unknown": unknown, "issues": issues,
		"geometry_scope": "Control rectangles; excludes raster rounding, interpolation and custom drawing"}}
