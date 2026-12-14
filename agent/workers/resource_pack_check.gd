extends SceneTree


func _initialize():
	call_deferred("check")


func check():
	var request = JSON.parse_string(OS.read_string_from_stdin(1048576).strip_edges())
	if not request is Dictionary or not request.get("files") is Dictionary or not request.get("resources") is Array:
		quit(1)
		return
	if not ProjectSettings.load_resource_pack(request.package, true):
		quit(1)
		return
	for path in request.files:
		if not FileAccess.file_exists(path) or FileAccess.get_sha256(path) != request.files[path]:
			quit(1)
			return
	for row in request.resources:
		var resource = ResourceLoader.load(row.resource, "", ResourceLoader.CACHE_MODE_IGNORE_DEEP)
		if resource == null or resource.get_class() != row["class"]:
			quit(1)
			return
	print("AGENT_RESOURCE_SET:" + JSON.stringify({"status": "passed"}))
	quit()
