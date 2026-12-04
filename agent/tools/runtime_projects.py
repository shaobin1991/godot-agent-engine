"""Prepare ignored project configurations for the service and image workers."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def artifact_root():
    configured = os.environ.get("GODOT_AGENT_ARTIFACT_ROOT")
    if configured is None:
        return ROOT / "artifacts"
    base = Path(configured)
    if not configured.strip() or not base.is_absolute() or base.resolve() != base:
        raise ValueError("GODOT_AGENT_ARTIFACT_ROOT must be an absolute path without redirects")
    if base.is_relative_to(ROOT.parent) or ROOT.parent.is_relative_to(base):
        raise ValueError("External artifact root must not overlap the engine installation")
    base.mkdir(parents=True, exist_ok=True)
    marker = base / ".godot-agent-artifacts-v1"
    if not marker.exists():
        if any(base.iterdir()) and not marker.exists():
            raise ValueError("External artifact root must be empty or already owned")
        marker.mkdir(exist_ok=True)
    if marker.resolve() != marker or not marker.is_dir():
        raise ValueError("External artifact root ownership is invalid")
    return base


ARTIFACTS = artifact_root()
NATIVE_PROJECT = ARTIFACTS / "runtime/native"
VISUAL_PROJECT = ARTIFACTS / "runtime/visual"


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
