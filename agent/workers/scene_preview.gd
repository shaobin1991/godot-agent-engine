extends SceneTree

var reader := Thread.new()
var mutex := Mutex.new()
var pending: Array = []
var busy := false
var view: Node
var revision := 0


func _initialize() -> void:
	DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_NO_FOCUS, true)
	reader.start(_read_input)


func _read_input() -> void:
	# Read complete UTF-8 lines. A one-byte string buffer cannot consume data with POSIX fgets.
	var line := PackedByteArray()
	while true:
		var part := OS.read_buffer_from_stdin(1)
		if not part.is_empty() and part[0] != 0 and part[0] != 10:
			line.append(part[0])
			continue
		var request = JSON.parse_string(line.get_string_from_utf8()) if not line.is_empty() else {"shutdown": true}
		mutex.lock()
		pending.append(request if request is Dictionary else {"invalid": true})
		mutex.unlock()
		line.clear()
		if request is Dictionary and request.get("shutdown", false):
			return


func _process(_delta: float) -> bool:
	if busy:
		return false
	mutex.lock()
	var request = pending.pop_front() if not pending.is_empty() else null
	mutex.unlock()
	if request == null:
		return false
	if request.get("shutdown", false):
		reader.wait_to_finish()
		quit()
		return false
	busy = true
	_capture.call_deferred(request)
	return false


func _error(message: String) -> void:
	print("AGENT_PREVIEW:" + JSON.stringify({"error": message}))
	busy = false


func _capture(request: Dictionary) -> void:
	var scene_path = request.get("scene")
	if not scene_path is String or not scene_path.begins_with("res://") or not scene_path.ends_with(".tscn"):
		_error("Expected a project-relative .tscn scene")
		return
	for key in ["width", "height"]:
		var value = request.get(key)
		var upper = 4096
		if not (value is int or value is float) or not is_finite(value) or value != floor(value) or value < 64 or value > upper:
			_error("Invalid capture dimensions")
			return
	if request.width * request.height > 8 * 1024 * 1024:
		_error("Capture exceeds 8388608 pixels")
		return
	if not ResourceLoader.exists(scene_path):
		_error("Scene does not exist: " + scene_path)
		return
	var scene = load(scene_path)
	if not scene is PackedScene:
		_error("Resource is not a PackedScene")
		return
	if is_instance_valid(view):
		root.remove_child(view)
		view.free()
	root.size = Vector2i(request["width"], request["height"])
	view = scene.instantiate()
	view.process_mode = Node.PROCESS_MODE_DISABLED
	root.add_child(view)
	# Allow native layout notifications to settle while scene processing stays disabled.
	await process_frame
	await process_frame
	if request.get("diagnostic_fail_render", false):
		_error("Requested diagnostic render failure")
		return
	RenderingServer.force_draw(false)
	var image := root.get_texture().get_image()
	if image == null or image.is_empty():
		_error("Renderer returned no image")
		return
	var png := image.save_png_to_buffer()
	if png.is_empty():
		_error("PNG encoding failed")
		return
	var digest := HashingContext.new()
	digest.start(HashingContext.HASH_SHA256)
	digest.update(png)
	revision += 1
	print("AGENT_PREVIEW:" + JSON.stringify({"revision": revision,
		"scene": scene_path, "width": image.get_width(), "height": image.get_height(),
		"rendering_method": RenderingServer.get_current_rendering_method(),
		"png_sha256": digest.finish().hex_encode(), "png": Marshalls.raw_to_base64(png)}))
	busy = false
