"""Check snapshot contents, pruned directories, cancellation and redirected paths."""

import os
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

import project_files
from project_files import collect, digest
from worker_control import JobCancelled, current_job


def main():
    with tempfile.TemporaryDirectory(prefix="project-files-") as temporary:
        root = Path(temporary)
        project = root / "project"
        included = ["project.godot", "nested/source.gd", "nested/.godot/resource.tres"]
        caches = [
            ".godot/uid_cache.bin",
            ".godot/global_script_class_cache.cfg",
            ".godot/scene_groups_cache.cfg",
            ".godot/imported/nested/texture.ctex",
            ".godot/imported/nested/.godot/data.res",
        ]
        ignored = [
            ".git/objects/ignored",
            "nested/.codex/ignored",
            "nested/__pycache__/ignored",
            ".godot/editor/layout.cfg",
            ".godot/shader_cache/ignored",
            ".godot/.gdignore",
        ]
        for name in included + caches + ignored:
            path = project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name, encoding="utf-8")
        walked = []
        original = os.walk

        def observed(*args, **kwargs):
            for row in original(*args, **kwargs):
                walked.append(Path(row[0]).relative_to(project).as_posix())
                yield row

        with patch.object(project_files.os, "walk", observed):
            assert collect(project, False) == {name: digest(project / name) for name in sorted(included)}
        assert set(walked) == {".", "nested", "nested/.godot"}, walked
        walked.clear()
        with patch.object(project_files.os, "walk", observed):
            assert collect(project) == {name: digest(project / name) for name in sorted(included + caches)}
        assert not any(
            part in {".git", ".codex", "__pycache__", "editor", "shader_cache"}
            for name in walked
            for part in Path(name).parts
        )
        walked.clear()
        with (
            patch.object(project_files.os, "walk", observed),
            patch.object(project_files, "digest", wraps=digest) as hashed,
        ):
            assert collect(project, imported_only=True) == {
                name: digest(project / name) for name in sorted(caches) if name.startswith(".godot/imported/")
            }
        assert {call.args[0].relative_to(project).as_posix() for call in hashed.call_args_list} == {
            name for name in caches if name.startswith(".godot/imported/")
        }
        assert all(name == "." or name == ".godot" or name.startswith(".godot/imported") for name in walked)
        assert ".godot/imported/nested/.godot" in walked
        empty = root / "empty"
        empty.mkdir()
        (empty / "project.godot").write_text("source", encoding="utf-8")
        with patch.object(project_files, "digest", side_effect=AssertionError("Unrelated source was hashed")):
            assert collect(empty, imported_only=True) == {}
        before = collect(project, False)
        (project / "nested/source.gd").write_text("changed", encoding="utf-8")
        (project / "new.tres").write_text("new", encoding="utf-8")
        (project / "project.godot").unlink()
        after = collect(project, False)
        assert after["nested/source.gd"] != before["nested/source.gd"]
        assert "new.tres" in after and "project.godot" not in after

        class Cancelled:
            def check(self):
                raise JobCancelled("cancelled scan")

        token = current_job.set(Cancelled())
        try:
            for imported_only in [False, True]:
                try:
                    collect(project, imported_only=imported_only)
                except JobCancelled:
                    pass
                else:
                    raise AssertionError("Cancelled snapshot succeeded")
        finally:
            current_job.reset(token)
        outside = root / "outside"
        outside.mkdir()
        marker = outside / "private.tres"
        marker.write_text("outside", encoding="utf-8")
        link = project / ".godot/imported/redirected"
        try:
            if os.name == "nt":
                subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                    check=True,
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            else:
                link.symlink_to(outside, target_is_directory=True)
            for imported_only in [False, True]:
                try:
                    files = collect(project, imported_only=imported_only)
                except RuntimeError as error:
                    assert "escapes project root" in str(error)
                else:
                    assert not any(name.startswith(".godot/imported/redirected/") for name in files)
        finally:
            if os.name == "nt" and link.exists():
                link.rmdir()
            elif link.is_symlink():
                link.unlink()
        assert marker.read_text(encoding="utf-8") == "outside"
    print("Project snapshot contents, directory pruning, change detection, cancellation and redirects passed")


if __name__ == "__main__":
    main()
