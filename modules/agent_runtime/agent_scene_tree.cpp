/**************************************************************************/
/*  agent_scene_tree.cpp                                                  */
/**************************************************************************/
/*                         This file is part of:                          */
/*                             GODOT ENGINE                               */
/*                        https://godotengine.org                         */
/**************************************************************************/
/* Copyright (c) 2014-present Godot Engine contributors (see AUTHORS.md). */
/* Copyright (c) 2007-2014 Juan Linietsky, Ariel Manzur.                  */
/*                                                                        */
/* Permission is hereby granted, free of charge, to any person obtaining  */
/* a copy of this software and associated documentation files (the        */
/* "Software"), to deal in the Software without restriction, including    */
/* without limitation the rights to use, copy, modify, merge, publish,    */
/* distribute, sublicense, and/or sell copies of the Software, and to     */
/* permit persons to whom the Software is furnished to do so, subject to  */
/* the following conditions:                                              */
/*                                                                        */
/* The above copyright notice and this permission notice shall be         */
/* included in all copies or substantial portions of the Software.        */
/*                                                                        */
/* THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,        */
/* EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF     */
/* MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. */
/* IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY   */
/* CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT,   */
/* TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE      */
/* SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.                 */
/**************************************************************************/

#include "agent_scene_tree.h"

#include "core/config/engine.h"
#include "core/input/input.h"
#include "core/input/input_map.h"
#include "core/io/json.h"
#include "core/math/math_funcs.h"
#include "core/object/class_db.h"
#include "core/object/message_queue.h"
#include "core/os/os.h"
#include "main/main.h"

namespace {
Dictionary action_error(const String &p_message) {
	Dictionary result;
	result["error"] = p_message;
	return result;
}

int64_t action_frame_offset(uint64_t p_stamp, uint64_t p_frame) {
	if (p_stamp == p_frame) {
		return 0;
	}
	return p_stamp == p_frame + 1 ? 1 : -1;
}

uint64_t action_frame_rebased(int64_t p_offset, uint64_t p_frame) {
	return p_offset < 0 ? UINT64_MAX : p_frame + uint64_t(p_offset);
}
} // namespace

void AgentSceneTree::_bind_methods() {
	ClassDB::bind_method(D_METHOD("set_controlled_paused", "paused"), &AgentSceneTree::set_controlled_paused);
	ClassDB::bind_method(D_METHOD("is_controlled_paused"), &AgentSceneTree::is_controlled_paused);
	ClassDB::bind_method(D_METHOD("get_fixed_rate"), &AgentSceneTree::get_fixed_rate);
	ClassDB::bind_method(D_METHOD("get_controlled_steps"), &AgentSceneTree::get_controlled_steps);
	ClassDB::bind_method(D_METHOD("get_control_error"), &AgentSceneTree::get_control_error);
	ClassDB::bind_method(D_METHOD("advance_frames", "steps", "delta"), &AgentSceneTree::advance_frames);
	ClassDB::bind_method(D_METHOD("flush_deferred_changes"), &AgentSceneTree::flush_deferred_changes);
	ClassDB::bind_method(D_METHOD("capture_action_state"), &AgentSceneTree::capture_action_state);
	ClassDB::bind_method(D_METHOD("restore_action_state", "state", "validate_only"), &AgentSceneTree::restore_action_state, DEFVAL(false));
	GDVIRTUAL_BIND(_agent_ready);
	GDVIRTUAL_BIND(_agent_request, "method", "params");
	GDVIRTUAL_BIND(_agent_before_step, "delta");
}

void AgentSceneTree::initialize() {
	SceneTree::initialize();
	// Parsed engine flags are absent from OS command-line arguments; validate the actual driver.
	fixed_rate = Main::get_fixed_fps();
	if (fixed_rate < 1 || fixed_rate > 240 || !valid_clock()) {
		print_error("AgentSceneTree requires matching --fixed-fps and project physics tick rates (1..240), with time scale 1.");
		OS::get_singleton()->set_exit_code(1);
		startup_failed = true;
		return;
	}
	if (!GDVIRTUAL_CALL(_agent_ready)) {
		print_error("AgentSceneTree requires a controller script.");
		OS::get_singleton()->set_exit_code(1);
		startup_failed = true;
		return;
	}
	flush_deferred_changes();
	if (!stdio.start()) {
		print_error("AgentSceneTree requires a controller script and valid STDIO pipes.");
		OS::get_singleton()->set_exit_code(1);
		startup_failed = true;
	}
}

bool AgentSceneTree::flush_deferred_changes() {
	if (advancing) {
		return false;
	}
	MessageQueue::get_singleton()->flush();
	flush_transform_notifications();
	return true;
}

