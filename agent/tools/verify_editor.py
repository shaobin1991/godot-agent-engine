"""Verify editor import, resource saving, real 2D/3D physics and native Agent startup."""

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

from host_platform import engine_binary, process_options
from runtime_projects import ARTIFACTS

ROOT = Path(__file__).resolve().parents[1]
ENGINE_ROOT = ROOT.parent
BINARY = engine_binary()

PROBE = """extends SceneTree

func _initialize():
    call_deferred("check")

func fail(message: String):
    push_error(message)
    quit(1)

func check():
    var scene = Node3D.new()
    scene.name = "Verification"
    var packed = PackedScene.new()
    if packed.pack(scene) != OK or ResourceSaver.save(packed, "res://saved.tscn") != OK:
        fail("Cannot save scene")
        return
    scene.free()
    var loaded = load("res://saved.tscn").instantiate()
    root.add_child(loaded)
    if not loaded is Node3D:
        fail("Saved scene did not reload")
        return
    var floor3 = StaticBody3D.new()
    var shape3 = CollisionShape3D.new()
    var box3 = BoxShape3D.new()
    box3.size = Vector3(20, 1, 20)
    shape3.shape = box3
    floor3.add_child(shape3)
    loaded.add_child(floor3)
    var body3 = RigidBody3D.new()
    var sphere = CollisionShape3D.new()
    sphere.shape = SphereShape3D.new()
    body3.add_child(sphere)
    body3.position.y = 4
    loaded.add_child(body3)
    var floor2 = StaticBody2D.new()
    var shape2 = CollisionShape2D.new()
    var box2 = RectangleShape2D.new()
    box2.size = Vector2(200, 20)
    shape2.shape = box2
    floor2.add_child(shape2)
    floor2.position.y = 100
    root.add_child(floor2)
    var body2 = RigidBody2D.new()
    var circle = CollisionShape2D.new()
    var circle_shape = CircleShape2D.new()
    circle_shape.radius = 10
    circle.shape = circle_shape
    body2.add_child(circle)
    root.add_child(body2)
    for i in range(180):
        await physics_frame
    if abs(body3.position.y - 1.0) > 0.15 or abs(body2.position.y - 80.0) > 2.0:
        fail("Physics did not fall and settle on the floors: %s / %s" % [body3.position, body2.position])
        return
    print("AGENT_EDITOR_CHECK:" + JSON.stringify({"saved_scene": true,
        "body_2d_y": body2.position.y, "body_3d_y": body3.position.y,
        "physics_2d": ProjectSettings.get_setting("physics/2d/physics_engine"),
        "physics_3d": ProjectSettings.get_setting("physics/3d/physics_engine")}))
    quit(0)
"""


def verify(graphical=False):
    output = ARTIFACTS / "editor"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="check-", dir=output) as directory:
        workspace = Path(directory)
        project = workspace / "project"
        project.mkdir()
        editor = workspace / "editor"
        editor.mkdir()
        runtime_binary = editor / BINARY.name
        shutil.copy2(BINARY, runtime_binary)
        (editor / "_sc_").touch()
        (project / "project.godot").write_text(
            'config_version=5\n[application]\nconfig/name="Editor verification"\n'
            'run/main_scene="res://bootstrap.tscn"\n'
            "[display]\nwindow/size/no_focus=true\n"
            '[rendering]\nrenderer/rendering_method="gl_compatibility"\n',
            encoding="utf-8",
        )
        (project / "bootstrap.tscn").write_text(
            '[gd_scene format=3]\n[node name="Bootstrap" type="Node"]\n', encoding="utf-8"
        )

        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        png = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff"))
            + chunk(b"IEND", b"")
        )

        def run(label, args, data=None, graphical=False):
            result = subprocess.run(
                [str(runtime_binary), *([] if graphical else ["--headless"]), "--path", str(project), *args],
                input=data,
                capture_output=True,
                timeout=120,
                **process_options(),
            )
            text = (result.stdout + result.stderr).decode("utf-8", errors="replace")
            (output / (label + ".log")).write_text(text, encoding="utf-8")
            if result.returncode or "ERROR:" in text or "Dummy" in text:
                raise RuntimeError("Editor verification failed: " + label + "; inspect " + str(output))
            return result.stdout.decode("utf-8", errors="replace")

        # Initialize documentation before testing immediate CLI-import shutdown.
        startup = ["--editor", "--quit-after", "120", "--max-fps", "60"]
        if graphical:
            startup += ["--rendering-method", "gl_compatibility", "--position", "-32000,-32000"]
        run("graphical" if graphical else "headless-startup", startup, graphical=graphical)
        (project / "pixel.png").write_bytes(png)
        run("import", ["--editor", "--import"])
        assert list((project / ".godot/imported").glob("*.ctex")), "Texture importer did not produce a resource"
        # Keep the runtime probe separate from the editor asset-import and script-documentation lifecycle.
        (project / "check.gd").write_text(PROBE, encoding="utf-8")
        text = run("physics", ["--script", str(project / "check.gd"), "--fixed-fps", "60"])
        physics = json.loads(
            next(line.split(":", 1)[1] for line in text.splitlines() if line.startswith("AGENT_EDITOR_CHECK:"))
        )
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "engine.info"},
            {"jsonrpc": "2.0", "id": 2, "method": "server.shutdown"},
        ]
        text = run(
            "agent",
            ["--quiet", "--main-loop", "AgentMainLoop", "--", "--transport", "stdio"],
            ("\n".join(json.dumps(r) for r in requests) + "\n").encode(),
        )
        replies = {r["id"]: r for r in map(json.loads, text.splitlines())}
        assert replies[1]["result"]["implementation"] == "native-agent-runtime"
        assert replies[2]["result"]["stopping"]
    report = dict(
        status="passed",
        binary=str(BINARY),
        executable_sha256=hashlib.sha256(BINARY.read_bytes()).hexdigest(),
        configuration="Temporary self-contained editor with a fresh documentation cache",
        physics=physics,
        checks=[
            "editor import and PNG resource",
            "graphical OpenGL editor startup and clean exit" if graphical else "headless editor startup and clean exit",
            "save and reload a Node3D scene",
            "real 2D and 3D gravity and floor collision",
            "Agent STDIO startup and shutdown",
        ],
    )
    (output / "verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graphical", action="store_true", help="Also verify graphical OpenGL startup")
    verify(graphical=parser.parse_args().graphical)
