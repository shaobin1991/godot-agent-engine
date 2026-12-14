"""Build the native service using the current host toolchain."""

import argparse
import os
import subprocess
import sys
from datetime import datetime

from runtime_projects import ARTIFACTS
from generate_bindings import prepare as prepare_bindings
from host_platform import build_target
from paths import ENGINE_ROOT, ROOT
from prepare_engine import prepare


def native_options(host=None, arch=None):
    current_host, current_arch = build_target()
    host, arch = host or current_host, arch or current_arch
    if host not in {"windows", "linuxbsd", "macos"} or arch not in {"x86_64", "arm64"}:
        raise ValueError("Unsupported native service build target")
    options = [
        f"platform={host}",
        "target=template_debug",
        f"arch={arch}",
        "disable_path_overrides=no",
        "modules_enabled_by_default=no",
        "module_agent_runtime_enabled=yes",
        "module_text_server_fb_enabled=yes",
        "module_mbedtls_enabled=yes",
        "module_websocket_enabled=yes",
        "disable_3d=yes",
        "vulkan=no",
        "opengl3=no",
        "sdl=no",
        "debug_symbols=no",
        "optimize=none",
        "extra_suffix=agent",
    ]
    if host == "windows":
        options += ["msvc_version=14.3", "d3d12=no", "accesskit=no"]
    elif host == "linuxbsd":
        options += [
            "x11=no",
            "wayland=no",
            "dbus=no",
            "speechd=no",
            "fontconfig=no",
            "udev=no",
            "alsa=no",
            "pulseaudio=no",
        ]
    elif host == "macos":
        options += ["metal=no"]
    return options


COMMAND = [sys.executable, "-m", "SCons", "-j8", *native_options()]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bootstrap-bindings", action="store_true")
    options = parser.parse_args()
    prepare()
    prepare_bindings(bootstrap=options.bootstrap_bindings)
    logs = ARTIFACTS
    logs.mkdir(exist_ok=True)
    previous = logs / "build-native.log"
    if previous.exists():
        previous.rename(logs / ("build-native-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".log"))
    with previous.open("w", encoding="utf-8") as log:
        log.write(" ".join(COMMAND) + "\n")
        log.flush()
        env = dict(os.environ, GODOT_AGENT_BOOTSTRAP="1" if options.bootstrap_bindings else "0")
        result = subprocess.run(COMMAND, cwd=ENGINE_ROOT, stdout=log, stderr=subprocess.STDOUT, env=env)
    print("Build exit:", result.returncode, "Log:", previous)
    raise SystemExit(result.returncode)