Dictionary AgentSceneTree::capture_action_state() const {
	if (!controlled_paused || advancing || stopping) {
		return action_error("Action snapshots require an idle paused session.");
	}
	Input *input_singleton = Input::get_singleton();
	MutexLock lock(input_singleton->_thread_safe_);
	const TypedArray<StringName> names = InputMap::get_singleton()->get_actions();
	if (names.size() > 512) {
		return action_error("Action snapshots support at most 512 InputMap actions.");
	}
	const uint64_t physics = Engine::get_singleton()->get_physics_frames();
	const uint64_t process = Engine::get_singleton()->get_process_frames();
	Dictionary actions;
	for (int index = 0; index < names.size(); index++) {
		const StringName name = names[index];
		const Input::ActionState empty;
		const Input::ActionState *state = input_singleton->action_states.getptr(name);
		if (!state) {
			state = &empty;
		}
		Dictionary row;
		row["pressed"] = state->cache.pressed;
		row["strength"] = state->cache.strength;
		row["raw_strength"] = state->cache.raw_strength;
		row["exact"] = state->exact;
		row["pressed_physics"] = action_frame_offset(state->pressed_physics_frame, physics);
		row["released_physics"] = action_frame_offset(state->released_physics_frame, physics);
		row["pressed_process"] = action_frame_offset(state->pressed_process_frame, process);
		row["released_process"] = action_frame_offset(state->released_process_frame, process);
		actions[name] = row;
	}
	Dictionary result;
	result["actions"] = actions;
	return result;
}

Dictionary AgentSceneTree::restore_action_state(const Dictionary &p_state, bool p_validate_only) {
	if (!controlled_paused || advancing || stopping || p_state.size() != 1 || !p_state.has("actions") || p_state["actions"].get_type() != Variant::DICTIONARY) {
		return action_error("Expected an action snapshot in an idle paused session.");
	}
	const Dictionary actions = p_state["actions"];
	if (actions.size() > 512) {
		return action_error("Action snapshot exceeds 512 actions.");
	}
	Input *input_singleton = Input::get_singleton();
	MutexLock lock(input_singleton->_thread_safe_);
	const uint64_t physics = Engine::get_singleton()->get_physics_frames();
	const uint64_t process = Engine::get_singleton()->get_process_frames();
	HashMap<StringName, Input::ActionState> restored;
	for (const Variant &key : actions.keys()) {
		if ((key.get_type() != Variant::STRING && key.get_type() != Variant::STRING_NAME) || actions[key].get_type() != Variant::DICTIONARY) {
			return action_error("Invalid action snapshot entry.");
		}
		const StringName name = key;
		if (!InputMap::get_singleton()->has_action(name)) {
			return action_error("InputMap changed since the snapshot.");
		}
		const Dictionary row = actions[key];
		if (row.size() != 8 || row.get("pressed", Variant()).get_type() != Variant::BOOL || row.get("exact", Variant()).get_type() != Variant::BOOL) {
			return action_error("Invalid action snapshot flags.");
		}
		for (const char *field : { "strength", "raw_strength" }) {
			const Variant value = row.get(field, Variant());
			if ((value.get_type() != Variant::INT && value.get_type() != Variant::FLOAT) || !Math::is_finite(double(value)) || double(value) < 0 || double(value) > 1) {
				return action_error("Invalid action snapshot strength.");
			}
		}
		for (const char *field : { "pressed_physics", "released_physics", "pressed_process", "released_process" }) {
			const Variant value = row.get(field, Variant());
			if (value.get_type() != Variant::INT || int64_t(value) < -1 || int64_t(value) > 1) {
				return action_error("Invalid action snapshot frame offset.");
			}
		}
		Input::ActionState state;
		state.exact = row["exact"];
		state.api_pressed = row["pressed"];
		state.api_strength = row["strength"];
		state.cache.pressed = row["pressed"];
		state.cache.strength = row["strength"];
		state.cache.raw_strength = row["raw_strength"];
		state.pressed_physics_frame = action_frame_rebased(row["pressed_physics"], physics);
		state.released_physics_frame = action_frame_rebased(row["released_physics"], physics);
		state.pressed_process_frame = action_frame_rebased(row["pressed_process"], process);
		state.released_process_frame = action_frame_rebased(row["released_process"], process);
		restored[name] = state;
	}
	if (!p_validate_only) {
		input_singleton->action_states = restored;
	}
	Dictionary result;
	result["valid"] = true;
	result["restored"] = !p_validate_only;
	return result;
}

bool AgentSceneTree::valid_clock() const {
	return Engine::get_singleton()->get_user_physics_ticks_per_second() == fixed_rate &&
			Engine::get_singleton()->get_effective_time_scale() == 1.0;
}

bool AgentSceneTree::set_controlled_paused(bool p_paused) {
	if (advancing || stopping || fixed_rate < 1) {
		return false;
	}
	controlled_paused = p_paused;
	next_tick_usec = OS::get_singleton()->get_ticks_usec() + 1000000 / fixed_rate;
	return true;
}

void AgentSceneTree::begin_shutdown() {
	if (!stopping) {
		stopping = true;
		controlled_paused = true;
		shutdown_deadline = OS::get_singleton()->get_ticks_msec() + 500;
		stdio.stop_reading();
	}
}

