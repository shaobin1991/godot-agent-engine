"""Check generated configuration, idempotence and preview workspace isolation."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from runtime_projects import ARTIFACTS, ROOT, _prepare, ensure_native_cache, ensure_visual_cache
from verification_project import prepare

if __name__ == "__main__":
    for build in [ensure_native_cache, ensure_visual_cache]:
        project = build()
        before = (project / "project.godot").read_bytes()
        assert build() == project
        assert (project / "project.godot").read_bytes() == before
        assert (project / ".godot/global_script_class_cache.cfg").is_file()
    with tempfile.TemporaryDirectory(dir=ARTIFACTS) as directory:
        project = Path(directory)
        (project / "project.godot").write_text("existing configuration", encoding="utf-8")
        _prepare(project, "replacement")
        assert (project / "project.godot").read_text(encoding="utf-8") == "existing configuration"
        config = project / "config.json"
        environment = os.environ.copy()
        environment["GODOT_AGENT_CONFIG"] = str(config)
        for name in ["../outside", "a/b", "UPPER", "a" * 65, "", True]:
            config.write_text(json.dumps({"preview_workspace": name}), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-c", "import paths"], cwd=ROOT / "tools", env=environment, capture_output=True
            )
            assert result.returncode != 0 and b"preview_workspace" in result.stderr, result.stderr
    config = prepare()
    before = {p.name: p.read_bytes() for p in config.parent.iterdir() if p.is_file()}
    assert prepare() == config
    assert {p.name: p.read_bytes() for p in config.parent.iterdir() if p.is_file()} == before
    settings = json.loads(config.read_text(encoding="utf-8"))
    assert settings["preview_workspace"] != "project-preview"
    assert Path(settings["preview_project"]) == config.parent
    print("Runtime configuration, preserved settings, generated fixture and workspace validation passed")
