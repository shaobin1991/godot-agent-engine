"""Read-only Agent engine preflight against an explicit capability requirements file."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from runtime_projects import ARTIFACTS

ROOT = Path(__file__).resolve().parents[1]
BACKENDS = {"2d": ["GodotPhysicsServer2D"], "3d": ["GodotPhysicsServer3D", "JoltPhysicsServer3D"]}
PROBE = """extends SceneTree

var integration_states = {}

func capture_state(state, dimension):
    integration_states[dimension] = state.get_class()

func _initialize():
    call_deferred("check")

func check():
    var bodies = {}
    for dimension in ["2D", "3D"]:
        if not ClassDB.class_exists("RigidBody" + dimension):
            continue
        var body = ClassDB.instantiate("RigidBody" + dimension)
        var collision = ClassDB.instantiate("CollisionShape" + dimension)
        collision.shape = ClassDB.instantiate("CircleShape2D" if dimension == "2D" else "SphereShape3D")
        body.add_child(collision)
        root.add_child(body)
        var server = Engine.get_singleton("PhysicsServer" + dimension)
        server.call("body_set_force_integration_callback", body.get_rid(), Callable(self, "capture_state"), dimension.to_lower())
        bodies[dimension] = body
    for i in range(30):
        await physics_frame
    var motion = {}
    for dimension in ["2D", "3D"]:
        motion[dimension.to_lower()] = bodies.has(dimension) and abs(bodies[dimension].position.y) > 0.1
    print("AGENT_PREFLIGHT:" + JSON.stringify({"motion": motion, "integration_state_classes": integration_states, "data_dir": OS.get_data_dir(),
        "configured_physics": {"2d": ProjectSettings.get_setting("physics/2d/physics_engine", "DEFAULT"),
        "3d": ProjectSettings.get_setting("physics/3d/physics_engine", "DEFAULT")},
        "features": {"editor": OS.has_feature("editor")}}))
    quit(0)
