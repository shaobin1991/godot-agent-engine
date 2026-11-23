/**************************************************************************/
/*  agent_main_loop.h                                                     */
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

#include "agent_objects.h"
#include "agent_rpc.h"
#include "agent_snapshots.h"
#include "agent_stdio.h"
#include "agent_tasks.h"
#include "agent_tcp_windows.h"
#include "agent_websocket.h"

#include "core/os/main_loop.h"
#include "core/templates/vector.h"
#include "core/variant/dictionary.h"

class AgentMainLoop : public MainLoop, public AgentRPCMethods {
	GDCLASS(AgentMainLoop, MainLoop);

	struct Client {
		Ref<AgentTCPPeer> peer;
		Vector<uint8_t> input;
		Vector<uint8_t> output;
		int output_offset = 0;
		Ref<AgentWebSocket> websocket;
	};

	static constexpr int MAX_CLIENTS = 8;
	static constexpr int MAX_BUFFER = 65536;
	static constexpr int MAX_BATCH = 64;
	static constexpr int LINES_PER_FRAME = 16;
	Ref<AgentTCPServer> server;
	Vector<Client> clients;
	bool finished = false;
	bool shutting_down = false;
	uint64_t shutdown_deadline = 0;
	bool polling_mode = false;
	uint64_t service_iterations = 0;
	uint64_t idle_waits = 0;
	uint64_t wakeups = 0;
	uint64_t task_notifications = 0;
	AgentTasks tasks;
	AgentSnapshots snapshots;
	AgentObjects objects;
	AgentStdio stdio;
	bool stdio_mode = false;
	bool websocket_mode = false;
	Vector<uint8_t> stdio_input;

	Dictionary invoke(const String &p_method, const Variant &p_params) override;
	void handle_line(Client &r_client, const String &p_line);
	bool flush(Client &r_client);
	void wait_for_events();
	void process_stdio();
	void begin_shutdown();
	bool process_websocket(Client &r_client);

protected:
	static void _bind_methods() {}

public:
	void initialize() override;
	bool is_service_loop() const override { return !polling_mode; }
	bool process(double p_delta) override;
	void finalize() override;
};
