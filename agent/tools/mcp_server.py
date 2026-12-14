"""Minimal MCP SDK adapter owning one native Godot STDIO child."""

from __future__ import annotations

import argparse
import asyncio
import base64
import functools
import hashlib
import inspect
import itertools
import json
import os
import sys
import threading
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Literal, cast

from engine_jobs import prepare_preview as run_project_job
from host_platform import engine_binary
from job_scheduler import JobScheduler
from mcp.server.fastmcp import FastMCP
from mcp.types import ImageContent, TextContent
from paths import PREVIEW_SCENE, validate_preview
from prepare_project_preview import STAGE, acquire_project
from prepare_project_preview import prepare as prepare_project
from preview_snapshot import status as snapshot_status
from project_visual_client import ProjectVisualClient
from pydantic import StrictBool, StrictFloat, StrictInt
from resource_batch import recover as recover_resources
from resource_batch import resource_path
from resource_batch import transact as transact_resources
from resource_batches import ResourceBatches
from resource_transaction import publish as publish_resource
from scene_sessions import SceneSessions
from stdio_client import StdioClient
from trace_journal import journal
from visual_client import VisualClient

backend: StdioClient | None = None
DIAGNOSTICS = "--diagnostics" in sys.argv[1:]
visual: VisualClient | None = None
project: ProjectVisualClient | None = None
scheduler: JobScheduler | None = None
batches: ResourceBatches | None = None
sessions: SceneSessions | None = None
lock = threading.RLock()
visual_lock = threading.RLock()
project_lock = threading.RLock()
request_ids = itertools.count(1)
bridge_request = ContextVar("bridge_request", default=None)


def rpc(method: str, /, **params: Any) -> dict[str, Any]:
    with lock:
        if backend is None:
            raise RuntimeError("Native service is not initialized")
        request_id = next(request_ids)
        started = time.perf_counter()
        response = backend.call(method, request_id=request_id, params=params)
        journal.emit(
            "native",
            method=method,
            native_request_id=request_id,
            duration_ms=round((time.perf_counter() - started) * 1000, 3),
            error_code=response.get("error", {}).get("code"),
        )
        if "error" in response:
            raise RuntimeError(json.dumps(response["error"]))
        result = response["result"]
        if not isinstance(result, dict):
            raise RuntimeError("Native tool returned a non-object result")
        return result


@asynccontextmanager
async def lifespan(server):
    global backend, visual, project, scheduler, sessions, batches
    backend = StdioClient("mcp-engine") if DIAGNOSTICS else None
    scheduler = JobScheduler()
    batches = ResourceBatches(scheduler)
    sessions = SceneSessions()
    try:
        yield {}
    finally:
        try:
            try:
                try:
                    sessions.close_all()
                finally:
                    sessions = None
                    scheduler.close()
            finally:
                scheduler = None
                batches = None
                if backend is not None and backend.process.poll() is None:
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
                if backend is not None:
                    backend.close()
                backend = None


mcp = FastMCP("Godot Agent Engine", lifespan=lifespan)


def traced_tool(*, diagnostic=False):
    def register(function):
        if diagnostic and not DIAGNOSTICS:
            return function

        @functools.wraps(function)
        async def invoke(*args, **kwargs):
            trace_id = kwargs.pop("trace_id", None)
            with journal.scope(function.__name__, bridge_request.get() or mcp.get_context().request_id, trace_id):
                if inspect.iscoroutinefunction(function):
                    journal.emit("started")
                    result = await function(*args, **kwargs)
                else:

                    def run():
                        journal.emit("started")
                        return function(*args, **kwargs)

                    result = await asyncio.to_thread(run)
                return result

        signature = inspect.signature(function, eval_str=True)
        correlation = inspect.Parameter("trace_id", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=str | None)
        cast(Any, invoke).__signature__ = signature.replace(parameters=[*signature.parameters.values(), correlation])
        return mcp.tool()(invoke)

    return register


@mcp.tool()
def engine_trace_events(cursor: str | None = None, limit: StrictInt = 100) -> dict[str, Any]:
    """Read bounded request/phase/native-call metadata without arguments or resource contents.

    Return next_cursor on the next call. Cursors expire when overwritten and are
    specific to this adapter process; start without a cursor after a restart.
    """
    return cast(dict[str, Any], journal.read(cursor, limit))


@traced_tool()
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
            engine_binary(),
        ),
    )


