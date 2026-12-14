"""Exercise real capability reports and prevent presence-only export compatibility claims."""

import json
import tempfile
from pathlib import Path

from runtime_projects import ARTIFACTS
from inspect_engine import ROOT, inspect, requirements

if __name__ == "__main__":
    invalid = [
        {"unknown": []},
        {"classes": "Node"},
        {"classes": [True]},
        {"classes": ["Node", "Node"]},
        {"classes": ["bad/name"]},
        {"physics": ["4d"]},
        {"export_templates": ["../outside.zip"]},
    ]
    for value in invalid:
        try:
            requirements(value)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid requirements accepted")
    binary = ROOT.parent / "bin/godot.windows.template_debug.x86_64.agent.exe"
    basic = inspect(binary, {"classes": ["Node2D"]})
    assert basic["status"] == "compatible" and basic["physics"] is None
    missing = inspect(binary, {"physics": ["2d", "3d"]})
    assert missing["status"] == "missing" and set(missing["missing"]) == {"physics:2d", "physics:3d"}
    with tempfile.TemporaryDirectory(dir=ARTIFACTS / "preflight") as directory:
        templates = Path(directory)
        needed = {"export_templates": ["web_nothreads_release.zip"]}
        absent = inspect(binary, needed, templates)
        assert absent["status"] == "missing"
        target = Path(absent["export_templates"]["web_nothreads_release.zip"]["path"])
        target.parent.mkdir(parents=True)
        target.write_bytes(b"not a verified template")
        present = inspect(binary, needed, templates)
        assert present["status"] == "unverified"
        assert present["export_templates"]["web_nothreads_release.zip"]["present"]
    preview_binary = ROOT.parent / "bin/godot.windows.editor.x86_64.agent_visual.exe"
    preview = {"status": "not_built", "scope": "Optional reduced diagnostic profile; not shipped in the runtime release"}
    if preview_binary.is_file():
        preview = inspect(preview_binary, {"physics": ["2d", "3d"]})
        assert preview["status"] == "missing", preview
    reports = dict(
        native=basic, missing_physics=missing, preview=preview, absent_templates=absent, unverified_templates=present
    )
    editor = ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe"
    if editor.exists():
        report = inspect(editor, {"classes": ["Node3D", "RigidBody2D"], "physics": ["2d", "3d"]})
        assert report["status"] == "compatible" and all(report["physics"]["motion"].values()), report
        assert set(report["physics"]["integration_state_classes"]) == {"2d", "3d"}, report
        reports["editor"] = report
    else:
        raise RuntimeError("Build the complete editor to verify the release profiles")
    (ARTIFACTS / "preflight/verification.json").write_text(json.dumps(reports, indent=2) + "\n", encoding="utf-8")
    print("Native and full editor capabilities, invalid inputs and template checks passed; optional reduced profile:", preview["status"])
