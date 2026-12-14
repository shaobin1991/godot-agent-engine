extends MainLoop

const Values = preload("scene_values.gd")
var values = Values.new(self)
var nodes = {}
var references = {}
var scanned = 0
var fields_scanned = 0


func _initialize():
	var request = JSON.parse_string(OS.read_string_from_stdin())
	if not ClassDB.class_has_method("AgentResourceInfo", "prepare_autoload_metadata"):
		print("AGENT_RESOURCE_SET:" + JSON.stringify(values.fail("Rebuild the Agent editor with saved-source metadata support")))
		return
	if not ClassDB.class_call_static("AgentResourceInfo", "prepare_autoload_metadata"):
		print("AGENT_RESOURCE_SET:" + JSON.stringify(values.fail("Autoload metadata preparation failed")))
		return
	var result = inspect_scenes(request)
	print("AGENT_RESOURCE_SET:" + JSON.stringify(result))


func _process(_delta):
	return true


func inspect_scenes(request):
	if not request is Dictionary or not request.has("scenes"):
		return inspect(request)
	if request.size() != 1 or not request.scenes is Array or request.scenes.is_empty() or request.scenes.size() > 8:
		return values.fail("Batch context requires 1..8 scene selections")
	var targets = 0
	var seen = {}
	for selection in request.scenes:
		if not selection is Dictionary or not selection.get("scene") is String or not selection.get("targets") is Array:
			return values.fail("Invalid saved scene selection")
		targets += selection.targets.size()
		if seen.has(selection.scene):
			return values.fail("Combine targets for the same saved scene")
		seen[selection.scene] = true
	if targets > 8:
		return values.fail("Batch context accepts at most eight targets in total")
	var result = {"status": "passed", "scope": "saved_source", "scene_instantiated": false,
		"project_code_may_run_during_import_or_load": true, "layout_settlement": "not_materialized", "scenes": []}
	for selection in request.scenes:
		nodes.clear()
		var inspected = inspect(selection)
		if not inspected.get("status") == "passed":
			return inspected
		result.scenes.append(inspected)
	if JSON.stringify(result).to_utf8_buffer().size() > 40000:
		return values.fail("Batch context exceeds 40000 bytes; request fewer fields or relatives")
	return result


func object_handle(object):
	if not object is Resource:
		return values.fail("Saved resource reference budget exceeded")
	var key = str(object.get_instance_id())
	if not references.has(key):
		if references.size() >= 128:
			return values.fail("Saved resource reference budget exceeded")
		var resource: Resource = object
		references[key] = {"$type": "SavedResource", "class": resource.get_class(), "path": resource.resource_path}
	return values.ok(key)


func _references(value):
	if value is Dictionary:
		if value.get("$type") == "Object":
			return references[value.handle]
		var result = {}
		for key in value:
			result[key] = _references(value[key])
		return result
	if value is Array:
		var result = []
		for item in value:
			result.append(_references(item))
		return result
	return value


func _join(prefix, path):
	path = path.trim_prefix("./")
	return path if prefix == "." else prefix if path == "." else prefix + "/" + path


func _flatten(state, prefix, origin, depth = 0):
	if depth > 8:
		return values.fail("Scene inheritance/instance depth exceeds eight")
	var base = state.get_base_scene_state()
	if base != null:
		var checked = _flatten(base, prefix, base.get_path(), depth + 1)
		if not checked.ok:
			return checked
	for index in state.get_node_count():
		scanned += 1
		if scanned > 4096:
			return values.fail("Saved scene scan exceeds 4096 node records")
		var path = _join(prefix, str(state.get_node_path(index)))
		var instance = state.get_node_instance(index)
		if instance != null:
			var checked = _flatten(instance.get_state(), path, instance.resource_path, depth + 1)
			if not checked.ok:
				return checked
		if not nodes.has(path):
			nodes[path] = {"path": path, "class": "", "properties": {}, "origins": {}, "placeholder": ""}
		var row = nodes[path]
		if not str(state.get_node_type(index)).is_empty():
			row["class"] = str(state.get_node_type(index))
		row.placeholder = state.get_node_instance_placeholder(index)
		for field in state.get_node_property_count(index):
			fields_scanned += 1
			if fields_scanned > 65536:
				return values.fail("Saved scene scan exceeds 65536 stored properties")
			var name = str(state.get_node_property_name(index, field))
			row.properties[name] = state.get_node_property_value(index, field)
			row.origins[name] = origin
	return values.ok(true)


