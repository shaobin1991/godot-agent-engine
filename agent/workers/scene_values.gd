extends RefCounted

var context
var encoded_entries = 0
var encoded_bytes = 0


func _init(owner):
	context = owner


func ok(value):
	return {"ok": true, "value": value}


func fail(message):
	return {"ok": false, "error": message}


func integer(value, minimum, maximum):
	return typeof(value) in [TYPE_INT, TYPE_FLOAT] and is_finite(float(value)) and value == floor(value) and value >= minimum and value <= maximum


func equal(first, second):
	if typeof(first) == TYPE_FLOAT and typeof(second) == TYPE_FLOAT:
		return is_equal_approx(first, second)
	return first == second


func encode(value, depth = 0):
	if depth == 0:
		encoded_entries = 0
		encoded_bytes = 0
	encoded_entries += 1
	encoded_bytes += 32
	if typeof(value) in [TYPE_STRING, TYPE_STRING_NAME, TYPE_NODE_PATH]:
		encoded_bytes += str(value).to_utf8_buffer().size() * 6
	if encoded_entries > 2048 or encoded_bytes > 128 * 1024:
		return fail("Encoded value exceeds its total entry or estimated byte budget")
	if depth > 8:
		return fail("Value exceeds eight nested containers")
	if value == null:
		return ok(null)
	match typeof(value):
		TYPE_NIL, TYPE_BOOL:
			return ok(value)
		TYPE_INT:
			return ok(value if depth == 0 and value >= -9007199254740991 and value <= 9007199254740991 else {"$type": "Int64", "value": str(value)})
		TYPE_FLOAT:
			return ok(value) if is_finite(value) else fail("Non-finite numbers are unsupported")
		TYPE_STRING, TYPE_STRING_NAME, TYPE_NODE_PATH:
			if str(value).to_utf8_buffer().size() > 8192:
				return fail("String exceeds 8192 UTF-8 bytes")
			if typeof(value) == TYPE_STRING:
				return ok(value)
			return ok({"$type": "StringName" if typeof(value) == TYPE_STRING_NAME else "NodePath", "value": str(value)})
		TYPE_OBJECT:
			if not is_instance_valid(value):
				return fail("Object has been freed")
			if not value is Node and not value is Resource:
				return fail("Only scene nodes and resources have runtime handles")
			var handle = context.object_handle(value)
			return ok({"$type": "Object", "handle": handle.value}) if handle.ok else handle
		TYPE_VECTOR2:
			return _numbers("Vector2", [value.x, value.y])
		TYPE_VECTOR2I:
			return _numbers("Vector2i", [value.x, value.y])
		TYPE_VECTOR3:
			return _numbers("Vector3", [value.x, value.y, value.z])
		TYPE_VECTOR3I:
			return _numbers("Vector3i", [value.x, value.y, value.z])
		TYPE_VECTOR4:
			return _numbers("Vector4", [value.x, value.y, value.z, value.w])
		TYPE_VECTOR4I:
			return _numbers("Vector4i", [value.x, value.y, value.z, value.w])
		TYPE_COLOR:
			return _numbers("Color", [value.r, value.g, value.b, value.a])
		TYPE_QUATERNION:
			return _numbers("Quaternion", [value.x, value.y, value.z, value.w])
		TYPE_RECT2, TYPE_RECT2I:
			return _numbers("Rect2" if typeof(value) == TYPE_RECT2 else "Rect2i", [value.position.x, value.position.y, value.size.x, value.size.y])
		TYPE_TRANSFORM2D:
			return _numbers("Transform2D", [value.x.x, value.x.y, value.y.x, value.y.y, value.origin.x, value.origin.y])
		TYPE_BASIS:
			return _numbers("Basis", _basis_values(value))
		TYPE_TRANSFORM3D:
			return _numbers("Transform3D", _basis_values(value.basis) + [value.origin.x, value.origin.y, value.origin.z])
		TYPE_ARRAY:
			if value.size() > 64:
				return fail("Array exceeds 64 entries")
			var items = []
			for item in value:
				var encoded = encode(item, depth + 1)
				if not encoded.ok:
					return encoded
				items.append(encoded.value)
			return ok(items)
		TYPE_DICTIONARY:
			if value.size() > 64:
				return fail("Dictionary exceeds 64 entries")
			var entries = []
			for key in value:
				var encoded_key = encode(key, depth + 1)
				var encoded_value = encode(value[key], depth + 1)
				if not encoded_key.ok or not encoded_value.ok:
					return encoded_key if not encoded_key.ok else encoded_value
				entries.append([encoded_key.value, encoded_value.value])
			return ok({"$type": "Dictionary", "items": entries})
	if typeof(value) in [TYPE_PACKED_BYTE_ARRAY, TYPE_PACKED_INT32_ARRAY, TYPE_PACKED_INT64_ARRAY, TYPE_PACKED_FLOAT32_ARRAY,
		TYPE_PACKED_FLOAT64_ARRAY, TYPE_PACKED_STRING_ARRAY, TYPE_PACKED_VECTOR2_ARRAY, TYPE_PACKED_VECTOR3_ARRAY, TYPE_PACKED_COLOR_ARRAY, TYPE_PACKED_VECTOR4_ARRAY]:
		var items = encode(Array(value), depth + 1)
		return ok({"$type": type_string(typeof(value)), "items": items.value}) if items.ok else items
	return fail("Unsupported property value type: " + type_string(typeof(value)))


