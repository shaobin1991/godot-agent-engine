extends AgentSceneTree

const Values = preload("scene_values.gd")
const Snapshots = preload("scene_snapshots.gd")
const Shutdown = preload("scene_shutdown.gd")
const Layout = preload("scene_layout.gd")
const Development = preload("scene_context.gd")
const Observation = preload("scene_observation.gd")
const PropertyEdits = preload("scene_property_edits.gd")
const NODE_CLASSES = ["Node", "Node2D", "Node3D", "Control", "ColorRect", "Label", "Button", "Sprite2D", "MeshInstance3D",
	"Camera2D", "Camera3D", "StaticBody2D", "RigidBody2D", "CharacterBody2D", "CollisionShape2D",
	"StaticBody3D", "RigidBody3D", "CharacterBody3D", "CollisionShape3D", "CanvasLayer"]
const RESOURCE_CLASSES = ["Gradient", "GradientTexture2D", "Curve", "Curve2D", "Curve3D", "StandardMaterial3D", "ShaderMaterial",
	"RectangleShape2D", "CircleShape2D", "CapsuleShape2D", "BoxShape3D", "SphereShape3D", "CapsuleShape3D", "BoxMesh", "SphereMesh"]

var identity = ""
var generation = 1
var serial = 0
var revision = 0
var logical_tick = 0
var world: Node
var values
var snapshot_store
var handles = {}
var object_ids = {}
var owned_resources = {}
var input_events = []
var pointer_buttons = 0
var pointer_position := Vector2.ZERO
var rendering = false
var export_serial = 0
var last_pixels = PackedByteArray()
var last_size = Vector2i.ZERO
var last_format = -1
var last_png_hash = ""
var startup_error = ""


func _agent_ready():
	values = Values.new(self)
	snapshot_store = Snapshots.new(self)
	if not has_method("capture_action_state") or not has_method("restore_action_state"):
		startup_error = "Rebuild the full Agent editor: native action snapshot support is missing"
		push_error(startup_error)
		return
	var arguments = OS.get_cmdline_user_args()
	if arguments.size() != 1:
		push_error("Runtime session requires an owned configuration file")
		return
	var config = JSON.parse_string(FileAccess.get_file_as_string(arguments[0]))
	if not config is Dictionary:
		push_error("Invalid runtime session configuration")
		return
	identity = config.identity
	rendering = config.rendering
	root.size = Vector2i(config.width, config.height)
	root.content_scale_size = root.size
	if current_scene != null:
		world = current_scene
	else:
		var packed = ResourceLoader.load(config.scene, "PackedScene", ResourceLoader.CACHE_MODE_IGNORE_DEEP)
		if packed == null:
			push_error("Runtime session scene cannot be loaded")
			return
		world = packed.instantiate()
		root.add_child(world)
		current_scene = world


func _agent_before_step(_delta):
	logical_tick += 1
	revision += 1
	for request in input_events:
		if request.get("kind", "action") == "pointer_motion":
			var event = InputEventMouseMotion.new()
			event.position = Vector2(request.x, request.y)
			event.global_position = event.position
			event.relative = event.position - pointer_position
			event.button_mask = pointer_buttons
			pointer_position = event.position
			Input.parse_input_event(event)
		elif request.get("kind", "action") in ["pointer", "pointer_wheel"]:
			var event = InputEventMouseButton.new()
			event.position = Vector2(request.x, request.y)
			event.global_position = event.position
			event.button_index = request.button
			event.pressed = request.get("pressed", true)
			if request.kind == "pointer_wheel":
				event.factor = request.factor
			else:
				var mask = 1 << (request.button - 1)
				pointer_buttons = (pointer_buttons | mask) if request.pressed else (pointer_buttons & ~mask)
			event.button_mask = pointer_buttons
			pointer_position = event.position
			Input.parse_input_event(event)
			if request.kind == "pointer_wheel":
				Input.flush_buffered_events()
				var released = event.duplicate()
				released.pressed = false
				Input.parse_input_event(released)
		else:
			var event = InputEventAction.new()
			event.action = request.action
			event.pressed = request.pressed
			event.strength = request.strength
			Input.parse_input_event(event)
		Input.flush_buffered_events()
	input_events.clear()
	Input.flush_buffered_events()


func invalidate_handles():
	generation += 1
	handles.clear()
	object_ids.clear()
	revision += 1


