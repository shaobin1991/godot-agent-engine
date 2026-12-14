extends RefCounted

var context
var snapshots = {}
var serial = 0
var value_count = 0


func _init(owner):
	context = owner


func fail(message):
	return context.values.fail(message)


func freeze(value, depth = 0):
	value_count += 1
	if depth > 16 or value_count > 65536:
		return fail("Snapshot value graph exceeds its depth or entry budget")
	if value == null:
		return context.values.ok({"kind": "value", "value": null})
	if value is Node:
		if value != context.world and not context.world.is_ancestor_of(value):
			return fail("Declared node reference points outside the captured scene")
		return context.values.ok({"kind": "node", "path": str(context.world.get_path_to(value))})
	if value is Resource:
		return context.values.ok({"kind": "resource", "value": value})
	if value is Array:
		if value.size() > 4096:
			return fail("Snapshot array exceeds 4096 entries")
		var items = []
		for item in value:
			var frozen = freeze(item, depth + 1)
			if not frozen.ok:
				return frozen
			items.append(frozen.value)
		return context.values.ok({"kind": "array", "items": items, "type": value.get_typed_builtin(),
			"class": value.get_typed_class_name(), "script": value.get_typed_script()})
	if value is Dictionary:
		if value.size() > 4096:
			return fail("Snapshot dictionary exceeds 4096 entries")
		var entries = []
		for key in value:
			var frozen_key = freeze(key, depth + 1)
			var frozen_value = freeze(value[key], depth + 1)
			if not frozen_key.ok or not frozen_value.ok:
				return frozen_key if not frozen_key.ok else frozen_value
			entries.append([frozen_key.value, frozen_value.value])
		return context.values.ok({"kind": "dictionary", "items": entries,
			"key_type": value.get_typed_key_builtin(), "key_class": value.get_typed_key_class_name(), "key_script": value.get_typed_key_script(),
			"value_type": value.get_typed_value_builtin(), "value_class": value.get_typed_value_class_name(), "value_script": value.get_typed_value_script()})
	if typeof(value) in [TYPE_OBJECT, TYPE_CALLABLE, TYPE_SIGNAL, TYPE_RID]:
		return fail("Snapshot cannot serialize this object, callable, signal or RID")
	return context.values.ok({"kind": "value", "value": value})


func thaw(value, root_node):
	match value.kind:
		"node":
			var node = root_node.get_node_or_null(NodePath(value.path))
			return context.values.ok(node) if node != null else fail("Snapshot node reference is missing")
		"resource", "value":
			return context.values.ok(value.value)
		"array":
			var items = []
			for item in value.items:
				var decoded = thaw(item, root_node)
				if not decoded.ok:
					return decoded
				items.append(decoded.value)
			return context.values.ok(Array(items, value.type, value["class"], value.script))
		"dictionary":
			var entries = {}
			for pair in value.items:
				var key = thaw(pair[0], root_node)
				var item = thaw(pair[1], root_node)
				if not key.ok or not item.ok:
					return key if not key.ok else item
				entries[key.value] = item.value
			return context.values.ok(Dictionary(entries, value.key_type, value.key_class, value.key_script,
				value.value_type, value.value_class, value.value_script))
	return fail("Invalid snapshot value")


func physics_state(nodes):
	var bodies = []
	for node in nodes:
		var path = str(context.world.get_path_to(node))
		if node is RigidBody2D:
			var rid = node.get_rid()
			bodies.append({"path": path, "dimension": 2,
				"transform": PhysicsServer2D.body_get_state(rid, PhysicsServer2D.BODY_STATE_TRANSFORM),
				"linear_velocity": PhysicsServer2D.body_get_state(rid, PhysicsServer2D.BODY_STATE_LINEAR_VELOCITY),
				"angular_velocity": PhysicsServer2D.body_get_state(rid, PhysicsServer2D.BODY_STATE_ANGULAR_VELOCITY),
				"sleeping": PhysicsServer2D.body_get_state(rid, PhysicsServer2D.BODY_STATE_SLEEPING)})
		elif node is RigidBody3D:
			var rid = node.get_rid()
			bodies.append({"path": path, "dimension": 3,
				"transform": PhysicsServer3D.body_get_state(rid, PhysicsServer3D.BODY_STATE_TRANSFORM),
				"linear_velocity": PhysicsServer3D.body_get_state(rid, PhysicsServer3D.BODY_STATE_LINEAR_VELOCITY),
				"angular_velocity": PhysicsServer3D.body_get_state(rid, PhysicsServer3D.BODY_STATE_ANGULAR_VELOCITY),
				"sleeping": PhysicsServer3D.body_get_state(rid, PhysicsServer3D.BODY_STATE_SLEEPING)})
	return bodies


