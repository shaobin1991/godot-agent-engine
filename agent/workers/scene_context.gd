extends RefCounted


static func inspect(context, params):
	var checked = context._arguments(params, ["targets", "ancestors", "children", "expected_revision", "expected_generation"], ["targets"])
	if not checked.ok:
		return checked
	checked = context.check_observation_version(params)
	if not checked.ok:
		return checked
	if not context.is_controlled_paused():
		return context.values.fail("Pause the session before reading development context")
	var ancestors = params.get("ancestors", 1)
	var children = params.get("children", 0)
	if not params.targets is Array or params.targets.is_empty() or params.targets.size() > 8:
		return context.values.fail("Context requires 1..8 explicit targets")
	if not context.values.integer(ancestors, 0, 4) or not context.values.integer(children, 0, 8):
		return context.values.fail("Context ancestors must be 0..4 and children 0..8")
	var targets = []
	var seen = {}
	for target in params.targets:
		if not target is Dictionary:
			return context.values.fail("Invalid context target")
		checked = context._arguments(target, ["handle", "path", "properties"])
		if not checked.ok:
			return checked
		if target.has("handle") == target.has("path"):
			return context.values.fail("Context target requires exactly one handle or scene-relative path")
		var handle = target.get("handle", "")
		if target.has("path"):
			var found = context._find({"path": target.path})
			if not found.ok:
				return found
			handle = found.value.handle
		var resolved = context.resolve(handle)
		if not resolved.ok:
			return resolved
		if seen.has(handle):
			return context.values.fail("Duplicate context target")
		seen[handle] = true
		var object = resolved.value
		var row = _read(context, object, target.get("properties", _defaults(object)))
		if not row.ok:
			return row
		row.value.ancestors = []
		row.value.children = []
		if object is Node:
			var parent = object.get_parent() if object != context.world else null
			for index in int(ancestors):
				if parent == null or (parent != context.world and not context.world.is_ancestor_of(parent)):
					break
				var parent_data = _read(context, parent, ["position", "size", "custom_minimum_size", "clip_contents"] if parent is Control else ["name"])
				if not parent_data.ok:
					return parent_data
				row.value.ancestors.append(parent_data.value)
				parent = parent.get_parent() if parent != context.world else null
			row.value.ancestors_truncated = parent != null
			var child_nodes = object.get_children()
			for index in mini(int(children), child_nodes.size()):
				var child = context.describe_object(child_nodes[index])
				if child.has("error"):
					return context.values.fail(child.error)
				row.value.children.append(child)
			row.value.children_truncated = child_nodes.size() > int(children)
		targets.append(row.value)
	var result = {"scope": "isolated_runtime", "saved_to_source": false,
		"property_getters_may_execute": true, "generation": context.generation, "revision": context.revision,
		"logical_tick": context.logical_tick, "physics_frames": Engine.get_physics_frames(),
		"layout_settlement": "not_certified", "targets": targets}
	if JSON.stringify(result).to_utf8_buffer().size() > 40000:
		return context.values.fail("Context exceeds its reply budget; request fewer targets, properties or relatives")
	return context.values.ok(result)


static func _defaults(object):
	if object is Control:
		return ["position", "size", "custom_minimum_size", "anchor_left", "anchor_top", "anchor_right", "anchor_bottom",
			"offset_left", "offset_top", "offset_right", "offset_bottom", "size_flags_horizontal", "size_flags_vertical", "mouse_filter"]
	if object is Node2D or object is Node3D:
		return ["position", "rotation", "scale", "visible"]
	return ["resource_name"] if object is Resource else ["name", "process_mode"]


static func _read(context, object, properties):
	var described = context.describe_object(object)
	if described.has("error"):
		return context.values.fail(described.error)
	var data = context.get_properties({"handle": described.handle, "properties": properties})
	if not data.ok:
		return data
	var metadata = []
	for name in properties:
		var info = context.values.property_info(object, name)
		if not info.ok:
			return info
		metadata.append({"name": name, "type": type_string(info.value.type), "hint": info.value.hint,
			"hint_string": str(info.value.hint_string).left(256), "editable": not bool(info.value.usage & PROPERTY_USAGE_READ_ONLY)})
	data.value.metadata = metadata
	if object is Control:
		var layout = context.Layout.inspect(context, {"handles": [described.handle]})
		if not layout.ok:
			return layout
		data.value.layout = layout.value.targets[0]
	return data
