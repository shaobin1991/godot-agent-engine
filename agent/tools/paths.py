"""Locations shared by build tools and clients in the source-engine repository."""

import json
import os
import re
from pathlib import Path

from runtime_projects import (  # noqa: F401
    ARTIFACTS,
    NATIVE_PROJECT,
    VISUAL_PROJECT,
    ensure_native_cache,
    ensure_visual_cache,
)

ROOT = Path(__file__).resolve().parents[1]
ENGINE_ROOT = ROOT.parent
configuration = Path(os.environ.get("GODOT_AGENT_CONFIG", ROOT / "local.json"))
if "GODOT_AGENT_CONFIG" in os.environ and not configuration.is_file():
    raise ValueError("GODOT_AGENT_CONFIG must point to an existing JSON file")
settings = json.loads(configuration.read_text(encoding="utf-8")) if configuration.exists() else {}
project = settings.get("preview_project")
if project is not None and (not isinstance(project, str) or not project.strip()):
    raise ValueError("preview_project must be a non-empty path string")
if project is None:
    from verification_project import prepare

    PROJECT_SOURCE = prepare().parent
else:
    PROJECT_SOURCE = Path(project)
if not PROJECT_SOURCE.is_absolute():
    PROJECT_SOURCE = ENGINE_ROOT / PROJECT_SOURCE
PREVIEW_SCENE = settings.get("preview_scene", "res://preview.tscn")
workspace = settings.get("preview_workspace", "project-preview")
if not isinstance(workspace, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", workspace):
    raise ValueError("preview_workspace must be a lowercase artifact directory name of at most 64 characters")
PREVIEW_WORKSPACE = ARTIFACTS / workspace
if PREVIEW_WORKSPACE.resolve() != ARTIFACTS.resolve() / workspace:
    raise ValueError("preview_workspace must stay inside the artifact directory")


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
    if (
        type(width) is not int
        or type(height) is not int
        or not 64 <= width <= 4096
        or not 64 <= height <= 4096
        or width * height > 8 * 1024 * 1024
    ):
        raise ValueError("width and height must be integers in 64..4096, with at most 8388608 total pixels")


validate_scene(PREVIEW_SCENE)