func ensure_world():
	if current_scene != null and current_scene != world:
		world = current_scene
		invalidate_handles()
	if not is_instance_valid(world) or not world.is_inside_tree():
		return values.fail("Controlled scene has exited; inspect the session logs")
	return values.ok(true)


func object_handle(object):
	if not is_instance_valid(object) or (object is Node and object != world and not world.is_ancestor_of(object)):
		return values.fail("Object is outside the controlled scene")
	if not object is Node and not object is Resource:
		return values.fail("Unsupported runtime object")
	var id = object.get_instance_id()
	if object_ids.has(id) and handles.has(object_ids[id]):
		return values.ok(object_ids[id])
	if handles.size() >= 1024:
		prune_handles()
		if handles.size() >= 1024:
			return values.fail("Runtime handle capacity reached; release unused handles")
	serial += 1
	var handle = identity + ":" + str(generation) + ":" + str(serial)
	handles[handle] = {"reference": weakref(object), "id": id}
	object_ids[id] = handle
	return values.ok(handle)


func prune_handles():
	for handle in handles.keys():
		if not is_instance_valid(handles[handle].reference.get_ref()):
			object_ids.erase(handles[handle].id)
			handles.erase(handle)


func resolve(handle):
	if not handle is String or not handle.begins_with(identity + ":" + str(generation) + ":") or not handles.has(handle):
		return values.fail("Unknown, stale or foreign runtime handle")
	var object = handles[handle].reference.get_ref()
	if not is_instance_valid(object):
		object_ids.erase(handles[handle].id)
		handles.erase(handle)
		return values.fail("Runtime object has been freed")
	if object is Node and object != world and not world.is_ancestor_of(object):
		return values.fail("Node has left the controlled scene")
	return values.ok(object)


func describe_object(object):
	var handle = object_handle(object)
	if not handle.ok:
		return {"error": handle.error}
	var description = {"handle": handle.value, "class": object.get_class(), "kind": "node" if object is Node else "resource"}
	if object is Node:
		description.name = str(object.name)
		description.path = str(world.get_path_to(object))
		description.children = object.get_child_count()
	else:
		description.name = object.resource_name
		description.path = object.resource_path
	return description


func collect_nodes(limit):
	var pending = [world]
	var index = 0
	while index < pending.size():
		var node = pending[index]
		index += 1
		if pending.size() + node.get_child_count() > limit:
			return values.fail("Scene exceeds the operation's node budget")
		pending.append_array(node.get_children())
	return values.ok(pending)


func _status():
	if not startup_error.is_empty():
		return {"scene_available": false, "startup_error": startup_error}
	ensure_world()
	return {"identity": identity, "generation": generation, "revision": revision, "logical_tick": logical_tick,
		"physics_frames": Engine.get_physics_frames(), "process_frames": Engine.get_process_frames(),
		"paused": is_controlled_paused(), "game_tree_paused": paused, "physics_hz": get_fixed_rate(),
		"delta": 1.0 / get_fixed_rate(), "control_error": get_control_error(), "rendering": rendering,
		"root": describe_object(world) if is_instance_valid(world) else null, "scene_available": is_instance_valid(world),
		"handles": handles.size(), "owned_resources": owned_resources.size(),
		"snapshots": snapshot_store.snapshots.size(), "process_id": OS.get_process_id()}


func _arguments(params, allowed, required = []):
	for key in params:
		if not key in allowed:
			return values.fail("Unknown parameter: " + str(key))
	for key in required:
		if not params.has(key):
			return values.fail("Missing parameter: " + key)
	return values.ok(true)


func check_observation_version(params):
	for key in ["expected_generation", "expected_revision"]:
		if params.has(key):
			var current = generation if key == "expected_generation" else revision
			if not values.integer(params[key], 0, 9007199254740991) or params[key] != current:
				return values.fail("Stale or invalid observation version: " + key)
	return values.ok(true)


