"""Check that the integrated engine descends from the declared stable release."""

import json
import subprocess

from paths import ENGINE_ROOT, ROOT


def prepare():
    baseline = json.loads((ROOT / "baseline.json").read_text(encoding="utf-8"))
    subprocess.run(
        ["git", "-C", str(ENGINE_ROOT), "merge-base", "--is-ancestor", baseline["commit"], "HEAD"], check=True
    )


if __name__ == "__main__":
    prepare()
