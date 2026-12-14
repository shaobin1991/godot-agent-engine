"""Build an independent OpenGL preview worker without replacing the service binary."""

import argparse
import subprocess
from datetime import datetime

from runtime_projects import ARTIFACTS
from build_native import COMMAND
from paths import ENGINE_ROOT
from prepare_engine import prepare

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--editor", action="store_true", help="Build matching fixed-path editor/importer")
    args = parser.parse_args()
    prepare()
    excluded = ("opengl3=", "extra_suffix=", "target=") + (("disable_3d=",) if args.editor else ())
    options = [value for value in COMMAND if not value.startswith(excluded)]
    options += ["target=editor" if args.editor else "target=template_debug"]
    options += [
        "opengl3=yes",
        "angle=no",
        "module_gdscript_enabled=yes",
        "module_freetype_enabled=yes",
        "module_noise_enabled=yes",
        "module_webp_enabled=yes",
        "module_tilemap_enabled=yes",
        "module_navigation_2d_enabled=yes",
        "extra_suffix=agent_visual",
    ]
    if args.editor:
        options += ["module_svg_enabled=yes", "module_zip_enabled=yes", "module_regex_enabled=yes"]
    (ARTIFACTS).mkdir(exist_ok=True)
    previous = ARTIFACTS / ("build-visual-editor.log" if args.editor else "build-visual.log")
    if previous.exists():
        previous.rename(previous.with_name(previous.stem + "-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".log"))
    with previous.open("w", encoding="utf-8") as log:
        log.write(" ".join(options) + "\n")
        log.flush()
        result = subprocess.run(options, cwd=ENGINE_ROOT, stdout=log, stderr=subprocess.STDOUT)
    print("Visual build exit:", result.returncode)
    if result.returncode == 0:
        from project_capabilities import require

        binary = ENGINE_ROOT / (
            "bin/godot.windows.editor.x86_64.agent_visual.exe"
            if args.editor
            else "bin/godot.windows.template_debug.x86_64.agent_visual.exe"
        )
        require(binary)
        print("Post-build preview capabilities passed")
    raise SystemExit(result.returncode)
