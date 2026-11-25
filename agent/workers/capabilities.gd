extends SceneTree

func _initialize() -> void:
	var classes: Dictionary = {}
	var missing: Array[String] = []
	for name in OS.get_cmdline_user_args():
		if name == "NavigationServer2D.map_create":
			var map := NavigationServer2D.map_create()
			classes[name] = map.is_valid()
			if map.is_valid(): NavigationServer2D.free_rid(map)
		else:
			classes[name] = ClassDB.class_exists(name)
		if not classes[name]:
			missing.append(name)
	print("AGENT_CAPABILITIES:" + JSON.stringify({"classes": classes, "missing": missing,
		"engine": Engine.get_version_info(), "offscreen_windows": OS.has_feature("agent_offscreen")}))
	quit(0 if missing.is_empty() else 2)