func _agent_request(method, params):
	var ready = ensure_world()
	if not ready.ok and method not in ["runtime.status", "runtime.describe", "runtime.snapshot_restore", "runtime.snapshot_release", "runtime.pause", "runtime.resume", "runtime.prepare_close"]:
		return {"error": {"code": -32000, "message": ready.error}}
	var result
	match method:
		"runtime.prepare_close":
			result = _arguments(params, [])
			if result.ok:
				result = Shutdown.prepare(self)
		"runtime.status":
			result = _arguments(params, [])
			if result.ok:
				result = values.ok(_status())
		"runtime.describe":
			result = _arguments(params, [])
			if result.ok:
				result = values.ok({"node_classes": NODE_CLASSES, "resource_classes": RESOURCE_CLASSES,
					"max_count_filters": 16, "max_query_nodes": 4096, "max_query_results": 64, "max_handles": 1024, "max_owned_resources": 128, "max_snapshots": 8, "max_snapshot_nodes": 512,
					"layout_max_targets": Layout.MAX_TARGETS, "layout_max_ancestors": Layout.MAX_ANCESTORS,
					"fixed_delta": 1.0 / get_fixed_rate(), "snapshot_scope": "declared scene/resource/rigid-body state; no VM stacks, contacts, GPU or external state"})
		"runtime.find": result = _find(params)
		"runtime.query": result = _query(params)
		"runtime.nodes": result = _nodes(params)
		"runtime.get": result = get_properties(params)
		"runtime.inspect_layout": result = Layout.inspect(self, params)
		"runtime.context": result = Development.inspect(self, params)
		"runtime.observe": result = Observation.observe(self, params)
		"runtime.set": result = set_properties(params)
		"runtime.apply": result = _apply_changes(params)
		"runtime.create_node": result = _create_node(params)
		"runtime.free_node": result = _free_node(params)
		"runtime.reparent": result = _reparent(params)
		"runtime.create_resource": result = _create_resource(params)
		"runtime.load_resource": result = _load_resource(params)
		"runtime.release_resource": result = _release_resource(params)
		"runtime.release_handle": result = _release_handle(params)
		"runtime.pause", "runtime.resume":
			result = _arguments(params, [])
			if result.ok:
				set_controlled_paused(method == "runtime.pause")
				result = values.ok(_status())
		"runtime.step": result = _step(params)
		"runtime.input": result = queue_input(params)
		"runtime.pointer": result = queue_pointer(params)
		"runtime.snapshot_create":
			result = _arguments(params, ["properties"])
			if result.ok:
				result = snapshot_store.create(params.get("properties", []))
		"runtime.snapshot_restore": result = _restore_snapshot(params)
		"runtime.snapshot_release":
			result = _arguments(params, ["snapshot_id"], ["snapshot_id"])
			if result.ok:
				result = snapshot_store.release(params.snapshot_id)
		"runtime.export_resource": result = _export_resource(params)
		"runtime.export_scene": result = _export_scene(params)
		"runtime.capture": result = _capture(params)
		_:
			return {"error": {"code": -32601, "message": "Unknown runtime method"}}
	return {"result": result.value} if result.ok else {"error": {"code": -32602, "message": result.error}}


func _restore_snapshot(params):
	var checked = _arguments(params, ["snapshot_id", "image"], ["snapshot_id"])
	if not checked.ok:
		return checked
	if not params.has("image"):
		return snapshot_store.restore(params.snapshot_id)
	# Handles refer to the old generation. Only screen coordinates survive restore.
	if not params.image is Dictionary:
		return values.fail("Expected image options")
	checked = _arguments(params.image, ["region", "if_sha256"])
	if not checked.ok:
		return checked
	checked = Observation._image_arguments(self, params.image)
	if not checked.ok:
		return checked
	if params.image.has("region"):
		var r = params.image.region
		if not Rect2i(r[0], r[1], r[2], r[3]).intersects(Rect2i(Vector2i.ZERO, root.size)):
			return values.fail("Image region does not intersect the root image")
	var restored = snapshot_store.restore(params.snapshot_id)
	if not restored.ok:
		return restored
	var image = Observation.capture(self, params.image)
	if image.ok:
		restored.value.image = image.value
	else:
		# Restoration committed. The caller needs the new root even if drawing failed.
		restored.value.image_error = image.error
	return restored


func _find(params):
	var checked = _arguments(params, ["path"], ["path"])
	if not checked.ok:
		return checked
	var path = params.path
	if not path is String or path.length() > 256 or path.is_empty() or path.begins_with("/") or ":" in path or ".." in path.split("/"):
		return values.fail("Expected a relative path inside the controlled scene")
	var node = world.get_node_or_null(NodePath(path))
	if node == null:
		return values.fail("Scene node not found")
	var description = describe_object(node)
	return values.fail(description.error) if description.has("error") else values.ok(description)


