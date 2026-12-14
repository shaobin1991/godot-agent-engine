"""Check the pinned upstream MCP server against an isolated project and our editor."""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from host_platform import engine_binary
from runtime_projects import ARTIFACTS
from paths import ENGINE_ROOT, ROOT

PACKAGE = ROOT / "mcp/node_modules/@coding-solo/godot-mcp"
EDITOR = engine_binary()


async def verify(project):
    node = shutil.which("node")
    if not node or not (PACKAGE / "build/index.js").is_file() or not EDITOR.is_file():
        raise RuntimeError("Install Node.js, run npm ci --prefix agent/mcp, and build the editor first.")
    example = json.loads((ROOT / "mcp/servers.example.json").read_text(encoding="utf-8"))
    configured = example["mcpServers"]["godot-agent"]["env"]["GODOT_PATH"]
    if os.name == "nt":
        assert Path(configured.replace("C:/path/to/godot-agent-engine", str(ENGINE_ROOT))).resolve() == EDITOR.resolve()
    declared = json.loads((ROOT / "mcp/package.json").read_text(encoding="utf-8"))
    installed = json.loads((PACKAGE / "package.json").read_text(encoding="utf-8"))
    assert installed["version"] == declared["dependencies"]["@coding-solo/godot-mcp"]
    parameters = StdioServerParameters(
        command=node,
        args=[str(PACKAGE / "build/index.js")],
        cwd=str(ROOT / "mcp"),
        env={**os.environ, "GODOT_PATH": str(EDITOR), "DEBUG": "false"},
    )
    with (ARTIFACTS / "external-mcp.stderr.log").open("w", encoding="utf-8") as log:
        async with stdio_client(parameters, errlog=log) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                initialized = await client.initialize()
                tools = await client.list_tools()
                names = {entry.name for entry in tools.tools}
                assert {"get_godot_version", "get_project_info", "create_scene", "add_node", "save_scene"} <= names

                async def call(name, **arguments):
                    response = await client.call_tool(name, arguments)
                    assert not response.isError, response
                    return "\n".join(item.text for item in response.content if item.type == "text")

                version = await call("get_godot_version")
                actual = subprocess.check_output([str(EDITOR), "--version"], text=True).strip()
                assert version.strip() == actual
                info = await call("get_project_info", projectPath=str(project))
                info = json.loads(info)
                assert Path(info["path"]) == project and info["godotVersion"] == actual, info
                await call(
                    "create_scene", projectPath=str(project), scenePath="scenes/main.tscn", rootNodeType="Node2D"
                )
                assert (project / "scenes/main.tscn").is_file()
                await call(
                    "add_node",
                    projectPath=str(project),
                    scenePath="scenes/main.tscn",
                    nodeType="Node2D",
                    nodeName="Player",
                    parentNodePath="root",
                    properties={"visible": False, "rotation": 0.25},
                )
                await call(
                    "save_scene", projectPath=str(project), scenePath="scenes/main.tscn", newPath="scenes/copied.tscn"
                )
                assert (project / "scenes/copied.tscn").is_file()
                await call(
                    "create_scene", projectPath=str(project), scenePath="scenes/spatial.tscn", rootNodeType="Node3D"
                )
                await call(
                    "add_node",
                    projectPath=str(project),
                    scenePath="scenes/spatial.tscn",
                    nodeType="RigidBody3D",
                    nodeName="Body",
                    parentNodePath="root",
                    properties={"freeze": True},
                )
                rejected = await client.call_tool("get_project_info", {"projectPath": str(project / "missing")})
                assert rejected.isError
                return dict(
                    status="passed",
                    package=installed["name"],
                    version=installed["version"],
                    protocol_version=initialized.protocolVersion,
                    tools=sorted(names),
                    engine_version=actual,
                )


def main():
    artifacts = ARTIFACTS
    artifacts.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="external-mcp-", dir=artifacts) as directory:
        project = Path(directory)
        (project / "project.godot").write_text(
            'config_version=5\n[application]\nconfig/name="Upstream MCP Fixture"\n'
            '[physics]\n2d/physics_engine="Dummy"\n',
            encoding="utf-8",
        )
        cache = project / ".godot/global_script_class_cache.cfg"
        cache.parent.mkdir()
        cache.write_text("list=[]\n", encoding="utf-8")
        report = asyncio.run(verify(project))
        script = project / "verify_scene.gd"
        script.write_text(
            """extends SceneTree
func _initialize():
    for path in ["res://scenes/main.tscn", "res://scenes/copied.tscn"]:
        var scene = load(path).instantiate()
        if not scene is Node2D or scene.get_child_count() != 1:
            quit(1)
            return
        var player = scene.get_node_or_null("Player")
        if not player is Node2D or player.visible or not is_equal_approx(player.rotation, 0.25):
            quit(1)
            return
        scene.free()
    var spatial = load("res://scenes/spatial.tscn").instantiate()
    if not spatial is Node3D or not spatial.get_node("Body") is RigidBody3D or not spatial.get_node("Body").freeze:
        quit(1)
        return
    spatial.free()
    print("EXTERNAL_MCP_SCENES_OK")
    quit()
""",
            encoding="utf-8",
        )
        checked = subprocess.run(
            [str(EDITOR), "--headless", "--path", str(project), "--script", str(script)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        output = checked.stdout + checked.stderr
        (artifacts / "external-mcp-scene-reload.log").write_text(output, encoding="utf-8")
        assert checked.returncode == 0 and "EXTERNAL_MCP_SCENES_OK" in output and "ERROR:" not in output, output
        report["checks"] = [
            "MCP SDK initialization and tool discovery",
            "version matches the custom editor",
            "project inspection",
            "create 2D/3D scenes, add nodes with properties, and save a copy",
            "2D scenes and a 3D rigid body reload with the expected nodes and properties",
            "missing project rejected",
        ]
        report["editor_sha256"] = hashlib.sha256(EDITOR.read_bytes()).hexdigest()
        report["package_lock_sha256"] = hashlib.sha256((ROOT / "mcp/package-lock.json").read_bytes()).hexdigest()
        report["scope"] = (
            "Isolated project operations only; no acceptance for every upstream tool or GUI editor workflow."
        )
        (artifacts / "external-mcp-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