func _read(path, requested = null):
	if not nodes.has(path):
		return values.fail("Saved node path is missing: " + path)
	var node = nodes[path]
	var metadata = {}
	if ClassDB.class_exists(node["class"]):
		for info in ClassDB.class_get_property_list(node["class"]):
			metadata[str(info.name)] = info
	var script = node.properties.get("script")
	if script is Script:
		for info in script.get_script_property_list():
			metadata[str(info.name)] = info
	var names = requested
	if names == null:
		names = node.properties.keys()
		names.sort()
		names = names.slice(0, 16)
	if not names is Array or names.size() > 16:
		return values.fail("Saved context accepts at most 16 property names per target")
	var fields = {}
	for name in names:
		if not name is String or name.length() > 256 or fields.has(name):
			return values.fail("Invalid or duplicate saved property name")
		if not metadata.has(name) and not node.properties.has(name):
			return values.fail("Unknown saved property: " + name)
		var info = metadata.get(name, {})
		var stored = node.properties.has(name)
		var field = {"stored": stored, "type": type_string(info.get("type", typeof(node.properties.get(name)))),
			"hint": info.get("hint", 0), "hint_string": str(info.get("hint_string", "")).left(256),
			"editable": not bool(info.get("usage", 0) & PROPERTY_USAGE_READ_ONLY)}
		if stored:
			var encoded = values.encode(node.properties[name])
			if not encoded.ok:
				return encoded
			field.value = _references(encoded.value)
			field.origin_scene = node.origins[name]
		else:
			field.value_state = "default_not_materialized"
		fields[name] = field
	return values.ok({"path": path, "class": node["class"], "properties": fields,
		"properties_truncated": requested == null and node.properties.size() > 16,
		"placeholder_scene": node.placeholder, "layout": "stored_constraints_only"})


func inspect(request):
	if not request is Dictionary or not request.get("targets") is Array or request.targets.is_empty() or request.targets.size() > 8:
		return values.fail("Saved context requires 1..8 explicit targets")
	for key in request:
		if key not in ["scene", "targets", "ancestors", "children"]:
			return values.fail("Unknown saved context argument")
	var ancestors = request.get("ancestors", 1)
	var children = request.get("children", 0)
	if not values.integer(ancestors, 0, 4) or not values.integer(children, 0, 8):
		return values.fail("Saved context ancestors must be 0..4 and children 0..8")
	var packed = ResourceLoader.load(request.scene, "PackedScene", ResourceLoader.CACHE_MODE_IGNORE_DEEP)
	if not packed is PackedScene:
		return values.fail("Saved scene could not be loaded")
	var checked = _flatten(packed.get_state(), ".", request.scene)
	if not checked.ok:
		return checked
	var result = {"status": "passed", "scope": "saved_source", "scene": request.scene,
		"scene_instantiated": false, "project_code_may_run_during_import_or_load": true,
		"layout_settlement": "not_materialized", "targets": []}
	var seen = {}
	for target in request.targets:
		if not target is Dictionary or not target.get("path") is String:
			return values.fail("Saved target requires a scene-relative path")
		for key in target:
			if key not in ["path", "properties"]:
				return values.fail("Unknown saved target argument")
		var path = target.path
		if path.length() > 256 or (path != "." and (path.is_empty() or path.begins_with("/") or ":" in path or "\\" in path or Array(path.split("/")).any(func(part): return part in ["", ".", ".."]))):
			return values.fail("Invalid saved node path")
		if seen.has(path):
			return values.fail("Duplicate saved target")
		seen[path] = true
		var row = _read(path, target.get("properties"))
		if not row.ok:
			return row
		row.value.ancestors = []
		var parent = "" if path == "." else path.get_base_dir()
		if path != "." and parent.is_empty():
			parent = "."
		for index in int(ancestors):
			if parent.is_empty():
				break
			var data = _read(parent)
			if not data.ok:
				return data
			row.value.ancestors.append(data.value)
			parent = "" if parent == "." else parent.get_base_dir()
			if parent.is_empty() and data.value.path != ".":
				parent = "."
		row.value.ancestors_truncated = not parent.is_empty()
		row.value.children = []
		var count = 0
		for child in nodes:
			if child != "." and (child.get_base_dir() if "/" in child else ".") == path:
				count += 1
				if row.value.children.size() < int(children):
					row.value.children.append({"path": child, "class": nodes[child]["class"]})
		row.value.children_truncated = count > int(children)
		result.targets.append(row.value)
	if JSON.stringify(result).to_utf8_buffer().size() > 40000:
		return values.fail("Saved context exceeds 40000 bytes; request fewer fields or relatives")
	return result