func _matches_query(node, filter):
	return (not filter.has("class") or node.is_class(filter["class"])) \
		and (not filter.has("group") or node.is_in_group(filter.group)) \
		and (not filter.has("name_contains") or str(node.name).contains(filter.name_contains))


func validate_filters(filters, batched = true):
	var keys = ["class", "name_contains", "group"]
	if not filters is Array or filters.is_empty() or filters.size() > 16:
		return values.fail("Expected 1..16 count filters")
	for filter in filters:
		if not filter is Dictionary:
			return values.fail("Expected a filter object")
		if batched:
			var checked = _arguments(filter, keys)
			if not checked.ok:
				return checked
		for key in keys:
			if filter.has(key) and (not filter[key] is String or filter[key].is_empty() or filter[key].length() > 128):
				return values.fail("Expected a non-empty query string up to 128 characters")
		if filter.has("class") and not ClassDB.class_exists(filter["class"]):
			return values.fail("Unknown native class")
	return values.ok(true)


func _query(params):
	var batched = params.has("counts")
	var keys = ["class", "name_contains", "group"]
	var allowed = ["counts"] if batched else keys + ["limit", "offset"]
	var checked = _arguments(params, allowed + ["expected_generation", "expected_revision"])
	if not checked.ok:
		return checked
	checked = check_observation_version(params)
	if not checked.ok:
		return checked
	var offset = params.get("offset", 0)
	var limit = params.get("limit", 16)
	if not is_controlled_paused() or not values.integer(offset, 0, 4096) or not values.integer(limit, 0, 64):
		return values.fail("Pause before querying. Expected offset 0..4096 and limit 0..64")
	var filters = params.get("counts", [params])
	checked = validate_filters(filters, batched)
	if not checked.ok:
		return checked
	var all_nodes = collect_nodes(4096)
	if not all_nodes.ok:
		return all_nodes
	var result = {"scanned": all_nodes.value.size(), "generation": generation,
		"revision": revision, "logical_tick": logical_tick}
	if batched:
		var totals = []
		totals.resize(filters.size())
		totals.fill(0)
		for node in all_nodes.value:
			for index in filters.size():
				if _matches_query(node, filters[index]):
					totals[index] += 1
		result["counts"] = totals
		return values.ok(result)
	var matches = []
	var total = 0
	for node in all_nodes.value:
		if not _matches_query(node, params):
			continue
		if total >= offset and matches.size() < limit:
			var path = str(world.get_path_to(node))
			if path.length() > 256:
				return values.fail("Matched path exceeds the find limit")
			matches.append({"path": path, "class": node.get_class()})
		total += 1
	result.merge({"nodes": matches, "total": total, "offset": offset})
	if JSON.stringify(result).to_utf8_buffer().size() > 40000:
		return values.fail("Query exceeds reply budget. Reduce limit")
	return values.ok(result)


func _nodes(params):
	var checked = _arguments(params, ["parent", "offset", "limit"])
	if not checked.ok:
		return checked
	var parent = values.ok(world) if not params.has("parent") else resolve(params.parent)
	if not parent.ok or not parent.value is Node:
		return values.fail("Expected a scene-node parent handle")
	var offset = params.get("offset", 0)
	var limit = params.get("limit", 32)
	if not values.integer(offset, 0, 1000000) or not values.integer(limit, 1, 32):
		return values.fail("Node pagination requires offset >=0 and limit 1..32")
	var children = parent.value.get_children()
	var result = []
	for index in range(int(offset), mini(children.size(), int(offset + limit))):
		result.append(describe_object(children[index]))
	return values.ok({"parent": describe_object(parent.value), "nodes": result, "total": children.size()})


func get_properties(params):
	var checked = _arguments(params, ["handle", "properties"], ["handle", "properties"])
	if not checked.ok:
		return checked
	var resolved = resolve(params.handle)
	if not resolved.ok:
		return resolved
	if not params.properties is Array or params.properties.size() > 16:
		return values.fail("Expected at most 16 property names")
	var result = {}
	for name in params.properties:
		if result.has(name):
			return values.fail("Duplicate property name")
		var info = values.property_info(resolved.value, name)
		if not info.ok:
			return info
		var encoded = values.encode(resolved.value.get(name))
		if not encoded.ok:
			return encoded
		result[name] = encoded.value
	return values.ok({"object": describe_object(resolved.value), "properties": result})


