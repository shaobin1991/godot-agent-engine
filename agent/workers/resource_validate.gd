extends SceneTree


func _initialize():
	call_deferred("check")


func check():
	var request = JSON.parse_string(OS.read_string_from_stdin(4096).strip_edges())
	var pending = [request.resource]
	var visited = {}
	while not pending.is_empty():
		var path = pending.pop_back()
		if visited.has(path):
			continue
		if visited.size() >= 256 or not path.begins_with("res://") or path.simplify_path() != path or not FileAccess.file_exists(path):
			printerr("Invalid or missing resource dependency: ", path)
			quit(1)
			return
		visited[path] = true
		for dependency in ResourceLoader.get_dependencies(path):
			pending.append(dependency.split("::")[-1])
	var resource = ResourceLoader.load(request.resource, "", ResourceLoader.CACHE_MODE_IGNORE_DEEP)
	if resource == null or ResourceSaver.save(resource, request.saved) != OK:
		quit(1)
		return
	# Runtime UID lookup depends on the editor cache; preserve the text header directly.
	var uid_pattern = RegEx.new()
	uid_pattern.compile('\\buid\\s*=\\s*"(uid://[a-z0-9]+)"')
	var uid_match = uid_pattern.search(FileAccess.get_file_as_string(request.original).get_slice("]", 0)) if not request.original.is_empty() else null
	var uid = ResourceUID.text_to_id(uid_match.get_string(1)) if uid_match else ResourceUID.INVALID_ID
	if uid == ResourceUID.INVALID_ID:
		uid = ResourceUID.create_id()
	if ResourceSaver.set_uid(request.saved, uid) != OK:
		quit(1)
		return
	var reloaded = ResourceLoader.load(request.saved, "", ResourceLoader.CACHE_MODE_IGNORE_DEEP)
	if reloaded == null or reloaded.get_class() != resource.get_class():
		quit(1)
		return
	print("AGENT_RESOURCE:" + JSON.stringify({"status": "passed", "class": reloaded.get_class(), "uid": ResourceUID.id_to_text(uid), "dependencies": visited.keys(), "user_data_dir": OS.get_user_data_dir()}))
	quit(0)
