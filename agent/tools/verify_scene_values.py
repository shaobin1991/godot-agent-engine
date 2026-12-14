"""Round-trip runtime values through actual Godot JSON and typed properties."""

import subprocess
import tempfile
from pathlib import Path

from engine_workspace import EngineWorkspace
from owned_process import run
from runtime_projects import ARTIFACTS, ROOT
from scene_sessions import EDITOR

SCRIPT = """extends SceneTree

const Values = preload("{values}")

class Fields:
	extends RefCounted
	var integers: Array[int] = []
	var vectors: Dictionary[StringName, Vector3] = {{}}


func _initialize():
	var codec = Values.new(null)
	var samples = [null, true, 7, 1.25, "text", StringName("name"), NodePath("Child/Leaf"),
		9223372036854775807, -9223372036854775808, Vector2(1, 2), Vector2i(1, 2),
		Vector3(1, 2, 3), Vector3i(1, 2, 3), Vector4(1, 2, 3, 4), Vector4i(1, 2, 3, 4),
		Rect2(1, 2, 3, 4), Rect2i(1, 2, 3, 4), Color(0.25, 0.5, 0.75, 1), Quaternion(0, 0, 0, 1),
		Basis(Vector3(1, 2, 3), Vector3(4, 5, 6), Vector3(7, 8, 9)),
		Transform2D(Vector2(1, 2), Vector2(3, 4), Vector2(5, 6)),
		Transform3D(Basis.IDENTITY, Vector3(1, 2, 3)), [1, "two", Vector3.ONE],
		{{StringName("key"): Vector3.ONE, Vector2i(1, 2): null, 42: "integer key"}},
		PackedByteArray([0, 255]), PackedInt32Array([-2147483648, 2147483647]),
		PackedInt64Array([-9223372036854775808, 9223372036854775807]),
		PackedFloat32Array([0.25, 1.5]), PackedFloat64Array([0.25, 1.5]),
		PackedStringArray(["a", "b"]), PackedVector2Array([Vector2(1, 2)]),
		PackedVector3Array([Vector3(1, 2, 3)]), PackedVector4Array([Vector4(1, 2, 3, 4)]),
		PackedColorArray([Color(0, 1, 0, 1)])]
	for value in samples:
		var encoded = codec.encode(value)
		if not encoded.ok:
			push_error(str(encoded)); quit(1); return
		var decoded = codec.decode(JSON.parse_string(JSON.stringify(encoded.value)))
		if not decoded.ok or decoded.value != value:
			push_error("JSON round-trip failed: " + str(value) + " => " + str(decoded)); quit(1); return
	var fields = Fields.new()
	var integers = codec.prepare_set(fields, "integers", [1.0, 2.0])
	var vectors = codec.prepare_set(fields, "vectors", {{"first": {{"$type": "Vector3", "values": [1, 2, 3]}}}})
	if not integers.ok or not vectors.ok:
		push_error("Typed container conversion failed"); quit(1); return
	fields.integers = integers.value
	fields.vectors = vectors.value
	if fields.integers != [1, 2] or fields.vectors[StringName("first")] != Vector3(1, 2, 3):
		push_error("Typed property values differ"); quit(1); return
	if codec.prepare_set(fields, "integers", [true]).ok:
		push_error("Invalid typed array accepted"); quit(1); return
	var invalid = [{{"$type": "Vector3", "values": [0, 0, 1000001]}},
		{{"$type": "Vector2i", "values": [0.5, 0]}}, {{"$type": "Int64", "value": "9223372036854775808"}},
		{{"$type": "Int64", "value": "01"}}, {{"$type": "PackedByteArray", "items": [256]}},
		{{"$type": "PackedInt32Array", "items": [1.5]}},
		{{"$type": "PackedFloat32Array", "items": [1e39]}}, "x".repeat(8193)]
	var nested = []
	for index in 10:
		nested = [nested]
	invalid.append(nested)
	for value in invalid:
		if codec.decode(value).ok:
			push_error("Invalid value accepted: " + str(value)); quit(1); return
	var shared = [1]
	for depth in 5:
		var branch = []
		for index in 64:
			branch.append(shared)
		shared = branch
	var bounded = codec.encode(shared)
	if bounded.ok or not "budget" in bounded.error:
		push_error("Shared container graph escaped the encoding budget"); quit(1); return
	print("AGENT_SCENE_VALUES_OK:" + str(samples.size()))
	quit(0)
"""


def verify():
    with (
        EngineWorkspace(EDITOR) as worker,
        tempfile.TemporaryDirectory(prefix="values-", dir=ARTIFACTS) as folder,
    ):
        project = Path(folder)
        (project / "project.godot").write_text("config_version=5\n", encoding="utf-8")
        script = project / "check.gd"
        script.write_text(SCRIPT.format(values=(ROOT / "workers/scene_values.gd").as_posix()), encoding="utf-8")
        try:
            result = run(
                [str(worker.binary), "--headless", "--path", str(project), "--script", str(script)],
                timeout=30,
                env=worker.env,
            )
        except subprocess.TimeoutExpired as error:
            raise AssertionError((error.output or b"").decode("utf-8", errors="replace")) from error
        output = result.stdout.decode("utf-8", errors="replace")
        assert result.returncode == 0 and "ERROR:" not in output and "AGENT_SCENE_VALUES_OK:" in output, output
        print(output)


if __name__ == "__main__":
    verify()