func set_properties(params):
	var checked = _arguments(params, ["handle", "property", "value", "expected_revision", "expected_generation"], ["handle", "property", "value"])
	if not checked.ok:
		return checked
	checked = check_observation_version(params)
	if not checked.ok:
		return checked
	if not is_controlled_paused():
		return values.fail("Pause the session before editing objects")
	var resolved = resolve(params.handle)
	if not resolved.ok:
		return resolved
	var prepared = values.prepare_set(resolved.value, params.property, params.value)
	if not prepared.ok:
		return prepared
	var previous = resolved.value.get(params.property)
	resolved.value.set(params.property, prepared.value)
	if not is_instance_valid(resolved.value):
		return values.fail("Property setter freed its object; restore a snapshot or reopen the session")
	if not values.equal(resolved.value.get(params.property), prepared.value):
		resolved.value.set(params.property, previous)
		return values.fail("Property setter rejected the value or freed its object")
	revision += 1
	return get_properties({"handle": params.handle, "properties": [params.property]})


func _apply_changes(params):
	var checked = _arguments(params, ["changes", "expected_revision", "expected_generation", "rollback_scope"], ["changes"])
	if not checked.ok:
		return checked
	checked = check_observation_version(params)
	if not checked.ok:
		return checked
	if not is_controlled_paused() or not params.changes is Array or params.changes.is_empty() or params.changes.size() > 8:
		return values.fail("Apply requires a paused session and 1..8 property changes")
	if params.get("rollback_scope", "scene") not in ["scene", "properties"]:
		return values.fail("Rollback scope must be scene or properties")
	var declarations = []
	for change in params.changes:
		if not change is Dictionary:
			return values.fail("Invalid property change")
		var arguments = _arguments(change, ["handle", "property", "value"], ["handle", "property", "value"])
		if not arguments.ok:
			return arguments
		var object = resolve(change.handle)
		if not object.ok:
			return object
		var prepared = values.prepare_set(object.value, change.property, change.value)
		if not prepared.ok:
			return prepared
		declarations.append({"handle": change.handle, "properties": [change.property]})
	if params.get("rollback_scope", "scene") == "properties":
		return PropertyEdits.apply(self, params.changes)
	var captured = snapshot_store.create(declarations)
	if not captured.ok:
		return captured
	var identifier = captured.value.snapshot_id
	for change in params.changes:
		var applied = set_properties(change)
		if not applied.ok:
			var restored = snapshot_store.restore(identifier)
			snapshot_store.release(identifier)
			return values.ok({"applied": false, "rolled_back": restored.ok, "rollback_scope": "scene", "error": applied.error,
				"restore_error": "" if restored.ok else restored.error, "state": _status()})
	snapshot_store.release(identifier)
	return values.ok({"applied": true, "rolled_back": false, "rollback_scope": "scene", "state": _status()})


func _create_node(params):
	var checked = _arguments(params, ["class", "name", "parent"], ["class", "name"])
	if not checked.ok:
		return checked
	if not is_controlled_paused() or not params["class"] in NODE_CLASSES or not params.name is String or params.name.is_empty() or params.name.length() > 64 or params.name.validate_node_name() != params.name:
		return values.fail("Create requires a paused session, an allowlisted class and a valid node name")
	var parent = values.ok(world) if not params.has("parent") else resolve(params.parent)
	if not parent.ok or not parent.value is Node or parent.value.get_node_or_null(NodePath(params.name)) != null:
		return values.fail("Invalid parent or duplicate node name")
	var collected = collect_nodes(512)
	if not collected.ok or collected.value.size() >= 512:
		return values.fail("Scene creation node budget reached")
	var node = ClassDB.instantiate(params["class"])
	node.name = params.name
	parent.value.add_child(node)
	node.owner = world
	revision += 1
	return values.ok(describe_object(node))


func _free_node(params):
	var checked = _arguments(params, ["handle"], ["handle"])
	if not checked.ok:
		return checked
	var resolved = resolve(params.handle)
	if not is_controlled_paused() or not resolved.ok or not resolved.value is Node or resolved.value == world:
		return values.fail("Only a paused scene's non-root node can be freed")
	resolved.value.free()
	prune_handles()
	revision += 1
	return values.ok({"freed": true})


