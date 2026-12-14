extends RefCounted


static func _copy(value):
	if value is Array or value is Dictionary:
		return value.duplicate(true)
	if typeof(value) in [TYPE_PACKED_BYTE_ARRAY, TYPE_PACKED_INT32_ARRAY, TYPE_PACKED_INT64_ARRAY,
		TYPE_PACKED_FLOAT32_ARRAY, TYPE_PACKED_FLOAT64_ARRAY, TYPE_PACKED_STRING_ARRAY,
		TYPE_PACKED_VECTOR2_ARRAY, TYPE_PACKED_VECTOR3_ARRAY, TYPE_PACKED_COLOR_ARRAY, TYPE_PACKED_VECTOR4_ARRAY]:
		return value.duplicate()
	return value


static func apply(context, changes):
	var saved = []
	var seen = {}
	for change in changes:
		var resolved = context.resolve(change.handle)
		if not resolved.ok:
			return resolved
		var object = resolved.value
		var key = str(object.get_instance_id()) + ":" + change.property
		if seen.has(key):
			return context.values.fail("Property-scoped edits require distinct object/property pairs")
		seen[key] = true
		var desired = context.values.prepare_set(object, change.property, change.value)
		if not desired.ok:
			return desired
		var previous = object.get(change.property)
		var encoded = context.values.encode(previous)
		if not encoded.ok:
			return context.values.fail("Previous property value cannot be observed: " + encoded.error)
		saved.append({"object": object, "property": change.property, "value": _copy(previous), "desired": _copy(desired.value)})
	var error = ""
	for change in changes:
		var applied = context.set_properties(change)
		if not applied.ok:
			error = applied.error
			break
	if error.is_empty():
		for row in saved:
			if not is_instance_valid(row.object) or not context.values.equal(row.object.get(row.property), row.desired):
				error = "A later setter changed or freed an edited target"
				break
	if not error.is_empty():
		return _restore(context, saved, error)
	return context.values.ok({"applied": true, "rolled_back": false, "rollback_scope": "properties", "state": context._status()})


static func _restore(context, saved, error):
	var failures = []
	# A setter can change another selected property, so restore and then verify the whole declared set.
	for index in range(saved.size() - 1, -1, -1):
		var row = saved[index]
		if is_instance_valid(row.object) and not context.values.equal(row.object.get(row.property), row.value):
			row.object.set(row.property, _copy(row.value))
	for row in saved:
		if not is_instance_valid(row.object) or not context.values.equal(row.object.get(row.property), row.value):
			failures.append(row.property)
	context.prune_handles()
	context.revision += 1
	return context.values.ok({"applied": false, "rolled_back": failures.is_empty(),
		"rollback_scope": "properties", "error": error,
		"restore_error": "" if failures.is_empty() else "Selected properties could not be restored: " + str(failures),
		"state": context._status()})
