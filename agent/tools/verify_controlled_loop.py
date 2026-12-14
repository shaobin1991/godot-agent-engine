"""Verify exact native physics iterations on real 2D/3D bodies and a scripted scene."""

import argparse
import json
import tempfile
import time
from pathlib import Path

from engine_workspace import EngineWorkspace
from owned_process import metrics
from rpc_process import RPCProcess
from runtime_projects import ARTIFACTS, ROOT
from scene_fixture import prepare

CONTROLLER = """extends AgentSceneTree

var world: Node
var action_snapshot = {}


func _agent_ready():
	world = load("res://world.tscn").instantiate()
	root.add_child(world)
	current_scene = world


func state():
	var body2 = world.get_node("World2D/Ball2D")
	var body3 = world.get_node("World3D/Ball3D")
	return {"ticks": world.counter, "delta": world.last_delta, "native": Engine.get_physics_frames(),
		"process": Engine.get_process_frames(), "paused": is_controlled_paused(),
		"node2_y": body2.position.y, "node3_y": body3.position.y,
		"physics2_y": PhysicsServer2D.body_get_state(body2.get_rid(), PhysicsServer2D.BODY_STATE_TRANSFORM).origin.y,
		"physics3_y": PhysicsServer3D.body_get_state(body3.get_rid(), PhysicsServer3D.BODY_STATE_TRANSFORM).origin.y}


func _agent_request(method, params):
	if method == "input_capture":
		action_snapshot = capture_action_state()
		return {"result": {"captured": not action_snapshot.has("error")}}
	if method == "input_invalid":
		var invalid = action_snapshot.duplicate(true)
		invalid.actions.move_right.strength = 2.0
		return {"result": restore_action_state(invalid)}
	if method == "input_restore":
		return {"result": restore_action_state(action_snapshot)}
	if method == "input_matches":
		return {"result": {"matches": capture_action_state() == action_snapshot,
			"ui_released": Input.is_action_just_released("ui_accept")}}
	if method == "state":
		return {"result": state()}
	if method == "step":
		var result = advance_frames(int(params.steps), float(params.delta))
		result.state = state()
		return {"result": result}
	if method == "pause" or method == "resume":
		set_controlled_paused(method == "pause")
		return {"result": state()}
	return {"error": {"code": -32601, "message": "Unknown verification operation"}}
"""


def verify(editor):
    output = ARTIFACTS / "controlled-loop"
    output.mkdir(exist_ok=True)
    reports = []
    for rate in [30, 60, 120]:
        with tempfile.TemporaryDirectory(prefix="source-", dir=output) as directory, EngineWorkspace(editor) as worker:
            project = prepare(Path(directory) / "project", rate)
            (project / "controller.gd").write_text(CONTROLLER, encoding="utf-8")
            client = RPCProcess(
                [
                    str(worker.binary),
                    "--quiet",
                    "--headless",
                    "--path",
                    str(project),
                    "--script",
                    str(project / "controller.gd"),
                    "--fixed-fps",
                    str(rate),
                ],
                output / f"rate-{rate}.log",
                worker.env,
            )

            def call(method, **params):
                result = client.call(method, params)
                assert "error" not in result, result
                return result["result"]

            try:
                first = call("state")
                assert first["native"] == first["process"] == first["ticks"] == 0, first
                assert call("input_capture")["captured"]
                assert "error" in call("input_invalid")
                assert call("input_matches") == dict(matches=True, ui_released=False)
                assert call("input_restore")["restored"]
                assert call("input_matches") == dict(matches=True, ui_released=False)
                before_cpu = metrics(client.process)["root_cpu_seconds"]
                time.sleep(0.2)
                assert call("state") == first
                idle_cpu = metrics(client.process)["root_cpu_seconds"] - before_cpu
                assert idle_cpu < 0.1, "Paused service appears to be spinning"
                checks = []
                for count in [1, 7, rate * 3]:
                    before = call("state")
                    result = call("step", steps=count, delta=1 / rate)
                    assert "error" not in result and result["advanced"] == count, result
                    after = result["state"]
                    assert after["ticks"] - before["ticks"] == count and after["native"] - before["native"] == count
                    assert after["process"] - before["process"] == count
                    assert abs(after["delta"] - 1 / rate) < 1e-8
                    checks.append(result)
                settled = checks[-1]["state"]
                assert abs(settled["physics2_y"] + 5) < 0.8, settled
                assert abs(settled["physics3_y"] - 0.5) < 0.15, settled
                for count, delta in [(0, 1 / rate), (601, 1 / rate), (1, 1 / (rate + 1))]:
                    rejected = call("step", steps=count, delta=delta)
                    assert "error" in rejected and rejected["advanced"] == 0 and rejected["state"] == settled
                call("resume")
                time.sleep(0.15)
                paused = call("pause")
                assert paused["ticks"] > settled["ticks"]
                time.sleep(0.1)
                assert call("state") == paused
                call("server.shutdown")
                assert client.process.wait(timeout=5) == 0
                reports.append(dict(rate=rate, first=first, steps=checks, paused=paused, idle_cpu_seconds=idle_cpu))
            finally:
                client.close()
            assert "ERROR:" not in client.log_path.read_text(encoding="utf-8"), client.logs()
    report = dict(
        status="passed",
        checks=reports,
        scope="Fixed-rate native SceneTree iterations, scripted counters, actual 2D/3D gravity and floor contacts; no general application-state restoration claim",
    )
    (output / "verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--editor", type=Path, default=ROOT.parent / "bin/godot.windows.editor.x86_64.agent_editor.exe")
    verify(parser.parse_args().editor.resolve(strict=True))