func _reparent(params):
	var checked = _arguments(params, ["handle", "parent"], ["handle", "parent"])
	if not checked.ok:
		return checked
	var node = resolve(params.handle)
	var parent = resolve(params.parent)
	if not is_controlled_paused() or not node.ok or not parent.ok or not node.value is Node or not parent.value is Node or node.value == world or node.value == parent.value or node.value.is_ancestor_of(parent.value):
		return values.fail("Invalid reparent operation")
	var existing = parent.value.get_node_or_null(NodePath(str(node.value.name)))
	if existing != null and existing != node.value:
		return values.fail("Destination already has that node name")
	node.value.reparent(parent.value, true)
	node.value.owner = world
	revision += 1
	return values.ok(describe_object(node.value))


func _create_resource(params):
	var checked = _arguments(params, ["class"], ["class"])
	if not checked.ok:
		return checked
	if not is_controlled_paused() or not params["class"] in RESOURCE_CLASSES or owned_resources.size() >= 128:
		return values.fail("Resource creation requires a paused session, an allowlisted class and free capacity")
	var resource = ClassDB.instantiate(params["class"])
	owned_resources[resource.get_instance_id()] = resource
	return values.ok(describe_object(resource))


func _resource_path(path):
	if not path is String or not path.begins_with("res://") or path.to_utf8_buffer().size() > 256 or path.simplify_path() != path or "\\" in path or ":" in path.substr(6) or path.get_extension() not in ["tres", "res", "tscn"]:
		return false
	for part in path.substr(6).split("/"):
		if part.is_empty() or part.begins_with(".") or part.ends_with(".") or part.ends_with(" "):
			return false
	return true


func _load_resource(params):
	var checked = _arguments(params, ["resource"], ["resource"])
	if not checked.ok:
		return checked
	if not is_controlled_paused() or not _resource_path(params.resource) or owned_resources.size() >= 128:
		return values.fail("Resource load requires a paused session, a canonical project resource path and free capacity")
	var resource = ResourceLoader.load(params.resource)
	if resource == null:
		return values.fail("Resource could not be loaded")
	owned_resources[resource.get_instance_id()] = resource
	return values.ok(describe_object(resource))


func _release_resource(params):
	var checked = _arguments(params, ["handle"], ["handle"])
	if not checked.ok:
		return checked
	var resolved = resolve(params.handle)
	if not resolved.ok or not resolved.value is Resource:
		return values.fail("Expected a resource handle")
	var id = resolved.value.get_instance_id()
	owned_resources.erase(id)
	object_ids.erase(id)
	handles.erase(params.handle)
	return values.ok({"released": true})


func _release_handle(params):
	var checked = _arguments(params, ["handle"], ["handle"])
	if not checked.ok:
		return checked
	var resolved = resolve(params.handle)
	if not resolved.ok:
		return resolved
	object_ids.erase(resolved.value.get_instance_id())
	handles.erase(params.handle)
	return values.ok({"released": true, "object_freed": false})


func _step(params):
	var checked = _arguments(params, ["steps", "delta"], ["steps"])
	if not checked.ok:
		return checked
	var delta = params.get("delta", 1.0 / get_fixed_rate())
	if not values.integer(params.steps, 1, 600) or typeof(delta) not in [TYPE_FLOAT, TYPE_INT]:
		return values.fail("Step requires 1..600 steps and the session's fixed delta")
	var report = advance_frames(int(params.steps), float(delta))
	if report.has("error"):
		return values.fail(str(report.error) + " Advanced: " + str(report.advanced))
	report.state = _status()
	return values.ok(report)


func queue_input(params):
	var checked = _arguments(params, ["action", "pressed", "strength"], ["action", "pressed"])
	if not checked.ok:
		return checked
	var strength = params.get("strength", 1.0)
	if not params.action is String or not InputMap.has_action(params.action) or not params.pressed is bool or typeof(strength) not in [TYPE_INT, TYPE_FLOAT] or not is_finite(float(strength)) or strength < 0 or strength > 1 or input_events.size() >= 64:
		return values.fail("Expected a known action, boolean pressed, strength 0..1 and fewer than 64 pending inputs")
	input_events.append({"action": params.action, "pressed": params.pressed, "strength": strength if params.pressed else 0.0})
	return values.ok({"queued": input_events.size(), "applies_before_next_physics_step": true})


