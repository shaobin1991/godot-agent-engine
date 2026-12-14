"""Check that the integrated engine descends from the declared stable release."""

import json
import subprocess

from runtime_projects import ROOT

ENGINE_ROOT = ROOT.parent


def prepare():
    baseline = json.loads((ROOT / "baseline.json").read_text(encoding="utf-8"))
    subprocess.run(
        ["git", "-C", str(ENGINE_ROOT), "merge-base", "--is-ancestor", baseline["commit"], "HEAD"], check=True
    )


if __name__ == "__main__":
    prepare()