func restore_physics(root_node, bodies):
	for body in bodies:
		var node = root_node.get_node_or_null(NodePath(body.path))
		if body.dimension == 2 and node is RigidBody2D:
			var rid = node.get_rid()
			PhysicsServer2D.body_set_state(rid, PhysicsServer2D.BODY_STATE_TRANSFORM, body.transform)
			PhysicsServer2D.body_set_state(rid, PhysicsServer2D.BODY_STATE_LINEAR_VELOCITY, body.linear_velocity)
			PhysicsServer2D.body_set_state(rid, PhysicsServer2D.BODY_STATE_ANGULAR_VELOCITY, body.angular_velocity)
			PhysicsServer2D.body_set_state(rid, PhysicsServer2D.BODY_STATE_SLEEPING, body.sleeping)
		elif body.dimension == 3 and node is RigidBody3D:
			var rid = node.get_rid()
			PhysicsServer3D.body_set_state(rid, PhysicsServer3D.BODY_STATE_TRANSFORM, body.transform)
			PhysicsServer3D.body_set_state(rid, PhysicsServer3D.BODY_STATE_LINEAR_VELOCITY, body.linear_velocity)
			PhysicsServer3D.body_set_state(rid, PhysicsServer3D.BODY_STATE_ANGULAR_VELOCITY, body.angular_velocity)
			PhysicsServer3D.body_set_state(rid, PhysicsServer3D.BODY_STATE_SLEEPING, body.sleeping)
		else:
			return fail("Snapshot rigid body is missing or has the wrong dimension")
	return context.values.ok(true)


