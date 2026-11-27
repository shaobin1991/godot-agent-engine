extends RefCounted


static func stop_audio(node: Node, references: Array) -> void:
	if node is AudioStreamPlayer or node is AudioStreamPlayer2D or node is AudioStreamPlayer3D:
		if node.has_stream_playback():
			references.append(weakref(node.get_stream_playback()))
		node.stop()
		node.stream = null
	for child in node.get_children():
		stop_audio(child, references)


static func prepare(context) -> Dictionary:
	context.set_controlled_paused(true)
	context.paused = true
	var references = []
	stop_audio(context.root, references)
	context.current_scene = null
	context.world = null
	context.input_events.clear()
	context.owned_resources.clear()
	context.handles.clear()
	for child in context.root.get_children():
		if is_instance_valid(child):
			child.free()
	context.flush_deferred_changes()
	var started = Time.get_ticks_msec()
	var steps = 0
	# Audio-thread retirement needs wall time and main-loop updates, not a fixed frame count.
	while steps < 2 or references.any(func(reference): return reference.get_ref() != null):
		if Time.get_ticks_msec() - started >= 2000:
			return context.values.fail("Timed out waiting for stopped audio playbacks to release")
		var report = context.advance_frames(1, 1.0 / context.get_fixed_rate())
		if report.has("error"):
			return context.values.fail("Shutdown drain failed: " + str(report.error))
		steps += 1
		OS.delay_msec(2)
	return context.values.ok({"audio_playbacks_released": references.size(), "cleanup_frames": steps,
		"elapsed_ms": Time.get_ticks_msec() - started})
