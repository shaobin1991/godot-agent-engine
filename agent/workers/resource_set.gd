extends SceneTree


func _initialize():
	call_deferred("check")


func dependency_closure(roots: Array) -> Dictionary:
	var pending = roots.duplicate()
	var visited = {}
	while not pending.is_empty():
		var path = pending.pop_back()
		if visited.has(path):
			continue
		if visited.size() >= 256 or not path.begins_with("res://") or path.simplify_path() != path or not FileAccess.file_exists(path):
			push_error("Invalid or missing declared dependency: " + str(path))
			return {}
		visited[path] = true
		for dependency in ResourceLoader.get_dependencies(path):
			pending.append(dependency.split("::")[-1])
	return visited


func check():
	var request = JSON.parse_string(OS.read_string_from_stdin(1048576).strip_edges())
	if not request is Dictionary or not request.get("resources") is Array:
		quit(1)
		return
	var roots = []
	var resources = []
	for row in request.resources:
		roots.append(row.resource)
	if dependency_closure(roots).is_empty():
		quit(1)
		return
	for row in request.resources:
		var resource = ResourceLoader.load(row.resource, "", ResourceLoader.CACHE_MODE_IGNORE_DEEP)
		if resource == null:
			quit(1)
			return
		var original_uid = AgentResourceInfo.get_file_uid(row.original) if not row.original.is_empty() else ""
		var uid = ResourceUID.text_to_id(original_uid) if not original_uid.is_empty() else ResourceUID.INVALID_ID
		if uid == ResourceUID.INVALID_ID:
			uid = ResourceUID.create_id()
		if ResourceSaver.save(resource, row.resource) != OK or ResourceSaver.set_uid(row.resource, uid) != OK:
			quit(1)
			return
		resources.append({"resource": row.resource, "class": resource.get_class(), "uid": ResourceUID.id_to_text(uid)})
	for row in resources:
		var reloaded = ResourceLoader.load(row.resource, "", ResourceLoader.CACHE_MODE_IGNORE_DEEP)
		if reloaded == null or reloaded.get_class() != row["class"]:
			quit(1)
			return
	var files = dependency_closure(roots)
	if files.is_empty():
		quit(1)
		return
	# Include the importer remaps and their generated payloads, not unrelated project assets.
	for path in files.keys():
		if FileAccess.file_exists(path + ".import"):
			var config = ConfigFile.new()
			if config.load(path + ".import") != OK:
				quit(1)
				return
			files[path + ".import"] = true
			for destination in config.get_value("deps", "dest_files", []):
				if not destination.begins_with("res://.godot/imported/") or not FileAccess.file_exists(destination):
					quit(1)
					return
				files[destination] = true
	for cache in ["res://.godot/uid_cache.bin", "res://.godot/global_script_class_cache.cfg"]:
		if FileAccess.file_exists(cache):
			files[cache] = true
	if not request.package.is_empty():
		var packer = PCKPacker.new()
		if packer.pck_start(request.package) != OK:
			quit(1)
			return
		for path in files:
			if packer.add_file(path, path) != OK:
				quit(1)
				return
		if packer.flush() != OK:
			quit(1)
			return
	var hashes = {}
	for path in files:
		hashes[path] = FileAccess.get_sha256(path)
	print("AGENT_RESOURCE_SET:" + JSON.stringify({"status": "passed", "resources": resources, "dependencies": dependency_closure(roots).keys(), "package_files": files.keys(), "package_sha256": hashes, "user_data_dir": OS.get_user_data_dir()}))
	quit()
