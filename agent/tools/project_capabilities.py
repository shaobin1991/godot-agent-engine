"""Check registered project requirements before parsing or instantiating its scene."""

import json
import subprocess

from paths import VISUAL_PROJECT, ensure_visual_cache
from verify_native import ROOT
from visual_client import VISUAL_BINARY

REQUIREMENTS = json.loads((ROOT / "api/project-requirements.json").read_text(encoding="utf-8"))


def probe(binary, requirements=None):
    ensure_visual_cache()
    requirements = REQUIREMENTS if requirements is None else requirements
    result = subprocess.run(
        [
            str(binary),
            "--headless",
            "--path",
            str(VISUAL_PROJECT),
            "--script",
            str(ROOT / "workers/capabilities.gd"),
            "--",
            *requirements,
        ],
        capture_output=True,
        timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    lines = [
        line
        for line in result.stdout.decode("utf-8", errors="replace").splitlines()
        if line.startswith("AGENT_CAPABILITIES:")
    ]
    if not lines:
        raise RuntimeError(
            "Capability probe failed before scene load: " + result.stderr.decode("utf-8", errors="replace")[-1000:]
        )
    if b"ERROR:" in result.stderr:
        raise RuntimeError("Capability probe logged errors: " + result.stderr.decode("utf-8", errors="replace")[-1000:])
    value = json.loads(lines[-1].split(":", 1)[1])
    value["binary"] = str(binary)
    value["required_build_options"] = {name: requirements[name] for name in value["missing"]}
    if result.returncode not in (0, 2):
        raise RuntimeError("Capability probe exited unexpectedly")
    return value


def require(binary, requirements=None):
    result = probe(binary, requirements)
    if result["missing"]:
        raise RuntimeError("Missing engine capabilities before scene load: " + json.dumps(result, ensure_ascii=False))
    return result


def require_offscreen(binary, requirements=None):
    result = require(binary, requirements)
    if not result.get("offscreen_windows"):
        raise RuntimeError("Rebuild the Agent renderer: this binary cannot prevent visible windows during startup")
    return result


if __name__ == "__main__":
    from prepare_project_preview import EDITOR

    print(json.dumps([probe(VISUAL_BINARY), probe(EDITOR)], ensure_ascii=False, indent=2))