func create(declarations):
	if context.pointer_buttons != 0 or context.input_events.any(func(event): return str(event.get("kind", "action")).begins_with("pointer")):
		return fail("Release and step pointer input before taking a snapshot")
	if not context.is_controlled_paused() or snapshots.size() >= 8:
		return fail("Snapshots require a paused session and fewer than eight retained snapshots")
	if not declarations is Array or declarations.size() > 32:
		return fail("Expected at most 32 declared property targets")
	context.flush_deferred_changes()
	var collected = context.collect_nodes(512)
	if not collected.ok:
		return collected
	var nodes = collected.value
	value_count = 0
	var extra = {}
	for target in declarations:
		if not target is Dictionary or target.size() != 2 or not target.get("properties") is Array or target.properties.size() > 32:
			return fail("Each declaration requires a handle and at most 32 property names")
		var resolved = context.resolve(target.get("handle"))
		if not resolved.ok:
			return resolved
		if not extra.has(resolved.value):
			extra[resolved.value] = []
		for name in target.properties:
			var property = context.values.property_info(resolved.value, name)
			if not property.ok or property.value.usage & PROPERTY_USAGE_READ_ONLY:
				return fail("Declared property is unavailable or read-only")
			if not name in extra[resolved.value]:
				extra[resolved.value].append(name)
	var records = []
	for node in nodes:
		var fields = {}
		for property in node.get_property_list():
			if property.usage & PROPERTY_USAGE_STORAGE and not property.usage & PROPERTY_USAGE_READ_ONLY and property.name not in ["script", "owner", "scene_file_path"]:
				fields[property.name] = true
		for name in extra.get(node, []):
			fields[name] = true
		var values = {}
		for name in fields:
			var frozen = freeze(node.get(name))
			if not frozen.ok:
				return fail(str(node.name) + "." + name + ": " + frozen.error)
			values[name] = frozen.value
		var frozen_owner = freeze(node.owner)
		if not frozen_owner.ok:
			return frozen_owner
		var timer = {"remaining": node.time_left, "paused": node.paused} if node is Timer else null
		records.append({"timer": timer, "path": str(context.world.get_path_to(node)), "class": node.get_class(), "script": node.get_script(), "owner": frozen_owner.value,
			"fields": values, "scene_file_path": node.scene_file_path, "groups": node.get_groups(),
			"processing": [node.is_processing(), node.is_physics_processing(), node.is_processing_input(),
				node.is_processing_unhandled_input(), node.is_processing_unhandled_key_input(), node.is_processing_shortcut_input()]})
	var resource_fields = []
	for object in extra:
		if object is Resource:
			var fields = {}
			for name in extra[object]:
				var frozen = freeze(object.get(name))
				if not frozen.ok:
					return frozen
				fields[name] = frozen.value
			resource_fields.append({"resource": object, "fields": fields})
	var owners = []
	for node in nodes:
		owners.append(node.owner)
		if node != context.world:
			node.owner = context.world
	var packed = PackedScene.new()
	var packed_error = packed.pack(context.world)
	for index in nodes.size():
		nodes[index].owner = owners[index]
	if packed_error != OK:
		return fail("Scene could not be packed")
	var input_state = context.capture_action_state()
	if input_state.has("error"):
		return fail(input_state.error)
	var data = {"packed": packed, "nodes": records, "resources": resource_fields, "owned_resources": context.owned_resources.values(),
		"physics": physics_state(nodes), "logical_tick": context.logical_tick, "input": input_state,
		"queued_inputs": context.input_events.duplicate(true), "tree_paused": context.paused}
	var container = Resource.new()
	container.set_meta("state", data)
	var budget = _budget(container, {"bytes": 0, "entries": 0, "resources": {}}, 0)
	if not budget.ok:
		return budget
	# One Godot duplication session preserves aliases while keeping original script paths.
	var frozen = container.duplicate_deep(Resource.DEEP_DUPLICATE_ALL)
	if frozen == null:
		return fail("Snapshot resources could not be duplicated")
	serial += 1
	var identifier = context.identity + ":snapshot:" + str(serial)
	var path = "user://agent-snapshots/" + str(serial) + ".tres"
	DirAccess.make_dir_recursive_absolute("user://agent-snapshots")
	if ResourceSaver.save(frozen, path) != OK:
		return fail("Snapshot could not be saved")
	if FileAccess.open(path, FileAccess.READ).get_length() > 32 * 1024 * 1024:
		DirAccess.remove_absolute(path)
		return fail("Snapshot exceeds 32 MiB")
	if ResourceLoader.load(path, "", ResourceLoader.CACHE_MODE_IGNORE_DEEP) == null:
		DirAccess.remove_absolute(path)
		return fail("Snapshot failed reload validation")
	snapshots[identifier] = {"path": path, "sha256": FileAccess.get_sha256(path)}
	return context.values.ok({"snapshot_id": identifier, "nodes": nodes.size(), "bodies": data.physics.size(),
		"sha256": snapshots[identifier].sha256, "logical_tick": context.logical_tick,
		"scope": "scene graph, stored/declared properties, shared resources, held input and rigid-body transform/velocity/sleep; excludes script stacks, deferred queues, contacts/solver caches, GPU and external state"})