func _basis_values(value):
	return [value.x.x, value.x.y, value.x.z, value.y.x, value.y.y, value.y.z, value.z.x, value.z.y, value.z.z]


func _numbers(kind, numbers):
	for number in numbers:
		if not is_finite(float(number)) or abs(number) > 1000000:
			return fail("Vector, color and transform components must be finite within +/-1000000")
	return ok({"$type": kind, "values": numbers})


func decode(value, depth = 0):
	if depth > 8:
		return fail("Value exceeds eight nested containers")
	if value is Array:
		if value.size() > 64:
			return fail("Array exceeds 64 entries")
		var result = []
		for item in value:
			var decoded = decode(item, depth + 1)
			if not decoded.ok:
				return decoded
			result.append(decoded.value)
		return ok(result)
	if value is Dictionary:
		if not value.has("$type"):
			if value.size() > 64:
				return fail("Dictionary exceeds 64 entries")
			var plain = {}
			for key in value:
				var decoded = decode(value[key], depth + 1)
				if not decoded.ok:
					return decoded
				plain[key] = decoded.value
			return ok(plain)
		var kind = value["$type"]
		if kind == "Object" and value.keys().size() == 2 and value.has("handle"):
			return context.resolve(value.handle)
		if kind in ["Int64", "StringName", "NodePath"] and value.size() == 2 and value.get("value") is String:
			if value.value.to_utf8_buffer().size() > 8192:
				return fail("String exceeds 8192 UTF-8 bytes")
			if kind == "Int64":
				var digits = value.value.trim_prefix("-")
				var maximum = "9223372036854775808" if value.value.begins_with("-") else "9223372036854775807"
				if not digits.is_valid_int() or digits.length() > 19 or (digits.length() == 19 and digits > maximum) or str(value.value.to_int()) != value.value:
					return fail("Int64 requires a canonical signed decimal string")
				return ok(value.value.to_int())
			return ok(StringName(value.value) if kind == "StringName" else NodePath(value.value))
		if kind == "Dictionary" and value.size() == 2 and value.get("items") is Array:
			if value.items.size() > 64:
				return fail("Dictionary exceeds 64 entries")
			var result = {}
			for entry in value.items:
				if not entry is Array or entry.size() != 2:
					return fail("Dictionary entries must be key/value pairs")
				var key = decode(entry[0], depth + 1)
				var item = decode(entry[1], depth + 1)
				if not key.ok or not item.ok:
					return key if not key.ok else item
				if result.has(key.value):
					return fail("Duplicate dictionary key")
				result[key.value] = item.value
			return ok(result)
		if kind in ["PackedByteArray", "PackedInt32Array", "PackedInt64Array", "PackedFloat32Array", "PackedFloat64Array",
			"PackedStringArray", "PackedVector2Array", "PackedVector3Array", "PackedColorArray", "PackedVector4Array"]:
			if value.size() != 2 or not value.get("items") is Array:
				return fail("Invalid packed array")
			var items = decode(value.items, depth + 1)
			if not items.ok:
				return items
			return _packed(kind, items.value)
		var dimensions = {"Vector2": 2, "Vector2i": 2, "Vector3": 3, "Vector3i": 3, "Vector4": 4, "Vector4i": 4,
			"Color": 4, "Quaternion": 4, "Rect2": 4, "Rect2i": 4, "Transform2D": 6, "Basis": 9, "Transform3D": 12}
		if value.size() != 2 or not dimensions.has(kind) or not value.get("values") is Array or value["values"].size() != dimensions[kind]:
			return fail("Invalid tagged runtime value")
		var numbers = value["values"]
		for number in numbers:
			if typeof(number) not in [TYPE_INT, TYPE_FLOAT] or not is_finite(float(number)) or abs(number) > 1000000:
				return fail("Invalid vector, color or transform component")
			if kind in ["Vector2i", "Vector3i", "Vector4i", "Rect2i"] and number != floor(number):
				return fail("Integer vector components must be integral")
		match kind:
			"Vector2": return ok(Vector2(numbers[0], numbers[1]))
			"Vector2i": return ok(Vector2i(numbers[0], numbers[1]))
			"Vector3": return ok(Vector3(numbers[0], numbers[1], numbers[2]))
			"Vector3i": return ok(Vector3i(numbers[0], numbers[1], numbers[2]))
			"Vector4": return ok(Vector4(numbers[0], numbers[1], numbers[2], numbers[3]))
			"Vector4i": return ok(Vector4i(numbers[0], numbers[1], numbers[2], numbers[3]))
			"Color": return ok(Color(numbers[0], numbers[1], numbers[2], numbers[3]))
			"Quaternion": return ok(Quaternion(numbers[0], numbers[1], numbers[2], numbers[3]))
			"Rect2": return ok(Rect2(numbers[0], numbers[1], numbers[2], numbers[3]))
			"Rect2i": return ok(Rect2i(numbers[0], numbers[1], numbers[2], numbers[3]))
			"Transform2D": return ok(Transform2D(Vector2(numbers[0], numbers[1]), Vector2(numbers[2], numbers[3]), Vector2(numbers[4], numbers[5])))
			"Basis": return ok(_basis(numbers))
			"Transform3D": return ok(Transform3D(_basis(numbers), Vector3(numbers[9], numbers[10], numbers[11])))
	if typeof(value) in [TYPE_NIL, TYPE_BOOL, TYPE_INT, TYPE_FLOAT, TYPE_STRING]:
		return encode(value)
	return fail("Unsupported incoming value")


