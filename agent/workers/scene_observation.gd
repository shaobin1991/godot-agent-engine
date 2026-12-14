extends RefCounted

const Layout = preload("scene_layout.gd")


static func _queries(context, queries):
	if not queries is Array or queries.size() > 8:
		return context.values.fail("Observation accepts at most eight property queries")
	for query in queries:
		if not query is Dictionary:
			return context.values.fail("Invalid observation property query")
		var checked = context._arguments(query, ["handle", "properties"], ["handle", "properties"])
		if not checked.ok:
			return checked
		var object = context.resolve(query.handle)
		if not object.ok:
			return object
		if not query.properties is Array or query.properties.size() > 16:
			return context.values.fail("Observation query requires at most 16 properties")
		var seen = {}
		for name in query.properties:
			var info = context.values.property_info(object.value, name)
			if not info.ok:
				return info
			if seen.has(name):
				return context.values.fail("Duplicate observation property")
			seen[name] = true
	return context.values.ok(true)


static func _layout(context, handles):
	if not handles is Array:
		return context.values.fail("Expected layout handle array")
	return context.values.ok(null) if handles.is_empty() else Layout.inspect(context, {"handles": handles})


static func _image_arguments(context, params):
	var checked = context._arguments(params, ["inspect", "layout_handles", "region", "target", "padding", "if_sha256"])
	if not checked.ok:
		return checked
	if not context.rendering or not context.is_controlled_paused():
		return context.values.fail("Capture requires a rendering-enabled paused session")
	if params.has("if_sha256"):
		var digest = params.if_sha256
		if not digest is String or digest.length() != 64 or not digest.is_valid_hex_number(false) or digest.begins_with("+") or digest.begins_with("-"):
			return context.values.fail("Expected a 64-character hexadecimal PNG SHA-256")
	if params.has("region") and params.has("target"):
		return context.values.fail("Choose an image pixel region or a Control target, not both")
	if params.has("padding") and not params.has("target"):
		return context.values.fail("Image padding requires a Control target")
	if params.has("region"):
		var region = params.region
		if not region is Array or region.size() != 4:
			return context.values.fail("Image region requires [x, y, width, height] in rendered pixels")
		for index in 4:
			if not context.values.integer(region[index], 1 if index >= 2 else -100000, 8192 if index >= 2 else 100000):
				return context.values.fail("Invalid image pixel region")
	if params.has("target"):
		var target = context.resolve(params.target)
		if not target.ok:
			return target
		var control: Control = target.value as Control
		if control == null or control.get_viewport() != context.root:
			return context.values.fail("Target capture requires a Control in the root viewport")
		if not context.values.integer(params.get("padding", 0), 0, 256):
			return context.values.fail("Target image padding must be 0..256 pixels")
		checked = Layout.inspect(context, {"handles": [params.target]})
		if not checked.ok:
			return checked
	checked = _queries(context, params.get("inspect", []))
	if not checked.ok:
		return checked
	return _layout(context, params.get("layout_handles", []))


static func _sample(context, queries):
	var result = []
	for query in queries:
		var value = context.get_properties(query)
		if not value.ok:
			return value
		result.append(value.value)
	return context.values.ok(result)


static func _sha256(data):
	var hash = HashingContext.new()
	if hash.start(HashingContext.HASH_SHA256) != OK or hash.update(data) != OK:
		return PackedByteArray()
	return hash.finish()