func restore(identifier):
	if context.pointer_buttons != 0 or context.input_events.any(func(event): return str(event.get("kind", "action")).begins_with("pointer")):
		return fail("Release and step pointer input before restoring a snapshot")
	if not context.is_controlled_paused() or not snapshots.has(identifier):
		return fail("Snapshot is unknown, foreign, released, or the session is running")
	var snapshot = snapshots[identifier]
	if FileAccess.get_sha256(snapshot.path) != snapshot.sha256:
		return fail("Snapshot file changed")
	var container = ResourceLoader.load(snapshot.path, "", ResourceLoader.CACHE_MODE_IGNORE_DEEP)
	if container == null:
		return fail("Snapshot cannot be loaded")
	var data = container.get_meta("state")
	var input_checked = context.restore_action_state(data.input, true)
	if input_checked.has("error"):
		return fail(input_checked.error)
	for event in data.queued_inputs:
		if not InputMap.has_action(event.action):
			return fail("InputMap changed since the snapshot")
	var old_input = context.capture_action_state()
	if old_input.has("error"):
		return fail(old_input.error)
	var replacement = data.packed.instantiate()
	if replacement == null:
		context.restore_action_state(old_input)
		return fail("Snapshot graph cannot be instantiated")
	if not _matches_graph(replacement, data.nodes):
		replacement.free()
		context.restore_action_state(old_input)
		return fail("Snapshot constructors changed the recorded graph")
	for record in data.nodes:
		var node = replacement.get_node_or_null(NodePath(record.path))
		if node == null or node.get_class() != record["class"]:
			replacement.free()
			context.restore_action_state(old_input)
			return fail("Snapshot constructor changed the recorded graph")
		node.set_script(null)
	var old = context.world
	var old_bodies = []
	if is_instance_valid(old):
		var old_nodes = context.collect_nodes(4096)
		if not old_nodes.ok:
			replacement.free()
			context.restore_action_state(old_input)
			return old_nodes
		old_bodies = physics_state(old_nodes.value)
		context.root.remove_child(old)
	context.root.add_child(replacement)
	context.current_scene = replacement
	var applied = _apply(data, replacement)
	if applied.ok:
		var restored_input = context.restore_action_state(data.input)
		if restored_input.has("error"):
			applied = fail(restored_input.error)
	if not applied.ok:
		context.root.remove_child(replacement)
		replacement.free()
		if is_instance_valid(old):
			context.root.add_child(old)
			context.current_scene = old
			restore_physics(old, old_bodies)
		else:
			context.current_scene = null
		context.restore_action_state(old_input)
		return applied
	context.world = replacement
	context.current_scene = replacement
	context.owned_resources.clear()
	for resource in data.owned_resources:
		context.owned_resources[resource.get_instance_id()] = resource
	context.logical_tick = data.logical_tick
	context.input_events.assign(data.queued_inputs)
	context.paused = data.tree_paused
	if is_instance_valid(old):
		old.free()
	context.invalidate_handles()
	return context.values.ok({"restored": true, "snapshot_id": identifier, "root": context.describe_object(replacement),
		"logical_tick": context.logical_tick, "generation": context.generation})


func _apply(data, replacement):
	for record in data.nodes:
		var node = replacement.get_node(NodePath(record.path))
		if record.script != null:
			node.set_script(record.script)
			if not _matches_graph(replacement, data.nodes):
				return fail("Snapshot constructors changed the recorded graph")
	for record in data.nodes:
		var node = replacement.get_node(NodePath(record.path))
		node.scene_file_path = record.scene_file_path
		for name in record.fields:
			var value = thaw(record.fields[name], replacement)
			if not value.ok:
				return value
			node.set(name, value.value)
			if not is_instance_valid(node):
				return fail("Snapshot setter freed its node")
			if not context.values.equal(node.get(name), value.value):
				return fail("Snapshot setter rejected property: " + name)
		if node is Timer:
			var interval = node.wait_time
			var automatic = node.autostart
			node.stop()
			if record.timer.remaining > 0:
				node.start(record.timer.remaining)
				node.wait_time = interval
			node.autostart = automatic
			node.paused = record.timer.paused
		for group in record.groups:
			if not node.is_in_group(group):
				node.add_to_group(group)
		node.set_process(record.processing[0])
		node.set_physics_process(record.processing[1])
		node.set_process_input(record.processing[2])
		node.set_process_unhandled_input(record.processing[3])
		node.set_process_unhandled_key_input(record.processing[4])
		node.set_process_shortcut_input(record.processing[5])
	for target in data.resources:
		for name in target.fields:
			var value = thaw(target.fields[name], replacement)
			if not value.ok:
				return value
			target.resource.set(name, value.value)
			if not context.values.equal(target.resource.get(name), value.value):
				return fail("Snapshot resource setter rejected: " + name)
	if not _matches_graph(replacement, data.nodes):
		return fail("Snapshot setters changed the recorded graph")
	for record in data.nodes:
		var owner = thaw(record.owner, replacement)
		if not owner.ok:
			return owner
		replacement.get_node(NodePath(record.path)).owner = owner.value
	return restore_physics(replacement, data.physics)


