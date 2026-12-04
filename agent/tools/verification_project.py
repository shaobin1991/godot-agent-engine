"""Generate the independent verification scene inside the ignored artifact directory."""

import json
from pathlib import Path

from runtime_projects import ARTIFACTS

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ARTIFACTS / "verification/preview"


def prepare():
    FIXTURE.mkdir(parents=True, exist_ok=True)
    outputs = {
        "project.godot": PROJECT,
        "preview.tscn": SCENE,
        "preview-config.json": json.dumps({
            "preview_project": str(FIXTURE),
            "preview_scene": "res://preview.tscn",
            "preview_workspace": "verification-preview",
        })
        + "\n",
    }
    for name, content in outputs.items():
        path = FIXTURE / name
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            path.write_text(content, encoding="utf-8")
    return FIXTURE / "preview-config.json"


PROJECT = """config_version=5

[application]
config/name="Agent Scene Preview Fixture"
run/main_scene="res://preview.tscn"

[display]
window/size/viewport_width=320
window/size/viewport_height=180

[physics]
2d/physics_engine="Dummy"

[rendering]
renderer/rendering_method="gl_compatibility"
"""

SCENE = """[gd_scene format=3]

[node name="Preview" type="Control"]
layout_mode = 3
anchors_preset = 15
anchor_right = 1.0
anchor_bottom = 1.0
grow_horizontal = 2
grow_vertical = 2

[node name="Background" type="ColorRect" parent="."]
layout_mode = 1
anchors_preset = 15
anchor_right = 1.0
anchor_bottom = 1.0
grow_horizontal = 2
grow_vertical = 2
color = Color(0.09411765, 0.13333334, 0.19607843, 1)

[node name="Marker" type="ColorRect" parent="."]
layout_mode = 0
offset_left = 16.0
offset_top = 16.0
offset_right = 96.0
offset_bottom = 80.0
color = Color(0.23921569, 0.8392157, 0.627451, 1)
"""


if __name__ == "__main__":
    print(prepare())
