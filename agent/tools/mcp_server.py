"""Minimal MCP SDK adapter owning one native Godot STDIO child."""

from __future__ import annotations

import base64
import json
import threading
from contextlib import asynccontextmanager
from typing import Any, Literal, cast

from mcp.server.fastmcp import FastMCP
from mcp.types import ImageContent, TextContent
from paths import PREVIEW_SCENE, validate_preview
from prepare_project_preview import STAGE, acquire_project
from prepare_project_preview import prepare as prepare_project
from preview_snapshot import status as snapshot_status
from project_visual_client import ProjectVisualClient
from pydantic import StrictBool, StrictInt
from resource_transaction import publish as publish_resource
from runtime_projects import ROOT
from stdio_client import StdioClient
from visual_client import VisualClient

backend: StdioClient | None = None
visual: VisualClient | None = None
project: ProjectVisualClient | None = None
lock = threading.RLock()
visual_lock = threading.RLock()
project_lock = threading.RLock()


def rpc(method: str, /, **params: Any) -> dict[str, Any]:
    with lock:
        if backend is None:
            raise RuntimeError("Native service is not initialized")
        response = backend.call(method, params=params)
        if "error" in response:
            raise RuntimeError(json.dumps(response["error"]))
        result = response["result"]
        if not isinstance(result, dict):
            raise RuntimeError("Native tool returned a non-object result")
        return result


@asynccontextmanager
async def lifespan(server):
    global backend, visual, project
    backend = StdioClient("mcp-engine")
    try:
        yield {}
    finally:
        try:
            if backend.process.poll() is None:
                rpc("server.shutdown")
                backend.process.wait(timeout=5)
        finally:
            try:
                try:
                    if project is not None:
                        project.close()
                        project = None
                finally:
                    if visual is not None:
                        visual.close()
                        visual = None
            finally:
                backend.close()
                backend = None


mcp = FastMCP("Local Godot Experiment", lifespan=lifespan)


@mcp.tool()
def engine_publish_resource(
    project_path: str, resource: str, content: str, expected_sha256: str | None = None
) -> dict[str, Any]:
    """Validate and atomically publish one .tscn/.tres in an explicit trusted project.

    The resource uses a res:// path with an existing parent. Supply its current
    SHA256 to replace it, or null to create a new file. Validation loads/saves/reloads
    an isolated project copy; trusted project/tool code may run. Existing dependencies
    must resolve inside that copy. This does not coordinate with an open GUI editor.
    """
    return cast(
        dict[str, Any],
        publish_resource(
            project_path,
            resource,
            content,
            expected_sha256,
            ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe",
        ),
    )


@mcp.tool()
def engine_version() -> dict[str, Any]:
    """Read the actual Godot engine version through the generated binding."""
    return rpc("godot.engine_version")