func _matches_graph(root_node, records):
	if not is_instance_valid(root_node) or root_node.find_children("*", "", true, false).size() + 1 != records.size():
		return false
	for record in records:
		var node = root_node.get_node_or_null(NodePath(record.path))
		if node == null or node.get_class() != record["class"]:
			return false
	return true


func release(identifier):
	if not snapshots.has(identifier):
		return fail("Unknown, foreign or released snapshot")
	DirAccess.remove_absolute(snapshots[identifier].path)
	snapshots.erase(identifier)
	return context.values.ok({"released": true})


func _budget(value, state, depth):
	state.entries += 1
	state.bytes += 32
	if depth > 32 or state.entries > 65536 or state.bytes > 32 * 1024 * 1024:
		return fail("Snapshot resource graph exceeds its entry, depth or estimated 32 MiB budget")
	if value is Resource:
		if state.resources.has(value.get_instance_id()):
			return context.values.ok(true)
		if state.resources.size() >= 256:
			return fail("Snapshot exceeds 256 resources")
		state.resources[value.get_instance_id()] = true
		if value is Script:
			if value.resource_path.is_empty():
				state.bytes += value.get_source_code().to_utf8_buffer().size()
			return context.values.ok(true)
		if value is Texture2D:
			state.bytes += value.get_width() * value.get_height() * 4
		for property in value.get_property_list():
			if property.usage & PROPERTY_USAGE_STORAGE:
				var checked = _budget(value.get(property.name), state, depth + 1)
				if not checked.ok:
					return checked
	elif value is Dictionary:
		for key in value:
			var key_checked = _budget(key, state, depth + 1)
			var checked = _budget(value[key], state, depth + 1)
			if not key_checked.ok or not checked.ok:
				return key_checked if not key_checked.ok else checked
	elif value is Array:
		for item in value:
			var checked = _budget(item, state, depth + 1)
			if not checked.ok:
				return checked
	elif value is String or value is StringName:
		state.bytes += str(value).to_utf8_buffer().size()
	elif typeof(value) == TYPE_PACKED_STRING_ARRAY:
		for item in value:
			state.bytes += item.to_utf8_buffer().size() + 16
	elif typeof(value) in [TYPE_PACKED_BYTE_ARRAY, TYPE_PACKED_INT32_ARRAY, TYPE_PACKED_INT64_ARRAY, TYPE_PACKED_FLOAT32_ARRAY,
		TYPE_PACKED_FLOAT64_ARRAY, TYPE_PACKED_VECTOR2_ARRAY, TYPE_PACKED_VECTOR3_ARRAY, TYPE_PACKED_COLOR_ARRAY, TYPE_PACKED_VECTOR4_ARRAY]:
		var stride = {TYPE_PACKED_BYTE_ARRAY: 1, TYPE_PACKED_INT32_ARRAY: 4, TYPE_PACKED_INT64_ARRAY: 8,
			TYPE_PACKED_FLOAT32_ARRAY: 4, TYPE_PACKED_FLOAT64_ARRAY: 8, TYPE_PACKED_VECTOR2_ARRAY: 8, TYPE_PACKED_VECTOR3_ARRAY: 12,
			TYPE_PACKED_COLOR_ARRAY: 16, TYPE_PACKED_VECTOR4_ARRAY: 16}
		state.bytes += value.size() * stride[typeof(value)]
	if state.bytes > 32 * 1024 * 1024:
		return fail("Snapshot exceeds its estimated 32 MiB resource budget")
	return context.values.ok(true)