@traced_tool()
def engine_resource_transaction(
    project_path: str, changes: list[dict[str, Any]], package: StrictBool = False
) -> dict[str, Any]:
    """Import, validate and publish 1..8 trusted resources under a cooperating project lease.

    Each change has resource (res:// .tscn/.tres/.res), content, optional encoding
    (utf8 or base64; .res requires base64), and expected_sha256 (null creates).
    All changes are staged together before validation. Failure rolls back; interrupted
    publication requires engine_resource_recover. Uncoordinated GUI readers/writers
    are outside the multi-file consistency guarantee. Optional PCK includes declared
    dependencies/import payloads and is reloaded independently before publication.
    """
    return cast(
        dict[str, Any],
        transact_resources(project_path, changes, engine_binary(), package),
    )


@traced_tool()
def engine_resource_recover(project_path: str) -> dict[str, Any]:
    """Roll back an interrupted resource set; conflicting external edits fail closed."""
    return cast(dict[str, Any], recover_resources(project_path))


@traced_tool()
def engine_job_submit(
    kind: Literal["project_import", "scene_preview", "resource_transaction", "saved_scene_context"],
    project_path: str,
    changes: list[dict[str, Any]] | None = None,
    package: StrictBool = False,
    scene: str = PREVIEW_SCENE,
    width: StrictInt = 320,
    height: StrictInt = 180,
    after: list[str] | None = None,
    timeout_seconds: StrictInt = 120,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Queue engine work: same-project reads or disjoint resource edits overlap; conflicting jobs queue.

    resource_transaction uses engine_resource_transaction's change format. Import
    and preview use isolated copies; preview returns an image through engine_job_result.
    after lists retained jobs that must complete successfully first. Timeout includes
    queue time. Cancel before publication or receive an explicitly late request.
    Group drafts for one publication round with engine_resource_batch; independent
    resource jobs can repeat full import/validation after an intervening publication.
    saved_scene_context takes context={targets:[{path,properties?}],ancestors?,children?,
    expected_source_sha256?}; reads saved/inherited/instanced values without instantiating
    the target scene. Runtime defaults/layout are not materialized; import/load may run code.
    For multiple scenes use context={scenes:[{scene,targets,ancestors?,children?}],
    expected_source_sha256?}. Up to eight total targets share one snapshot/import/read.
    """
    if scheduler is None:
        raise RuntimeError("Engine job scheduler is not initialized")
    project_path = str(Path(project_path).resolve(strict=True))
    if not (Path(project_path) / "project.godot").is_file():
        raise ValueError("Expected an existing trusted Godot project")
    write_paths = None
    if (kind == "saved_scene_context") != (context is not None):
        raise ValueError("context is required only for saved_scene_context jobs")
    if kind == "resource_transaction":
        if changes is None or not 1 <= len(changes) <= 8:
            raise ValueError("Resource jobs require 1..8 changes")
        write_paths = [os.path.normcase(str(resource_path(Path(project_path), row.get("resource")))) for row in changes]
    else:
        if changes is not None or package:
            raise ValueError("changes and package apply only to resource transactions")

    def function():
        if kind == "resource_transaction":
            return transact_resources(project_path, changes, engine_binary(), package)
        return run_project_job(project_path, scene, width, height, kind == "scene_preview", context)

    return cast(
        dict[str, Any],
        scheduler.submit(
            kind,
            os.path.normcase(project_path),
            function,
            after,
            timeout_seconds,
            access="write" if kind == "resource_transaction" else "read",
            writes=write_paths,
        ),
    )


@traced_tool()
def engine_resource_batch(
    operation: Literal["begin", "stage", "flush", "status", "cancel", "release", "list"],
    batch_id: str | None = None,
    project_path: str | None = None,
    changes: list[dict[str, Any]] | None = None,
    member_id: str | None = None,
    after: list[str] | None = None,
    timeout_seconds: StrictInt = 120,
    package: StrictBool = False,
) -> dict[str, Any]:
    """Collect drafts, then explicitly flush 1..8 resources in one import/validation transaction.

    begin takes project_path and a total deadline; stage takes changes and optional
    member_id. Drafts do not publish or occupy workers. flush seals the batch and
    returns one job_id; use it with engine_job_result and dependent preview after.
    Later edits need a new batch. Cancel applies to the entire sealed batch.
    Release through this tool after dependents finish. Adapter restart loses drafts.
    """
    if batches is None:
        raise RuntimeError("Resource batches are not initialized")
    allowed = {
        "begin": {"project_path", "timeout_seconds"},
        "stage": {"batch_id", "changes", "member_id"},
        "flush": {"batch_id", "after", "package"},
        "status": {"batch_id"},
        "cancel": {"batch_id"},
        "release": {"batch_id"},
        "list": set(),
    }
    supplied = {
        key
        for key, value in dict(
            batch_id=batch_id,
            project_path=project_path,
            changes=changes,
            member_id=member_id,
            after=after,
            timeout_seconds=timeout_seconds if timeout_seconds != 120 else None,
            package=True if package else None,
        ).items()
        if value is not None
    }
    if supplied - allowed[operation]:
        raise ValueError("Arguments do not apply to this batch operation")
    if operation == "begin":
        return cast(dict[str, Any], batches.begin(project_path, timeout_seconds))
    if operation == "list":
        return cast(dict[str, Any], batches.overview())
    if batch_id is None:
        raise ValueError("This operation requires a batch_id")
    if operation == "stage":
        return cast(dict[str, Any], batches.stage(batch_id, changes, member_id))
    if operation == "flush":
        return cast(dict[str, Any], batches.flush(batch_id, after, package))
    return cast(dict[str, Any], getattr(batches, operation)(batch_id))


@traced_tool()
def engine_job_control(
    operation: Literal["list", "status", "cancel", "release"], job_id: str | None = None
) -> dict[str, Any]:
    """Query a job, request cancellation, or release a terminal record after cleanup.

    Cancellation is cooperative during source preparation and terminates owned engine
    process trees during engine work. Publication is a short non-cancellable commit fence.
    """
    if scheduler is None:
        raise RuntimeError("Engine job scheduler is not initialized")
    if operation == "list":
        if job_id is not None:
            raise ValueError("list does not take a job_id")
        return cast(dict[str, Any], scheduler.overview())
    if job_id is None:
        raise ValueError("This operation requires a job_id")
    if operation == "release" and batches is not None and batches.owns(job_id):
        raise RuntimeError("Release this job through engine_resource_batch after its dependents finish")
    return cast(dict[str, Any], getattr(scheduler, operation)(job_id))


@traced_tool()
def engine_job_result(job_id: str) -> list[TextContent | ImageContent]:
    """Read a completed job result, including its actual PNG for a preview job."""
    if scheduler is None:
        raise RuntimeError("Engine job scheduler is not initialized")
    status = scheduler.status(job_id)
    if status["state"] != "completed":
        raise RuntimeError("Job has not completed successfully")
    result = status["result"]
    content: list[TextContent | ImageContent] = [TextContent(type="text", text=json.dumps(result))]
    if "image_path" in result:
        image = Path(result["image_path"])
        png = image.read_bytes()
        if hashlib.sha256(png).hexdigest() != result["image"]["png_sha256"]:
            raise RuntimeError("Job image changed after rendering")
        content.append(ImageContent(type="image", data=base64.b64encode(png).decode(), mimeType="image/png"))
    return content


@traced_tool()
def engine_session_open(
    project_path: str,
    scene: str,
    physics_hz: StrictInt = 60,
    rendering: StrictBool = False,
    width: StrictInt = 320,
    height: StrictInt = 180,
    startup_timeout_seconds: StrictFloat | StrictInt = 30,
    reuse_import: StrictBool = False,
) -> dict[str, Any]:
    """Open a paused real scene in a private trusted-project copy; at most two sessions.

    Project scripts run in an owned engine process. Source files and application saves
    remain separate. Rendering uses the Windows OpenGL backend or a private Linux Xvfb display.
    Close sessions when finished to release their processes, resources and private files.
    Set reuse_import on successive opens to reuse an unchanged project import.
    Leave it off for importers that depend on external inputs or absolute paths.
    Startup readiness waits 0.1..120 seconds (default 30), excluding copy and import.
    """
    if sessions is None:
        raise RuntimeError("Scene sessions are not initialized")
    return cast(
        dict[str, Any],
        sessions.open(
            project_path, scene, physics_hz, rendering, width, height, startup_timeout=startup_timeout_seconds,
            reuse_import=reuse_import,
        ),
    )


@traced_tool()
def engine_session_call(
    session_id: str,
    operation: Literal[
        "status",
        "describe",
        "find",
        "nodes",
        "query",
        "record",
        "get",
        "inspect_layout",
        "context",
        "observe",
        "set",
        "apply",
        "create_node",
        "free_node",
        "reparent",
        "create_resource",
        "load_resource",
        "release_resource",
        "release_handle",
        "pause",
        "resume",
        "step",
        "input",
        "pointer",
        "snapshot_create",
        "snapshot_restore",
        "snapshot_release",
        "export_resource",
        "export_scene",
        "capture",
    ],
    params: dict[str, Any] | None = None,
    timeout_seconds: StrictFloat | StrictInt = 30,
) -> list[TextContent | ImageContent]:
    """Operate on one real scene; describe lists allowlisted classes and limits.

    Handles and snapshots belong to this session; restore invalidates old handles.
    snapshot_restore accepts optional image (region and if_sha256 only). Check image_error after restore.
    step advances 1..600 complete frames at the configured fixed physics delta.
    Mutations, snapshots, export and capture require pause. Capture returns real PNG
    pixels without advancing physics. A timed-out call closes its engine process.
    inspect_layout takes 1..8 Control handles and optional tolerance (0..16 viewport
    units); it reads geometry without rendering, stepping or flushing deferred work.
    record saves a local APNG and returns its final PNG. Supply frames (2..60) and stride (1..60).
    query filters up to 4096 paused nodes by class, group and name_contains. Use limit=0 for one count.
    For 1..16 ordered counts in one scan, pass counts as an array of filter objects instead of pagination.
    context reads explicit targets by path/handle, bounded relatives and typed editable
    properties in the isolated runtime. set/apply accept expected_generation/revision.
    apply rollback_scope defaults to scene; explicit properties restores only the listed
    properties on failure, preserving handles when objects survive. Other setter effects
    are outside that scope; rolled_back=false requires recovery or reopening the session.
    observe orders explicit steps, property/layout samples and optional image in one
    call. Add counts to observe for post-step filter totals. capture/observe image
    options accept if_sha256 to omit identical PNGs, a region or a root Control target.
    pointer accepts x/y and wheel=up/down/left/right with optional factor in (0,10].
    Wheel excludes button/pressed and delivers a press/release pair next frame.
    """
    if sessions is None:
        raise RuntimeError("Scene sessions are not initialized")
    result, png = sessions.get(session_id).call(operation, params, timeout_seconds)
    content: list[TextContent | ImageContent] = [TextContent(type="text", text=json.dumps(result))]
    if png is not None:
        content.append(ImageContent(type="image", data=base64.b64encode(png).decode(), mimeType="image/png"))
    return content


@traced_tool()
def engine_session_control(
    operation: Literal["list", "close", "logs"],
    session_id: str | None = None,
    cursor: str | None = None,
    limit: StrictInt = 100,
) -> dict[str, Any]:
    """List isolated sessions, close an owned process tree, or page bounded diagnostics."""
    if sessions is None:
        raise RuntimeError("Scene sessions are not initialized")
    if operation == "list":
        if session_id is not None or cursor is not None:
            raise ValueError("list does not accept a session or cursor")
        return cast(dict[str, Any], sessions.list())
    if session_id is None:
        raise ValueError("Expected session_id")
    if operation == "close":
        if cursor is not None:
            raise ValueError("close does not accept a cursor")
        return cast(dict[str, Any], sessions.close(session_id))
    session = sessions.get(session_id)
    if session.rpc is None:
        raise RuntimeError("Runtime logs are not available yet; inspect the session phase and import log")
    return cast(dict[str, Any], session.rpc.logs(cursor, limit))


@traced_tool(diagnostic=True)
def engine_version() -> dict[str, Any]:
    """Read the actual Godot engine version through the generated binding."""
    return rpc("godot.engine_version")


@traced_tool(diagnostic=True)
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


@traced_tool(diagnostic=True)
def fixture_state() -> dict[str, Any]:
    """Read the isolated two-node experiment fixture; not an active project."""
    return rpc("experiment.state")


@traced_tool(diagnostic=True)
def fixture_set(value: StrictInt) -> dict[str, Any]:
    """Set fixture metadata, integer -1000000..1000000; no files or active scenes."""
    return rpc("experiment.set", value=value)


@traced_tool(diagnostic=True)
def snapshot_create() -> dict[str, Any]:
    """Pack the isolated fixture; at most eight snapshots per adapter process."""
    return rpc("snapshot.create")


@traced_tool(diagnostic=True)
def snapshot_restore(snapshot_id: str) -> dict[str, Any]:
    """Reconstruct the isolated fixture from one process-local snapshot."""
    return rpc("snapshot.restore", snapshot_id=snapshot_id)


@traced_tool(diagnostic=True)
def snapshot_release(snapshot_id: str) -> dict[str, Any]:
    """Release a snapshot; its ID becomes invalid."""
    return rpc("snapshot.release", snapshot_id=snapshot_id)


@traced_tool(diagnostic=True)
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


@traced_tool(diagnostic=True)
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


@traced_tool()
def project_preview(
    scene: str = PREVIEW_SCENE,
    width: StrictInt = 640,
    height: StrictInt = 360,
) -> list[TextContent | ImageContent]:
    """Render a .tscn from the configured isolated project copy and return PNG.

    Scene processing is disabled after instantiation. Uses a hidden Windows drawable or a private Linux
    Xvfb display and the matching OpenGL editor.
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


@traced_tool()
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


@traced_tool()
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


@traced_tool()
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
    parser = argparse.ArgumentParser(
        description="Complementary project runtime tools; general editing stays with upstream Godot MCP"
    )
    parser.add_argument(
        "--diagnostics",
        action="store_true",
        help="Also expose legacy fixture, detached-object, version and fixed-UI tools",
    )
    parser.parse_args()
    mcp.run(transport="stdio")
