"""Defer project GUI resources while an isolated editor builds their import cache."""

import re
from contextlib import contextmanager


@contextmanager
def deferred_gui_import(project):
    override = project / "project.godot"
    if override.is_symlink() or not override.is_file():
        raise ValueError("Import settings must be an owned project.godot file")
    previous = override.read_bytes()
    # Editor startup ignores override.cfg and loads ThemeDB before importing fonts.
    names = {b"theme/custom_font", b"theme/custom"}
    names.update(
        name for _, name in re.findall(rb'(?m)^\s*("?)(theme/custom(?:_font)?\.[A-Za-z0-9_.-]+)\1\s*=', previous)
    )
    bootstrap = b"\n[gui]\n" + b"".join(name + b'=""\n' for name in sorted(names))
    override.write_bytes(previous + bootstrap)
    try:
        # Escaped names may hide GUI settings, so validate those configurations conservatively.
        yield b"gui" in previous or b"\\" in previous
    finally:
        override.write_bytes(previous)
