"""Generate a disposable scene with real 2D/3D physics, input and shared resources."""

from pathlib import Path

from runtime_projects import ROOT

PROJECT = """config_version=5
[application]
config/name="Agent Scene Verification"
run/main_scene="res://world.tscn"
[display]
window/size/viewport_width=320
window/size/viewport_height=180
[input]
move_right={"deadzone":0.5,"events":[]}
[physics]
common/physics_ticks_per_second={rate}
[rendering]
renderer/rendering_method="gl_compatibility"
"""

SCRIPT = """class_name AgentSceneVerificationState
extends Node

@export var counter: int = 0
@export var last_delta: float = 0.0
@export var shared: Gradient
@export var point: Vector3 = Vector3(1, 2, 3)
static var spawn_on_construct = false
@export var constructor_spawn: bool = false:
	set(value):
		constructor_spawn = value
		spawn_on_construct = value
var runtime_counter: int = 0
var runtime_owner_null: bool:
	get:
		return $RuntimeChild.owner == null
var presses: int = 0
var releases: int = 0
var ui_releases: int = 0
var ui_held: bool:
	get:
		return Input.is_action_pressed("ui_accept")
var contacts: int = 0
var links: Array[Node] = []
var guarded_value: int = 0:
	set(value):
		if value >= 0:
			guarded_value = value
var blocking_value: int = 0:
	set(value):
		if value == 1:
			OS.delay_msec(5000)
		blocking_value = value


func _init():
	if spawn_on_construct:
		Input.action_press("ui_accept")
		var extra = Node.new()
		extra.name = "ConstructorExtra"
		add_child(extra)


func _ready():
	var transient = Node.new()
	transient.name = "RuntimeChild"
	add_child(transient)
	links.assign([$World2D/Ball2D, $World3D/Ball3D])
	printerr("AGENT_FIXTURE_READY")


func _physics_process(delta):
	counter += 1
	runtime_counter += 1
	last_delta = delta
	if Input.is_action_pressed("move_right"):
		$Overlay/Marker.position.x += 40.0 * delta
	if Input.is_action_just_pressed("move_right"):
		presses += 1
	if Input.is_action_just_released("move_right"):
		releases += 1
	if Input.is_action_just_released("ui_accept"):
		ui_releases += 1


func _on_body_entered(_body):
	contacts += 1
"""

SCENE = """[gd_scene load_steps=12 format=3]

[ext_resource type="Script" path="res://state.gd" id="1"]

[sub_resource type="Gradient" id="Gradient_shared"]
interpolation_mode = 1

[sub_resource type="RectangleShape2D" id="Floor2D"]
size = Vector2(1000, 20)

[sub_resource type="CircleShape2D" id="Circle2D"]
radius = 5.0

[sub_resource type="BoxShape3D" id="Floor3D"]
size = Vector3(20, 1, 20)

[sub_resource type="SphereShape3D" id="Sphere3D"]
radius = 0.5

[sub_resource type="BoxMesh" id="FloorMesh"]
size = Vector3(20, 1, 20)

[sub_resource type="SphereMesh" id="SphereMesh"]
radius = 0.5
height = 1.0

[sub_resource type="StandardMaterial3D" id="BallMaterial"]
shading_mode = 0
albedo_color = Color(1, 0, 0, 1)

[sub_resource type="StandardMaterial3D" id="FloorMaterial"]
shading_mode = 0
albedo_color = Color(0.2, 0.2, 0.2, 1)

[sub_resource type="Environment" id="Environment"]
background_mode = 1
background_color = Color(0.05, 0.1, 0.2, 1)

[node name="World" type="Node"]
script = ExtResource("1")
shared = SubResource("Gradient_shared")

[node name="World2D" type="Node2D" parent="."]

[node name="Floor2D" type="StaticBody2D" parent="World2D"]
position = Vector2(0, 10)

[node name="Shape" type="CollisionShape2D" parent="World2D/Floor2D"]
shape = SubResource("Floor2D")

[node name="Ball2D" type="RigidBody2D" parent="World2D"]
position = Vector2(0, -100)
max_contacts_reported = 4
contact_monitor = true

[node name="Shape" type="CollisionShape2D" parent="World2D/Ball2D"]
shape = SubResource("Circle2D")

[node name="World3D" type="Node3D" parent="."]

[node name="Floor3D" type="StaticBody3D" parent="World3D"]
position = Vector3(0, -0.5, 0)

[node name="Shape" type="CollisionShape3D" parent="World3D/Floor3D"]
shape = SubResource("Floor3D")

[node name="Mesh" type="MeshInstance3D" parent="World3D/Floor3D"]
mesh = SubResource("FloorMesh")
material_override = SubResource("FloorMaterial")

[node name="Ball3D" type="RigidBody3D" parent="World3D"]
position = Vector3(0, 3, 0)

[node name="Shape" type="CollisionShape3D" parent="World3D/Ball3D"]
shape = SubResource("Sphere3D")

[node name="Mesh" type="MeshInstance3D" parent="World3D/Ball3D"]
mesh = SubResource("SphereMesh")
material_override = SubResource("BallMaterial")

[node name="Camera" type="Camera3D" parent="World3D"]
position = Vector3(0, 0.5, 6)
current = true

[node name="Environment" type="WorldEnvironment" parent="World3D"]
environment = SubResource("Environment")

[node name="Overlay" type="Control" parent="."]
layout_mode = 3
anchors_preset = 15
anchor_right = 1.0
anchor_bottom = 1.0

[node name="Background" type="ColorRect" parent="Overlay"]
layout_mode = 1
anchors_preset = 15
anchor_right = 1.0
anchor_bottom = 1.0
color = Color(0.09411765, 0.13333334, 0.19607843, 1)

[node name="Marker" type="ColorRect" parent="Overlay"]
offset_left = 16.0
offset_top = 16.0
offset_right = 96.0
offset_bottom = 80.0
color = Color(0.23921569, 0.8392157, 0.627451, 1)
metadata/shared = SubResource("Gradient_shared")

[connection signal="body_entered" from="World2D/Ball2D" to="." method="_on_body_entered"]
"""


def prepare(directory, rate=60):
    directory = Path(directory).resolve()
    if not directory.is_relative_to((ROOT / "artifacts").resolve()) or (directory / "project.godot").exists():
        raise ValueError("Scene verification requires a new owned artifact project")
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "project.godot").write_text(PROJECT.replace("{rate}", str(rate)), encoding="utf-8")
    (directory / "world.tscn").write_text(SCENE, encoding="utf-8")
    (directory / "state.gd").write_text(SCRIPT, encoding="utf-8")
    cache = directory / ".godot/global_script_class_cache.cfg"
    cache.parent.mkdir(exist_ok=True)
    cache.write_text("list=[]\n", encoding="utf-8")
    return directory
