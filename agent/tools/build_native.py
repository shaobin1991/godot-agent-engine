"""Build the integrated Windows native service using the repository's toolchain."""

import argparse
import subprocess
import sys
from datetime import datetime

from generate_bindings import prepare as prepare_bindings
from paths import ENGINE_ROOT, ROOT
from prepare_engine import prepare

COMMAND = [
    sys.executable,
    "-m",
    "SCons",
    "-j8",
    "platform=windows",
    "target=template_debug",
    "arch=x86_64",
    "msvc_version=14.3",
    "disable_path_overrides=no",
    "modules_enabled_by_default=no",
    "module_agent_runtime_enabled=yes",
    "module_text_server_fb_enabled=yes",
    "module_mbedtls_enabled=yes",
    "module_websocket_enabled=yes",
    "disable_3d=yes",
    "vulkan=no",
    "opengl3=no",
    "d3d12=no",
    "accesskit=no",
    "sdl=no",
    "debug_symbols=no",
    "optimize=none",
    "extra_suffix=agent",
]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bootstrap-bindings", action="store_true")
    options = parser.parse_args()
    prepare()
    prepare_bindings(bootstrap=options.bootstrap_bindings)
    logs = ROOT / "artifacts"
    logs.mkdir(exist_ok=True)
    previous = logs / "build-native.log"
    if previous.exists():
        previous.rename(logs / ("build-native-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".log"))
    with previous.open("w", encoding="utf-8") as log:
        log.write(" ".join(COMMAND) + "\n")
        log.flush()
        result = subprocess.run(COMMAND, cwd=ENGINE_ROOT, stdout=log, stderr=subprocess.STDOUT)
    print("Build exit:", result.returncode, "Log:", previous)
    raise SystemExit(result.returncode)