func _packed(kind, items):
	var types = {"PackedStringArray": TYPE_STRING, "PackedVector2Array": TYPE_VECTOR2, "PackedVector3Array": TYPE_VECTOR3,
		"PackedColorArray": TYPE_COLOR, "PackedVector4Array": TYPE_VECTOR4}
	for index in items.size():
		var item = items[index]
		if types.has(kind) and typeof(item) != types[kind]:
			return fail("Packed array entry type mismatch")
		if kind in ["PackedByteArray", "PackedInt32Array"] and not integer(item, 0 if kind == "PackedByteArray" else -2147483648, 255 if kind == "PackedByteArray" else 2147483647):
			return fail("Packed integer entry is out of range")
		if kind == "PackedInt64Array" and typeof(item) != TYPE_INT:
			if integer(item, -9007199254740991, 9007199254740991):
				items[index] = int(item)
			else:
				return fail("PackedInt64Array requires integers or tagged Int64 values")
		if kind in ["PackedFloat32Array", "PackedFloat64Array"] and (typeof(item) not in [TYPE_INT, TYPE_FLOAT] or not is_finite(float(item)) or (kind == "PackedFloat32Array" and abs(item) > 3.402823466e38)):
			return fail("Invalid packed floating-point entry")
	match kind:
		"PackedByteArray": return ok(PackedByteArray(items))
		"PackedInt32Array": return ok(PackedInt32Array(items))
		"PackedInt64Array": return ok(PackedInt64Array(items))
		"PackedFloat32Array": return ok(PackedFloat32Array(items))
		"PackedFloat64Array": return ok(PackedFloat64Array(items))
		"PackedStringArray": return ok(PackedStringArray(items))
		"PackedVector2Array": return ok(PackedVector2Array(items))
		"PackedVector3Array": return ok(PackedVector3Array(items))
		"PackedColorArray": return ok(PackedColorArray(items))
		"PackedVector4Array": return ok(PackedVector4Array(items))
	return fail("Unknown packed array")


