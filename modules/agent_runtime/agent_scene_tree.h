/**************************************************************************/
/*  agent_scene_tree.h                                                    */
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

#pragma once

#include "agent_rpc.h"
#include "agent_stdio.h"

#include "scene/main/scene_tree.h"

class AgentSceneTree : public SceneTree, public AgentRPCMethods {
	GDCLASS(AgentSceneTree, SceneTree);

	AgentStdio stdio;
	Vector<uint8_t> input;
	bool controlled_paused = true;
	bool advancing = false;
	bool stopping = false;
	bool startup_failed = false;
	int fixed_rate = 0;
	uint64_t total_steps = 0;
	uint64_t next_tick_usec = 0;
	uint64_t shutdown_deadline = 0;
	String control_error;

	Dictionary invoke(const String &p_method, const Variant &p_params) override;
	void process_requests();
	bool advance_one();
	bool valid_clock() const;
	void begin_shutdown();

protected:
	static void _bind_methods();
	GDVIRTUAL0(_agent_ready)
	GDVIRTUAL2R(Dictionary, _agent_request, String, Dictionary)
	GDVIRTUAL1(_agent_before_step, double)

public:
	void initialize() override;
	bool is_service_loop() const override { return !advancing; }
	bool process(double p_delta) override;
	void finalize() override;
	bool set_controlled_paused(bool p_paused);
	bool is_controlled_paused() const { return controlled_paused; }
	int get_fixed_rate() const { return fixed_rate; }
	uint64_t get_controlled_steps() const { return total_steps; }
	String get_control_error() const { return control_error; }
	Dictionary advance_frames(int p_steps, double p_delta);
	bool flush_deferred_changes();
	Dictionary capture_action_state() const;
	Dictionary restore_action_state(const Dictionary &p_state, bool p_validate_only = false);
};