static func capture(context, params):
	var checked = _image_arguments(context, params)
	if not checked.ok:
		return checked
	context.flush_deferred_changes()
	checked = context.ensure_world()
	if not checked.ok:
		return checked
	var queries = params.get("inspect", [])
	var state = _sample(context, queries)
	if not state.ok:
		return state
	var layout = _layout(context, params.get("layout_handles", []))
	if not layout.ok:
		return layout
	var target_before = Layout.inspect(context, {"handles": [params.target]}) if params.has("target") else context.values.ok(null)
	if not target_before.ok:
		return target_before
	var generation = context.generation
	var physics_frames = Engine.get_physics_frames()
	var process_frames = Engine.get_process_frames()
	RenderingServer.force_draw(false, 0.0)
	var image = context.root.get_texture().get_image()
	if image == null or image.is_empty():
		return context.values.fail("Root viewport did not produce an image")
	checked = context.ensure_world()
	if not checked.ok or context.generation != generation or Engine.get_physics_frames() != physics_frames or Engine.get_process_frames() != process_frames:
		return context.values.fail("Scene or simulation advanced during drawing")
	var state_after = _sample(context, queries)
	var layout_after = _layout(context, params.get("layout_handles", []))
	var target_after = Layout.inspect(context, {"handles": [params.target]}) if params.has("target") else context.values.ok(null)
	if not state_after.ok or not layout_after.ok or not target_after.ok or state_after.value != state.value or layout_after.value != layout.value or target_before.value != target_after.value:
		return context.values.fail("Inspected state or geometry changed during drawing")
	var full = image.get_size()
	var requested = Rect2i(Vector2i.ZERO, full)
	if params.has("region"):
		requested = Rect2i(params.region[0], params.region[1], params.region[2], params.region[3])
	elif params.has("target"):
		var visible = context.root.get_visible_rect()
		if visible.position != Vector2.ZERO or visible.size != Vector2(full):
			return context.values.fail("Target capture requires an unscaled root viewport; use an explicit image pixel region")
		var bounds = target_before.value.targets[0].bounds
		var padding = int(params.get("padding", 0))
		var start = Vector2i(floori(bounds[0]) - padding, floori(bounds[1]) - padding)
		var end = Vector2i(ceili(bounds[0] + bounds[2]) + padding, ceili(bounds[1] + bounds[3]) + padding)
		requested = Rect2i(start, end - start)
	var region = requested.intersection(Rect2i(Vector2i.ZERO, full))
	if not region.has_area():
		return context.values.fail("Image region does not intersect the root image")
	if region != Rect2i(Vector2i.ZERO, full):
		image = image.get_region(region)
	# Always draw and inspect first. An unchanged picture does not imply unchanged game state.
	var previous = params.get("if_sha256", "").to_lower()
	# Keep the memory ceiling for wide viewports. Compare the unencoded buffer
	# before PNG compression, but always expose the PNG digest to callers.
	var pixels = image.get_data()
	if pixels.size() > 8388608:
		pixels = _sha256(pixels)
	var same = not previous.is_empty() and previous == context.last_png_hash and not pixels.is_empty() \
		and context.last_size == image.get_size() and context.last_format == image.get_format() and pixels == context.last_pixels
	var info = {"format": "png",
		"width": image.get_width(), "height": image.get_height(), "full_width": full.x, "full_height": full.y,
		"region": [region.position.x, region.position.y, region.size.x, region.size.y],
		"requested_region": [requested.position.x, requested.position.y, requested.size.x, requested.size.y],
		"coordinate_space": "root_image_pixels", "state": state.value, "layout": layout.value,
		"logical_tick": context.logical_tick, "physics_frames": Engine.get_physics_frames(),
		"generation": context.generation, "revision": context.revision}
	if same:
		info.sha256 = previous
		info.unchanged = true
		return context.values.ok(info)
	var encoded = image.save_png_to_buffer()
	if encoded.is_empty() or encoded.size() > 12 * 1024 * 1024:
		return context.values.fail("PNG encoding failed or exceeded 12 MiB")
	info.sha256 = _sha256(encoded).hex_encode()
	if info.sha256.is_empty():
		return context.values.fail("Capture PNG could not be hashed")
	context.last_pixels = pixels
	context.last_size = image.get_size()
	context.last_format = image.get_format()
	context.last_png_hash = info.sha256
	if not previous.is_empty():
		info.unchanged = previous == info.sha256
		if info.unchanged:
			return context.values.ok(info)
	context.export_serial += 1
	DirAccess.make_dir_recursive_absolute("user://agent-exports")
	var path = "user://agent-exports/" + str(context.export_serial) + ".png"
	var file = FileAccess.open(path, FileAccess.WRITE)
	if file == null or not file.store_buffer(encoded):
		return context.values.fail("Capture PNG could not be saved")
	file.close()
	info.file = ProjectSettings.globalize_path(path)
	return context.values.ok(info)


static func observe(context, params):
	var checked = context._arguments(params, ["steps", "inspect", "layout_handles", "image", "counts", "expected_revision", "expected_generation"])
	if not checked.ok:
		return checked
	checked = context.check_observation_version(params)
	if not checked.ok:
		return checked
	if params.has("counts"):
		checked = context.validate_filters(params.counts)
		if not checked.ok:
			return checked
	var steps = params.get("steps", 0)
	if not context.is_controlled_paused() or not context.values.integer(steps, 0, 600):
		return context.values.fail("Observe requires a paused session and explicit steps in 0..600")
	steps = int(steps)
	var queries = params.get("inspect", [])
	var handles = params.get("layout_handles", [])
	checked = _queries(context, queries)
	if not checked.ok:
		return checked
	checked = _layout(context, handles)
	if not checked.ok:
		return checked
	var image_params = null
	if params.has("image"):
		if not params.image is Dictionary:
			return context.values.fail("Observe image must be an explicit capture-options object")
		checked = context._arguments(params.image, ["region", "target", "padding", "if_sha256"])
		if not checked.ok:
			return checked
		image_params = params.image.duplicate()
		image_params.inspect = queries
		image_params.layout_handles = handles
		checked = _image_arguments(context, image_params)
		if not checked.ok:
			return checked
	if steps > 0:
		checked = context._step({"steps": steps})
		if not checked.ok:
			return checked
	var result = {"advanced": steps, "generation": context.generation, "revision": context.revision,
		"logical_tick": context.logical_tick, "physics_frames": Engine.get_physics_frames(),
		"process_frames": Engine.get_process_frames(), "deferred_flushed": image_params != null}
	if image_params != null:
		var captured = capture(context, image_params)
		if not captured.ok:
			return context.values.fail("Observation failed after " + str(steps) + " frames: " + captured.error)
		result.image = captured.value
		for key in ["generation", "revision", "logical_tick", "physics_frames"]:
			result[key] = captured.value[key]
		result.process_frames = Engine.get_process_frames()
		result.state = captured.value.state
		result.layout = captured.value.layout
		result.image.erase("state")
		result.image.erase("layout")
	else:
		var sampled = _sample(context, queries)
		var layout = _layout(context, handles)
		if not sampled.ok or not layout.ok:
			return context.values.fail("Observation failed after " + str(steps) + " frames: " + (sampled.error if not sampled.ok else layout.error))
		result.state = sampled.value
		result.layout = layout.value
	if params.has("counts"):
		var summary = context._query({"counts": params.counts})
		if not summary.ok:
			return context.values.fail("Observation failed after " + str(steps) + " frames: " + summary.error)
		result.counts = summary.value.counts
		result.scanned = summary.value.scanned
	return context.values.ok(result)
