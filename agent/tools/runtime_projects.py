"""Prepare ignored project configurations for the service and image workers."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NATIVE_PROJECT = ROOT / "artifacts/runtime/native"
VISUAL_PROJECT = ROOT / "artifacts/runtime/visual"


def _prepare(project, configuration):
    project.mkdir(parents=True, exist_ok=True)
    config = project / "project.godot"
    if not config.exists():
        config.write_text(configuration, encoding="utf-8")
    cache = project / ".godot/global_script_class_cache.cfg"
    cache.parent.mkdir(parents=True, exist_ok=True)
    if not cache.exists():
        cache.write_text("list=[]\n", encoding="utf-8")
    return project


def ensure_native_cache():
    """Prepare the scene-free service project and its empty script-class cache."""
    return _prepare(NATIVE_PROJECT, NATIVE_CONFIG)


def ensure_visual_cache():
    """Prepare the worker configuration without requiring an editor import."""
    return _prepare(VISUAL_PROJECT, VISUAL_CONFIG)


NATIVE_CONFIG = """config_version=5

[application]
config/name="Godot Agent Native Runtime"
run/main_loop_type="AgentMainLoop"

[physics]
2d/physics_engine="Dummy"

[rendering]
renderer/rendering_method="gl_compatibility"
"""

VISUAL_CONFIG = """config_version=5

[application]
config/name="Agent Visual Preview"

[display]
window/size/viewport_width=480
window/size/viewport_height=270
window/size/window_width_override=480
window/size/window_height_override=270

[rendering]
renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
textures/default_filters/use_nearest_mipmap_filter=false

[physics]
2d/physics_engine="Dummy"
"""


if __name__ == "__main__":
    print(ensure_native_cache())
    print(ensure_visual_cache())
