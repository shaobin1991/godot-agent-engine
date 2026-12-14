# Validate an existing project

English | [简体中文](real-project.zh.md)

Use this workflow to check a trusted game project beyond the generated example. It validates engine integration, not every game rule or production-scale performance. Keep project-specific scripts, assets and dated evidence outside the engine repository.

## Prepare

- Select a complete Godot project, including referenced textures, models, addons and fonts. A transferred script-only folder is not a complete project.
- Record source and import-cache hashes. Do not launch/import the original just to prepare a test; the session manager copies and imports it privately.
- Set `project_path` and the scene when opening a session. Match `physics_hz` to the project's physics tick rate and choose the project's logical viewport dimensions.

## Run and inspect

1. Call `engine_session_open` with `rendering=true`. Use an explicit readiness budget for legitimately slow initialization.
2. Find the scene root, read selected scalar properties and capture the full viewport. Prefer full captures first when the game has nested SubViewports or custom stretching.
3. Use `pointer` press/release events to interact with a real menu button, advancing explicit frames between events. Confirm the game mode or another small state sample changed; do not infer success solely from a changed PNG hash.
4. Advance a known number of frames and collect state plus a second image. Inspect the actual scene, including 3D contents, UI and imported resources.
5. Test a temporary runtime property edit and restoration. For an application whose whole-scene snapshot contains unsupported opaque state, explicitly select `rollback_scope="properties"` for a declared edit; this does not restore the whole game.
6. Close the session and verify source/cache hashes remain unchanged. Publish source edits only through the explicit resource workflow, using a disposable source copy when testing publication.

## Diagnose import failures

Save the import log and compare two independent copies using the matching official Godot version and the packaged editor. If both fail, check missing assets and script compatibility first.

See [scene sessions](sessions.md) and [diagnostics](support.md).
