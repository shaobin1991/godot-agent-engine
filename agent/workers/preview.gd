extends SceneTree

var reader := Thread.new()
var mutex := Mutex.new()
var pending: Array = []
var viewport: SubViewport
var title: Label
var counter: Label
var fill: ColorRect
var revision := 0


func _initialize() -> void:
	DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_NO_FOCUS, true)
	DisplayServer.window_set_position(Vector2i(-32000, -32000))
	viewport = SubViewport.new()
	viewport.size = Vector2i(480, 270)
	viewport.render_target_update_mode = SubViewport.UPDATE_DISABLED
	root.add_child(viewport)
	var background := ColorRect.new()
	background.color = Color("182232")
	background.size = Vector2(480, 270)
	viewport.add_child(background)
	title = Label.new()
	title.position = Vector2(28, 22)
	title.size = Vector2(424, 55)
	title.clip_text = true
	title.add_theme_font_size_override("font_size", 28)
	viewport.add_child(title)
	counter = Label.new()
	counter.position = Vector2(28, 94)
	counter.add_theme_font_size_override("font_size", 40)
	viewport.add_child(counter)
	var track := ColorRect.new()
	track.position = Vector2(28, 192)
	track.size = Vector2(424, 24)
	track.color = Color("35465c")
	viewport.add_child(track)
	fill = ColorRect.new()
	fill.position = track.position
	fill.color = Color("3dd6a0")
	viewport.add_child(fill)
	reader.start(_read_input)


func _read_input() -> void:
	var line := ""
	while true:
		# Parent sends ASCII-escaped JSON; byte reads avoid assuming pipe message boundaries.
		# This API strips newline; an empty byte read terminates the accumulated line.
		var part := OS.read_string_from_stdin(1)
		if part.is_empty():
			if not line.is_empty():
				var request = JSON.parse_string(line)
				mutex.lock()
				pending.append(request)
				mutex.unlock()
				line = ""
				if request is Dictionary and request.get("shutdown", false):
					return
				continue
			mutex.lock()
			pending.append({"shutdown": true})
			mutex.unlock()
			return
		line += part


func _process(_delta: float) -> bool:
	mutex.lock()
	var request = pending.pop_front() if not pending.is_empty() else null
	mutex.unlock()
	if request == null:
		return false
	if request.get("shutdown", false):
		reader.wait_to_finish()
		quit()
		return false
	title.text = request["title"]
	counter.text = "Progress: %d%%" % request["value"]
	fill.size = Vector2(424.0 * request["value"] / 100.0, 24)
	# Defer until SceneTree has processed layout notifications from this mutation.
	_capture.call_deferred(request)
	return false


func _capture(request: Dictionary) -> void:
	viewport.render_target_update_mode = SubViewport.UPDATE_ONCE
	RenderingServer.force_draw(false)
	var image := viewport.get_texture().get_image()
	if image == null or image.is_empty():
		print(JSON.stringify({"error": "Renderer returned an empty image"}))
		return
	revision += 1
	var png := image.save_png_to_buffer()
	var digest := HashingContext.new()
	digest.start(HashingContext.HASH_SHA256)
	digest.update(png)
	var png_sha256 := digest.finish().hex_encode()
	print(JSON.stringify({"revision": revision, "title": title.text,
		"value": request["value"], "width": image.get_width(), "height": image.get_height(),
		"font_has_ascii": title.get_theme_font("font").has_char(65),
		"png_sha256": png_sha256,
		"rendering_method": RenderingServer.get_current_rendering_method(),
		"png": Marshalls.raw_to_base64(png)}))