func _basis(numbers):
	return Basis(Vector3(numbers[0], numbers[1], numbers[2]), Vector3(numbers[3], numbers[4], numbers[5]), Vector3(numbers[6], numbers[7], numbers[8]))


func property_info(object, name):
	if not name is String or name.length() > 256 or name in ["script", "owner", "scene_file_path", "resource_path"]:
		return fail("Property is outside the runtime editing policy")
	for info in object.get_property_list():
		if info.name == name:
			return ok(info)
	return fail("Unknown property: " + name)


func prepare_set(object, name, value):
	var property = property_info(object, name)
	if not property.ok:
		return property
	if property.value.usage & PROPERTY_USAGE_READ_ONLY:
		return fail("Property is read-only")
	var decoded = decode(value)
	if not decoded.ok:
		return decoded
	var expected = property.value.type
	var actual = typeof(decoded.value)
	if expected == TYPE_INT and actual == TYPE_FLOAT and integer(decoded.value, -9007199254740991, 9007199254740991):
		decoded.value = int(decoded.value)
	elif expected == TYPE_FLOAT and actual == TYPE_INT:
		decoded.value = float(decoded.value)
	elif expected in [TYPE_STRING_NAME, TYPE_NODE_PATH] and actual == TYPE_STRING:
		decoded.value = StringName(decoded.value) if expected == TYPE_STRING_NAME else NodePath(decoded.value)
	elif expected == TYPE_OBJECT and actual == TYPE_NIL:
		pass
	elif expected != TYPE_NIL and actual != expected:
		return fail("Value does not match property type " + type_string(expected))
	if decoded.value is Object and not property.value.class_name.is_empty() and not decoded.value.is_class(property.value.class_name):
		return fail("Object does not match property class")
	var previous = object.get(name)
	if decoded.value is Array and previous is Array and previous.is_typed():
		for index in decoded.value.size():
			var converted = _coerce(decoded.value[index], previous.get_typed_builtin(), previous.get_typed_class_name(), previous.get_typed_script())
			if not converted.ok:
				return converted
			decoded.value[index] = converted.value
		decoded.value = Array(decoded.value, previous.get_typed_builtin(), previous.get_typed_class_name(), previous.get_typed_script())
	if decoded.value is Dictionary and previous is Dictionary and previous.is_typed():
		var entries = {}
		for key in decoded.value:
			var converted_key = _coerce(key, previous.get_typed_key_builtin(), previous.get_typed_key_class_name(), previous.get_typed_key_script())
			var converted_value = _coerce(decoded.value[key], previous.get_typed_value_builtin(), previous.get_typed_value_class_name(), previous.get_typed_value_script())
			if not converted_key.ok or not converted_value.ok:
				return converted_key if not converted_key.ok else converted_value
			if entries.has(converted_key.value):
				return fail("Duplicate key after typed dictionary conversion")
			entries[converted_key.value] = converted_value.value
		decoded.value = Dictionary(entries, previous.get_typed_key_builtin(), previous.get_typed_key_class_name(), previous.get_typed_key_script(), previous.get_typed_value_builtin(), previous.get_typed_value_class_name(), previous.get_typed_value_script())
	return decoded


func _coerce(value, kind, class_name_value, script):
	if kind == TYPE_NIL:
		return ok(value)
	if kind == TYPE_OBJECT and value == null:
		return ok(value)
	if kind == TYPE_INT and typeof(value) == TYPE_FLOAT and integer(value, -9007199254740991, 9007199254740991):
		return ok(int(value))
	if kind == TYPE_FLOAT and typeof(value) == TYPE_INT:
		return ok(float(value))
	if kind in [TYPE_STRING_NAME, TYPE_NODE_PATH] and value is String:
		return ok(StringName(value) if kind == TYPE_STRING_NAME else NodePath(value))
	if typeof(value) != kind:
		return fail("Container entry type mismatch")
	if kind == TYPE_OBJECT:
		if not class_name_value.is_empty() and not value.is_class(class_name_value):
			return fail("Container object class mismatch")
		if script != null and not script.instance_has(value):
			return fail("Container object script mismatch")
	return ok(value)
