"""Shared edit, simulate and capture example data."""

PROJECT = '''config_version=5
[application]
config/name="Agent Release Example"
run/main_scene="res://example.tscn"
[rendering]
renderer/rendering_method="gl_compatibility"
[input]
move_right={"deadzone":0.5,"events":[]}
'''
SCENE = '''[gd_scene load_steps=2 format=3]
[ext_resource type="Script" path="res://example.gd" id="1"]
[node name="Example" type="Node2D"]
script = ExtResource("1")
[node name="Color" type="ColorRect" parent="."]
offset_left = 20.0
offset_top = 20.0
offset_right = 140.0
offset_bottom = 100.0
color = Color(0.2,0.8,0.4,1)
'''
SCRIPT = '''extends Node2D
@export var counter := 0
@export var rejected_value: int = 0:
    set(_value): rejected_value = 0
func _physics_process(_delta: float) -> void:
    counter += 1
    if Input.is_action_pressed("move_right"): $Color.position.x += 4
'''
