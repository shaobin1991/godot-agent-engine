"""Locate the paired Godot Agent MCP build for a checkout or runtime ZIP."""
import json
import os
from pathlib import Path

from host_platform import engine_binary

ENGINE = Path(__file__).resolve().parents[2]
FILES = ("package.json", "package-lock.json", "LICENSE", "build/index.js", "build/runtime.js", "build/project.js", "build/scripts/godot_operations.gd")


def directory():
    if (ENGINE / "release-manifest.json").is_file() or (ENGINE / "linux-runtime.json").is_file():
        return ENGINE / "agent/mcp/unified"
    return Path(os.environ.get("GODOT_AGENT_MCP_DIR", ENGINE.parent / "godot-agent-mcp")).resolve()


def sources():
    base = directory()
    items = {name: base / name for name in FILES}
    for path in items.values():
        if not path.is_file() or path.resolve() != path:
            raise RuntimeError(f"Missing or redirected MCP build input: {path}. Build Godot Agent MCP first.")
    package = json.loads(items["package.json"].read_text(encoding="utf-8"))
    if (package["name"], package["version"]) != ("godot-agent-mcp", "0.1.0"):
        raise RuntimeError("Expected godot-agent-mcp 0.1.0")
    return items


def configuration(node, extra_env=None):
    entry = sources()["build/index.js"]
    editor = engine_binary()
    env = dict(extra_env or {}, GODOT_PATH=str(editor), GODOT_AGENT_ROOT=str(ENGINE))
    return {"mcpServers": {"godot-agent": {"command": node, "args": [str(entry)], "env": env}}}