@mcp.tool()
def engine_objects(
    operation: Literal["describe", "create", "inspect", "set", "attach", "release"],
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Operate on service-owned detached Node/Node2D objects through the native policy.

    describe lists supported classes/properties. create accepts class and optional name;
    inspect/release accept handle; set accepts handle/property/value; attach accepts
    handle and parent (null detaches). Releasing a parent invalidates its subtree.
    This does not edit an open project, run scripts, or call arbitrary engine methods.
    """
    return rpc("object." + operation, **(params if params is not None else {}))


@mcp.tool()
def fixture_state() -> dict[str, Any]:
    """Read the isolated two-node experiment fixture; not an active project."""
    return rpc("experiment.state")


@mcp.tool()
def fixture_set(value: StrictInt) -> dict[str, Any]:
    """Set fixture metadata, integer -1000000..1000000; no files or active scenes."""
    return rpc("experiment.set", value=value)


@mcp.tool()
def snapshot_create() -> dict[str, Any]:
    """Pack the isolated fixture; at most eight snapshots per adapter process."""
    return rpc("snapshot.create")


@mcp.tool()
def snapshot_restore(snapshot_id: str) -> dict[str, Any]:
    """Reconstruct the isolated fixture from one process-local snapshot."""
    return rpc("snapshot.restore", snapshot_id=snapshot_id)


@mcp.tool()
def snapshot_release(snapshot_id: str) -> dict[str, Any]:
    """Release a snapshot; its ID becomes invalid."""
    return rpc("snapshot.release", snapshot_id=snapshot_id)


@mcp.tool()
def apply_change(value: StrictInt, fail_after_change: StrictBool = False) -> dict[str, Any]:
    """Snapshot, change fixture, optionally simulate failure and roll back, then release.

    A diagnostic workflow only. It serializes adapter tools, not arbitrary engine transactions.
    """
    with lock:
        before = rpc("experiment.state")
        snapshot_id = rpc("snapshot.create")["snapshot_id"]
        error = None
        try:
            rpc("experiment.set", value=value)
            if fail_after_change:
                raise RuntimeError("Requested diagnostic failure after mutation")
        except Exception as failure:
            error = str(failure)
            rpc("snapshot.restore", snapshot_id=snapshot_id)
        finally:
            final = rpc("snapshot.release", snapshot_id=snapshot_id)
        return dict(success=error is None, rolled_back=error is not None, before=before, state=final, error=error)


@mcp.tool()
def ui_preview(title: str = "Agent UI Preview", value: StrictInt = 25) -> list[TextContent | ImageContent]:
    """Modify and render a fixed 480x270 UI, returning metadata and PNG in this response.

    Uses an independent persistent OpenGL worker; not the snapshot fixture or arbitrary scenes.
    """
    global visual
    if len(title) > 40 or "\n" in title or "\r" in title or not 0 <= value <= 100:
        raise ValueError("title must be one line of at most 40 characters; value must be 0..100")
    with visual_lock:
        if visual is None:
            visual = VisualClient()
        try:
            state, png = visual.preview(title, value)
        except Exception:
            visual.close()
            visual = None
            raise
        return [
            TextContent(type="text", text=json.dumps(state, ensure_ascii=False)),
            ImageContent(type="image", mimeType="image/png", data=base64.b64encode(png).decode()),
        ]


@mcp.tool()
def project_preview(
    scene: str = PREVIEW_SCENE,
    width: StrictInt = 640,
    height: StrictInt = 360,
) -> list[TextContent | ImageContent]:
    """Render a .tscn from the configured isolated project copy and return PNG.

    Scene processing is disabled after instantiation. Uses an Agent-hidden Windows
    drawable and the matching full editor; requires a supported graphics driver.
    This runs trusted project initialization code; it is not a sandbox or a simulation step.
    """
    global project
    validate_preview(scene, width, height)
    with project_lock:
        if project is None:
            project = ProjectVisualClient()
        try:
            result, png = project.preview(scene, width, height)
        except Exception:
            project.close()
            project = None
            raise
        return [
            TextContent(type="text", text=json.dumps(result, ensure_ascii=False)),
            ImageContent(type="image", mimeType="image/png", data=base64.b64encode(png).decode()),
        ]


@mcp.tool()
def project_preview_refresh(import_with_editor: StrictBool = True) -> dict[str, Any]:
    """Close the preview worker and publish an imported, smoke-tested project copy.

    Full refresh, not hot reload. Failed copy/import/smoke/publication retains the old snapshot.
    """
    global project
    if not import_with_editor:
        raise ValueError("Reliable MCP refresh requires matching editor import")
    with project_lock:
        if project is not None:
            project.close()
            project = None
        manifest = prepare_project(import_with_editor, verbose=False)
        return dict(
            refreshed=True,
            project_snapshot_sha256=manifest["content_sha256"],
            timings_ms=manifest["timings_ms"],
            preview_status=snapshot_status(STAGE, manifest),
        )


@mcp.tool()
def project_preview_status() -> dict[str, Any]:
    """Report configured source freshness and published snapshot changes without rendering."""
    with project_lock:
        if project is not None:
            return cast(dict[str, Any], snapshot_status(STAGE, project.manifest))
        with acquire_project():
            path = STAGE.parent / "manifest.json"
            if not path.is_file():
                return dict(source_freshness="unprepared", source_changes=[], snapshot_changes=[])
            return cast(dict[str, Any], snapshot_status(STAGE, json.loads(path.read_text(encoding="utf-8"))))


@mcp.tool()
def project_preview_close() -> dict[str, Any]:
    """Close only the owned project preview worker and release its snapshot lease."""
    global project
    with project_lock:
        pid = project.process.pid if project is not None else None
        if project is not None:
            project.close()
            project = None
        return dict(closed=True, process_id=pid)


if __name__ == "__main__":
    mcp.run(transport="stdio")