func queue_pointer(params):
	var checked = _arguments(params, ["x", "y", "button", "pressed", "wheel", "factor"], ["x", "y"])
	if not checked.ok:
		return checked
	var button = params.get("button", 1)
	if not values.integer(button, 1, 3) or (params.has("pressed") and not params.pressed is bool) or input_events.size() >= 64 or (not params.has("pressed") and params.has("button")):
		return values.fail("Expected optional boolean pressed, button 1..3 only with pressed, and fewer than 64 pending inputs")
	for key in ["x", "y"]:
		if typeof(params[key]) not in [TYPE_INT, TYPE_FLOAT] or not is_finite(float(params[key])):
			return values.fail("Expected finite viewport coordinates")
	if params.x < 0 or params.y < 0 or params.x >= root.size.x or params.y >= root.size.y:
		return values.fail("Pointer is outside the session viewport")
	if params.has("wheel"):
		var buttons = {"up": MOUSE_BUTTON_WHEEL_UP, "down": MOUSE_BUTTON_WHEEL_DOWN, "left": MOUSE_BUTTON_WHEEL_LEFT, "right": MOUSE_BUTTON_WHEEL_RIGHT}
		var factor = params.get("factor", 1.0)
		if not params.wheel is String or not buttons.has(params.wheel) or params.has("button") or params.has("pressed"):
			return values.fail("Wheel requires up/down/left/right and cannot include button or pressed")
		if typeof(factor) not in [TYPE_INT, TYPE_FLOAT] or not is_finite(float(factor)) or factor <= 0 or factor > 10:
			return values.fail("Wheel factor must be finite in (0, 10]")
		input_events.append({"kind": "pointer_wheel", "x": params.x, "y": params.y, "button": int(buttons[params.wheel]), "factor": factor})
	elif params.has("factor"):
		return values.fail("Pointer factor requires a wheel direction")
	elif params.has("pressed"):
		input_events.append({"kind": "pointer", "x": params.x, "y": params.y, "button": int(button), "pressed": params.pressed})
	else:
		input_events.append({"kind": "pointer_motion", "x": params.x, "y": params.y})
	return values.ok({"queued": input_events.size(), "applies_before_next_physics_step": true})


func _export(resource, extension):
	if not is_controlled_paused():
		return values.fail("Pause the session before exporting")
	var checked = snapshot_store._budget(resource, {"bytes": 0, "entries": 0, "resources": {}}, 0)
	if not checked.ok:
		return checked
	export_serial += 1
	DirAccess.make_dir_recursive_absolute("user://agent-exports")
	var path = "user://agent-exports/" + str(export_serial) + "." + extension
	var frozen = resource.duplicate_deep(Resource.DEEP_DUPLICATE_ALL)
	if frozen == null or ResourceSaver.save(frozen, path) != OK:
		return values.fail("Resource export failed")
	if FileAccess.open(path, FileAccess.READ).get_length() > 2 * 1024 * 1024:
		DirAccess.remove_absolute(path)
		return values.fail("Resource export exceeds 2 MiB")
	if ResourceSaver.set_uid(path, ResourceUID.create_id()) != OK:
		DirAccess.remove_absolute(path)
		return values.fail("Export UID could not be assigned")
	if ResourceLoader.load(path, "", ResourceLoader.CACHE_MODE_IGNORE_DEEP) == null:
		return values.fail("Export failed reload validation")
	return values.ok({"file": ProjectSettings.globalize_path(path), "sha256": FileAccess.get_sha256(path), "format": extension,
		"class": resource.get_class(), "generation": generation})


func _export_resource(params):
	var checked = _arguments(params, ["handle", "format"], ["handle"])
	if not checked.ok:
		return checked
	var resolved = resolve(params.handle)
	var extension = params.get("format", "res")
	if not resolved.ok or not resolved.value is Resource or resolved.value is PackedScene or not extension in ["res", "tres"]:
		return values.fail("Expected a resource handle and res/tres format; use export_scene for scenes")
	return _export(resolved.value, extension)


func _export_scene(params):
	var checked = _arguments(params, [])
	if not checked.ok:
		return checked
	var collected = collect_nodes(512)
	if not collected.ok:
		return collected
	var owners = []
	for node in collected.value:
		owners.append(node.owner)
		if node != world:
			node.owner = world
	var packed = PackedScene.new()
	var result = packed.pack(world)
	for index in collected.value.size():
		collected.value[index].owner = owners[index]
	return _export(packed, "tscn") if result == OK else values.fail("Scene could not be packed")


func _capture(params):
	return Observation.capture(self, params)