Dictionary AgentSceneTree::invoke(const String &p_method, const Variant &p_params) {
	if (p_params.get_type() != Variant::DICTIONARY) {
		return AgentRPC::method_error(-32602, "Expected named parameters.");
	}
	if (p_method == "server.shutdown") {
		if (!Dictionary(p_params).is_empty()) {
			return AgentRPC::method_error(-32602, "Shutdown takes no parameters.");
		}
		begin_shutdown();
		Dictionary acknowledgment;
		acknowledgment["stopping"] = true;
		Dictionary result;
		result["result"] = acknowledgment;
		return result;
	}
	Dictionary response;
	if (!GDVIRTUAL_CALL(_agent_request, p_method, p_params, response)) {
		return AgentRPC::method_error(-32601, "Runtime controller is unavailable.");
	}
	if (JSON::stringify(response).utf8().length() > 48000) {
		return AgentRPC::method_error(-32010, "Runtime result is too large; request fewer properties or nodes.");
	}
	return response;
}

void AgentSceneTree::process_requests() {
	Vector<uint8_t> received;
	bool eof = false;
	bool failed = false;
	stdio.drain_input(received, eof, failed);
	if (failed || received.size() + input.size() > 65536) {
		OS::get_singleton()->set_exit_code(1);
		input.clear();
		begin_shutdown();
		return;
	}
	input.append_array(received);
	for (int count = 0; count < 16 && !stopping; count++) {
		const int newline = input.find('\n');
		if (newline < 0) {
			break;
		}
		String line;
		if (line.append_utf8(reinterpret_cast<const char *>(input.ptr()), newline) != OK) {
			OS::get_singleton()->set_exit_code(1);
			input.clear();
			begin_shutdown();
			break;
		}
		input = input.slice(newline + 1);
		const String response = AgentRPC::process_line(*this, line);
		if (!response.is_empty() && !stdio.queue_output((response + "\n").to_utf8_buffer())) {
			OS::get_singleton()->set_exit_code(1);
			begin_shutdown();
			break;
		}
	}
	if (eof && input.find('\n') < 0) {
		begin_shutdown();
	}
}

bool AgentSceneTree::advance_one() {
	if (!valid_clock()) {
		control_error = "Project changed the fixed physics rate or effective time scale.";
		controlled_paused = true;
		return false;
	}
	const uint64_t before = Engine::get_singleton()->get_physics_frames();
	advancing = true;
	GDVIRTUAL_CALL(_agent_before_step, 1.0 / fixed_rate);
	if (!valid_clock()) {
		advancing = false;
		control_error = "Input callbacks changed the fixed physics rate or effective time scale.";
		controlled_paused = true;
		return false;
	}
	const bool exit = Main::iteration();
	advancing = false;
	const uint64_t advanced = Engine::get_singleton()->get_physics_frames() - before;
	total_steps += advanced;
	if (advanced != 1) {
		control_error = "Fixed iteration did not advance exactly one physics frame.";
		controlled_paused = true;
		return false;
	}
	if (exit) {
		control_error = "Scene requested exit.";
		begin_shutdown();
		return false;
	}
	return true;
}

Dictionary AgentSceneTree::advance_frames(int p_steps, double p_delta) {
	Dictionary result;
	result["advanced"] = 0;
	if (!controlled_paused || advancing || stopping || fixed_rate < 1 || p_steps < 1 || p_steps > 600 ||
			!Math::is_finite(p_delta) || Math::abs(p_delta - 1.0 / fixed_rate) > 1e-10) {
		result["error"] = "Stepping requires an idle paused session, 1..600 steps and its fixed delta.";
		return result;
	}
	control_error = String();
	const uint64_t before = Engine::get_singleton()->get_physics_frames();
	for (int count = 0; count < p_steps; count++) {
		if (!advance_one()) {
			result["error"] = control_error;
			break;
		}
	}
	result["advanced"] = Engine::get_singleton()->get_physics_frames() - before;
	result["physics_frames"] = Engine::get_singleton()->get_physics_frames();
	result["delta"] = 1.0 / fixed_rate;
	return result;
}

bool AgentSceneTree::process(double p_delta) {
	if (advancing) {
		return SceneTree::process(p_delta);
	}
	if (startup_failed) {
		return true;
	}
	const uint64_t now = OS::get_singleton()->get_ticks_usec();
	int64_t timeout = -1;
	if (stopping) {
		timeout = 10;
	} else if (!controlled_paused) {
		timeout = now >= next_tick_usec ? 0 : int64_t((next_tick_usec - now + 999) / 1000);
	}
	if (input.find('\n') < 0) {
		Vector<AgentPlatform::WaitHandle> events = { stdio.get_event() };
		AgentPlatform::wait(events, timeout, true);
	}
	process_requests();
	if (stopping) {
		return !stdio.has_pending_output() || OS::get_singleton()->get_ticks_msec() >= shutdown_deadline;
	}
	if (!controlled_paused && OS::get_singleton()->get_ticks_usec() >= next_tick_usec) {
		advance_one();
		next_tick_usec = MAX(next_tick_usec + uint64_t(1000000 / fixed_rate), OS::get_singleton()->get_ticks_usec());
	}
	return false;
}

void AgentSceneTree::finalize() {
	stdio.finish();
	SceneTree::finalize();
}
