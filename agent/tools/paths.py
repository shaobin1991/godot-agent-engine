"""Locations shared by build tools and clients in the source-engine repository."""

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE_ROOT = ROOT.parent
configuration = Path(os.environ.get("GODOT_AGENT_CONFIG", ROOT / "local.json"))
if "GODOT_AGENT_CONFIG" in os.environ and not configuration.is_file():
    raise ValueError("GODOT_AGENT_CONFIG must point to an existing JSON file")
settings = json.loads(configuration.read_text(encoding="utf-8")) if configuration.exists() else {}
project = settings.get("preview_project")
if project is not None and (not isinstance(project, str) or not project.strip()):
    raise ValueError("preview_project must be a non-empty path string")
PROJECT_SOURCE = Path(project) if project else ROOT / "preview-project"
if not PROJECT_SOURCE.is_absolute():
    PROJECT_SOURCE = ENGINE_ROOT / PROJECT_SOURCE
PREVIEW_SCENE = settings.get("preview_scene", "res://preview.tscn")


def validate_scene(scene):
    if not isinstance(scene, str) or not scene.startswith("res://") or not scene.endswith(".tscn"):
        raise ValueError("scene must be a res:// path to a .tscn file")
    relative = scene[6:]
    if len(scene.encode("utf-8")) > 256 or any(part in {"", ".", ".."} for part in relative.split("/")):
        raise ValueError("scene must be a canonical project-relative path of at most 256 UTF-8 bytes")
    if any(c in relative for c in ("\\", ":")) or any(ord(c) < 32 for c in scene):
        raise ValueError("scene contains invalid path characters")
    return scene


def validate_preview(scene, width, height):
    validate_scene(scene)
    if type(width) is not int or type(height) is not int or not 64 <= width <= 1920 or not 64 <= height <= 1080:
        raise ValueError("width must be 64..1920 and height 64..1080, both integers")


validate_scene(PREVIEW_SCENE)


def _ensure_fixture_cache(project):
    cache = ROOT / project / ".godot/global_script_class_cache.cfg"
    cache.parent.mkdir(parents=True, exist_ok=True)
    if not cache.exists():
        cache.write_text("list=[]\n", encoding="utf-8")


def ensure_visual_cache():
    """The fixed probe/UI fixture has no global classes and needs no editor import."""
    _ensure_fixture_cache("visual-project")


def ensure_native_cache():
    """The fixed native service fixture also has no script classes."""
    _ensure_fixture_cache("native-project")
