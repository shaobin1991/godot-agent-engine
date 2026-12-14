"""Check registered project requirements before parsing or instantiating its scene."""

import json
import sys

from engine_workspace import EngineWorkspace
from owned_process import run
from runtime_projects import ROOT
from visual_client import VISUAL_BINARY

REQUIREMENTS = json.loads((ROOT / "api/project-requirements.json").read_text(encoding="utf-8"))


def probe(binary, requirements=None, *, project=None, env=None):
    if project is None:
        with EngineWorkspace(binary) as worker:
            result = probe(worker.binary, requirements, project=worker.probe_project, env=worker.env)
            result["binary"] = str(binary)
            return result
    requirements = REQUIREMENTS if requirements is None else requirements
    result = run(
        [
            str(binary),
            "--headless",
            "--path",
            str(project),
            "--script",
            str(ROOT / "workers/capabilities.gd"),
            "--",
            *requirements,
        ],
        timeout=20,
        env=env,
    )
    lines = [
        line
        for line in result.stdout.decode("utf-8", errors="replace").splitlines()
        if line.startswith("AGENT_CAPABILITIES:")
    ]
    if not lines:
        raise RuntimeError(
            "Capability probe failed before scene load: "
            + (result.stdout + result.stderr).decode("utf-8", errors="replace")[-1000:]
        )
    if b"ERROR:" in result.stdout + result.stderr:
        raise RuntimeError(
            "Capability probe logged errors: "
            + (result.stdout + result.stderr).decode("utf-8", errors="replace")[-1000:]
        )
    value = json.loads(lines[-1].split(":", 1)[1])
    value["binary"] = str(binary)
    value["required_build_options"] = {name: requirements[name] for name in value["missing"]}
    if result.returncode not in (0, 2):
        raise RuntimeError("Capability probe exited unexpectedly")
    return value


def require(binary, requirements=None, **kwargs):
    result = probe(binary, requirements, **kwargs)
    if result["missing"]:
        raise RuntimeError("Missing engine capabilities before scene load: " + json.dumps(result, ensure_ascii=False))
    return result


def require_offscreen(binary, requirements=None, **kwargs):
    result = require(binary, requirements, **kwargs)
    if sys.platform == "linux":
        from owned_process_linux import virtual_display

        virtual_display()
        return result
    if not result.get("offscreen_windows"):
        raise RuntimeError("Rebuild the Agent renderer: this binary cannot prevent visible windows during startup")
    return result


if __name__ == "__main__":
    from prepare_project_preview import EDITOR

    print(json.dumps([probe(VISUAL_BINARY), probe(EDITOR)], ensure_ascii=False, indent=2))