"""


def requirements(value):
    if not isinstance(value, dict) or set(value) - {"classes", "physics", "export_templates"}:
        raise ValueError("Requirements accept only classes, physics and export_templates")
    for key in ["classes", "physics", "export_templates"]:
        values = value.get(key, [])
        if not isinstance(values, list) or len(values) > 64 or any(not isinstance(v, str) for v in values):
            raise ValueError("Requirements must contain bounded string lists")
        if len(values) != len(set(values)):
            raise ValueError("Duplicate requirement")
    if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", v) for v in value.get("classes", [])):
        raise ValueError("Invalid class name")
    if set(value.get("physics", [])) - {"2d", "3d"}:
        raise ValueError("Physics requirements must be 2d or 3d")
    if any(
        not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}\.(zip|exe)", v) for v in value.get("export_templates", [])
    ):
        raise ValueError("Export templates must be individual .zip or .exe filenames")
    return value


def inspect(binary, needed, templates_dir=None):
    needed = requirements(needed)
    binary = Path(binary).resolve(strict=True)
    if binary.name.endswith(".console.exe"):
        binary = binary.with_name(binary.name.replace(".console.exe", ".exe")).resolve(strict=True)
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    artifact = ARTIFACTS / "preflight"
    artifact.mkdir(parents=True, exist_ok=True)
    classes = sorted(
        set(needed.get("classes", []))
        | {"GDScript", "Node3D"}
        | {name for names in BACKENDS.values() for name in names}
    )
    with tempfile.TemporaryDirectory(dir=artifact) as directory:
        project = Path(directory)
        (project / "project.godot").write_text(
            'config_version=5\n[application]\nconfig/name="Capability preflight"\n'
            'run/main_scene="res://bootstrap.tscn"\n',
            encoding="utf-8",
        )
        # Editor builds require a main scene even when a custom MainLoop will own execution.
        (project / "bootstrap.tscn").write_text(
            '[gd_scene format=3]\n[node name="Bootstrap" type="Node"]\n', encoding="utf-8"
        )
        cache = project / ".godot/global_script_class_cache.cfg"
        cache.parent.mkdir()
        cache.write_text("list=[]\n", encoding="utf-8")

        def run(args, data=None):
            return subprocess.run(
                [str(binary), "--headless", "--path", str(project), *args],
                input=data,
                capture_output=True,
                timeout=45,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )

        requests = [{"jsonrpc": "2.0", "id": 1, "method": "godot.engine_version"}]
        requests += [
            {"jsonrpc": "2.0", "id": index + 10, "method": "godot.class_exists", "params": {"class": name}}
            for index, name in enumerate(classes)
        ]
        requests.append({"jsonrpc": "2.0", "id": 2, "method": "server.shutdown"})
        result = run(
            ["--quiet", "--main-loop", "AgentMainLoop", "--", "--transport", "stdio"],
            ("\n".join(json.dumps(r) for r in requests) + "\n").encode(),
        )
        replies = {r["id"]: r for r in map(json.loads, result.stdout.splitlines())}
        if (
            result.returncode
            or any("error" in r for r in replies.values())
            or set(replies) != {r["id"] for r in requests}
        ):
            raise RuntimeError(
                "Native capability query failed: " + result.stderr.decode("utf-8", errors="replace")[-2000:]
            )
        engine = replies[1]["result"]
        available = {name: replies[i + 10]["result"] for i, name in enumerate(classes)}
        simulation = None
        diagnostic = "No GDScript runtime; simulation and renderer features are unverified"
        if available["GDScript"]:
            (project / "probe.gd").write_text(PROBE, encoding="utf-8")
            result = run(["--script", str(project / "probe.gd"), "--fixed-fps", "60"])
            diagnostic = result.stderr.decode("utf-8", errors="replace")
            lines = [line for line in result.stdout.splitlines() if line.startswith(b"AGENT_PREFLIGHT:")]
            if result.returncode == 0 and b"ERROR:" not in result.stderr and len(lines) == 1:
                simulation = json.loads(lines[0].split(b":", 1)[1])
    missing = ["class:" + name for name in needed.get("classes", []) if not available[name]]
    unverified = []
    for dimension in needed.get("physics", []):
        if simulation is not None:
            if not simulation["motion"][dimension]:
                missing.append("physics:" + dimension)
        elif any(available[name] for name in BACKENDS[dimension]):
            unverified.append("physics:" + dimension)
        else:
            missing.append("physics:" + dimension)
    version = f"{engine['major']}.{engine['minor']}"
    if engine["patch"]:
        version += f".{engine['patch']}"
    version += "." + engine["status"]
    template_root = Path(templates_dir).resolve() if templates_dir else None
    if template_root is None:
        if any((binary.parent / name).is_file() for name in ["_sc_", "._sc_"]):
            template_root = binary.parent / "editor_data/export_templates"
        else:
            data_dir = simulation["data_dir"] if simulation else os.environ.get("APPDATA")
            if data_dir:
                template_root = Path(data_dir) / "Godot/export_templates"
    templates = {}
    for name in needed.get("export_templates", []):
        file = template_root / version / name if template_root else None
        templates[name] = dict(
            path=str(file) if file else None,
            present=file.is_file() if file else None,
            export_execution="not_verified",
            source_compatibility="not_verified",
        )
        if file is None:
            unverified.append("template:" + name)
        elif not file.is_file():
            missing.append("template:" + name)
        else:
            unverified.append("template:" + name + ":export")
    if hashlib.sha256(binary.read_bytes()).hexdigest() != digest:
        raise RuntimeError("Executable changed during preflight; retry against an immutable build")
    build = None
    manifest_path = ROOT / "artifacts/editor/build.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("files_sha256", {}).get(binary.name) == digest:
            build = {
                key: manifest.get(key) for key in ["source_commit", "source_dirty", "build_options", "enabled_modules"]
            }
    return dict(
        status="missing" if missing else "unverified" if unverified else "compatible",
        binary=str(binary),
        executable_sha256=digest,
        verified_build_manifest=build,
        enabled_modules=build.get("enabled_modules") if build else None,
        engine=engine,
        requirements=needed,
        classes=available,
        physics=simulation,
        probe_diagnostics=diagnostic[-4000:],
        export_templates=templates,
        missing=missing,
        unverified=unverified,
        scope="Default binary configuration in a temporary project; gravity probe, not collision or game/export validation",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--requirements", type=Path, required=True)
    parser.add_argument("--templates-dir", type=Path)
    args = parser.parse_args()
    report = inspect(args.binary, json.loads(args.requirements.read_text(encoding="utf-8")), args.templates_dir)
    print(json.dumps(report, indent=2))
    raise SystemExit({"compatible": 0, "missing": 2, "unverified": 3}[report["status"]])
