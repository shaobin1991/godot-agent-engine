/**************************************************************************/
/*  agent_main_loop.cpp                                                   */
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

#include "agent_main_loop.h"

#include "agent_bindings.h"

#include "core/config/engine.h"
#include "core/core_globals.h"
#include "core/io/json.h"
#include "core/os/os.h"
#include "core/version.h"
#include "servers/display/display_server.h"

void AgentMainLoop::initialize() {
	int port = 9876;
	bool port_explicit = false;
	const List<String> args = OS::get_singleton()->get_cmdline_user_args();
	for (const List<String>::Element *arg = args.front(); arg; arg = arg->next()) {
		if (arg->get() == "--help") {
			print_line("AgentMainLoop: --transport tcp|stdio|websocket --port <1..65535> [--polling]. STDIO requires engine --quiet and redirected pipes.");
			finished = true;
			return;
		}
		if (arg->get() == "--polling") {
			polling_mode = true;
			continue;
		}
		if (arg->get() == "--transport" && arg->next()) {
			arg = arg->next();
			if (arg->get() != "tcp" && arg->get() != "stdio" && arg->get() != "websocket") {
				print_error("AgentMainLoop: transport must be tcp, stdio or websocket.");
				OS::get_singleton()->set_exit_code(2);
				finished = true;
				return;
			}
			stdio_mode = arg->get() == "stdio";
			websocket_mode = arg->get() == "websocket";
			continue;
		}
		if (arg->get() != "--port" || !arg->next()) {
			print_error("AgentMainLoop: expected --transport tcp|stdio, --port <1..65535>, --polling or --help.");
			OS::get_singleton()->set_exit_code(2);
			finished = true;
			return;
		}
		arg = arg->next();
		if (!arg->get().is_valid_int() || arg->get().to_int() < 1 || arg->get().to_int() > 65535) {
			print_error("AgentMainLoop: port must be an integer in 1..65535.");
			OS::get_singleton()->set_exit_code(2);
			finished = true;
			return;
		}
		port = arg->get().to_int();
		port_explicit = true;
	}
	if (DisplayServer::get_singleton()->get_name() != "headless") {
		print_error("AgentMainLoop requires --headless; the service loop does not drive graphical frames.");
		OS::get_singleton()->set_exit_code(2);
		finished = true;
		return;
	}
	if (stdio_mode && (port_explicit || polling_mode || CoreGlobals::print_line_enabled)) {
		print_error("AgentMainLoop: STDIO requires --quiet, event mode and no --port.");
		OS::get_singleton()->set_exit_code(2);
		finished = true;
		return;
	}
	if (!stdio_mode) {
		server.instantiate();
	}
	if ((stdio_mode && !stdio.start()) || (!stdio_mode && server->listen(port) != OK)) {
		print_error("AgentMainLoop: cannot start transport (STDIO requires redirected input/output pipes).");
		OS::get_singleton()->set_exit_code(1);
		finished = true;
		return;
	}
	if (!tasks.start()) {
		print_error("AgentMainLoop: cannot start task worker.");
		if (server.is_valid()) {
			server->stop();
		}
		OS::get_singleton()->set_exit_code(1);
		finished = true;
		return;
	}
	if (!stdio_mode) {
		print_line(vformat("AgentMainLoop listening on 127.0.0.1:%d", port));
	}
}

Dictionary AgentMainLoop::invoke(const String &name, const Variant &params) {
	Variant result;
	Dictionary error;
	if (name.begins_with("object.")) {
		return objects.call(name, params);
	} else if (name.begins_with("snapshot.") || name.begins_with("experiment.")) {
		return snapshots.call(name, params);
	} else if (name.begins_with("godot.")) {
		return AgentBindings::call(name, params);
	} else if (name == "api.metadata" || name == "api.describe") {
		if (params.get_type() != Variant::DICTIONARY || !Dictionary(params).is_empty()) {
			return AgentRPC::method_error(-32602, "API introspection takes an empty named parameter object.");
		}
		return name == "api.metadata" ? AgentBindings::metadata() : AgentBindings::describe();
	} else if (name.begins_with("tasks.")) {
		return tasks.call(name, params);
	} else if (name != "engine.info" && name != "engine.capabilities" && name != "server.stats" && name != "server.shutdown") {
		error = AgentRPC::method_error(-32601, "Method not found");
	} else if ((params.get_type() == Variant::DICTIONARY && !Dictionary(params).is_empty()) ||
			(params.get_type() == Variant::ARRAY && !Array(params).is_empty())) {
		error = AgentRPC::method_error(-32602, "This method takes no parameters.");
	} else if (name == "engine.info") {
		Dictionary info;
		info["implementation"] = "native-agent-runtime";
		info["api_version"] = "0.8.0";
		info["godot_version"] = GODOT_VERSION_FULL_CONFIG;
		info["process_id"] = OS::get_singleton()->get_process_id();
		result = info;
	} else if (name == "engine.capabilities") {
		Dictionary capabilities;
		Array methods;
		methods.push_back("engine.info");
		methods.push_back("engine.capabilities");
		methods.push_back("server.stats");
		methods.push_back("server.shutdown");
		methods.push_back("api.metadata");
		methods.push_back("api.describe");
		for (const String &method_name : { String("experiment.state"), String("experiment.set"), String("snapshot.create"), String("snapshot.restore"), String("snapshot.release") }) {
			methods.push_back(method_name);
		}
		methods.append_array(AgentBindings::method_names());
		methods.append_array(AgentObjects::method_names());
		for (const String &method_name : { String("tasks.submit"), String("tasks.get"), String("tasks.cancel"), String("tasks.release"), String("tasks.stats") }) {
			methods.push_back(method_name);
		}
		capabilities["methods"] = methods;
		capabilities["transport"] = stdio_mode ? "stdio-newline-json" : (websocket_mode ? "websocket-text-json" : "tcp-newline-json");
		capabilities["websocket_path"] = websocket_mode ? "/rpc" : "";
		capabilities["execution"] = "main-thread-serial";
		capabilities["background_tasks"] = "single-worker-diagnostics-only";
		capabilities["objects"] = "owned-detached-Node-and-Node2D";
		capabilities["event_driven"] = !polling_mode;
		capabilities["loop_driver"] = polling_mode ? "godot-main-iteration" : (stdio_mode ? "windows-pipe-events" : "windows-network-events");
		capabilities["batch"] = true;
		capabilities["max_batch"] = MAX_BATCH;
		capabilities["max_clients"] = stdio_mode ? 1 : MAX_CLIENTS;
		capabilities["max_buffer_bytes"] = MAX_BUFFER;
		result = capabilities;
	} else if (name == "server.stats") {
		Dictionary stats;
		stats["service_iterations"] = service_iterations;
		stats["wait_calls"] = idle_waits;
		stats["wakeups"] = wakeups;
		stats["task_notifications"] = task_notifications;
		stats["engine_process_frames"] = Engine::get_singleton()->get_process_frames();
		stats["engine_physics_frames"] = Engine::get_singleton()->get_physics_frames();
		result = stats;
	} else {
		Dictionary acknowledgment;
		acknowledgment["stopping"] = true;
		result = acknowledgment;
		begin_shutdown();
	}
	if (!error.is_empty()) {
		return error;
	}
	Dictionary response;
	response["result"] = result;
	return response;
}

void AgentMainLoop::handle_line(Client &r_client, const String &p_line) {
	String response = AgentRPC::process_line(*this, p_line);
	if (response.is_empty()) {
		return;
	}
	CharString bytes = (response + "\n").utf8();
	if (r_client.output.size() + bytes.length() > MAX_BUFFER) {
		r_client.peer->disconnect_from_host();
		return;
	}
	for (int i = 0; i < bytes.length(); i++) {
		r_client.output.push_back(bytes[i]);
	}
}

bool AgentMainLoop::flush(Client &r_client) {
	if (r_client.output_offset < r_client.output.size()) {
		int sent = 0;
		Error error = r_client.peer->put_partial_data(r_client.output.ptr() + r_client.output_offset,
				r_client.output.size() - r_client.output_offset, sent);
		if (error != OK && error != ERR_BUSY) {
			return false;
		}
		r_client.output_offset += sent;
	}
	if (r_client.output_offset == r_client.output.size()) {
		r_client.output.clear();
		r_client.output_offset = 0;
	}
	return true;
}

bool AgentMainLoop::process(double p_delta) {
	if (finished) {
		return true;
	}
	if (!polling_mode) {
		wait_for_events();
		if (finished) {
			return true;
		}
	}
	service_iterations++;
	task_notifications += tasks.drain_notifications();
	if (stdio_mode) {
		process_stdio();
	} else {
		if (!shutting_down) {
			server->clear_events();
		}
		for (int i = 0; i < MAX_CLIENTS && !shutting_down; i++) {
			Ref<AgentTCPPeer> peer = server->take_connection();
			if (peer.is_null()) {
				break;
			}
			if (clients.size() >= MAX_CLIENTS) {
				peer->disconnect_from_host();
			} else {
				Client client;
				client.peer = peer;
				if (websocket_mode) {
					client.websocket = memnew(AgentWebSocket(peer));
				}
				clients.push_back(client);
			}
		}
		for (int i = clients.size() - 1; i >= 0; i--) {
			Client &client = clients.write[i];
			client.peer->poll();
			if (websocket_mode) {
				if (!process_websocket(client)) {
					clients.remove_at(i);
				}
				continue;
			}
			if (!client.peer->is_connected() || !flush(client)) {
				clients.remove_at(i);
				continue;
			}
			int available = client.peer->get_available_bytes();
			if (available > MAX_BUFFER - client.input.size()) {
				client.peer->disconnect_from_host();
				clients.remove_at(i);
				continue;
			}
			if (available > 0) {
				int previous_size = client.input.size();
				client.input.resize(previous_size + available);
				int received = 0;
				if (client.peer->get_partial_data(client.input.ptrw() + previous_size, available, received) != OK) {
					clients.remove_at(i);
					continue;
				}
				client.input.resize(previous_size + received);
			}
			for (int line = 0; line < LINES_PER_FRAME; line++) {
				int newline = client.input.find('\n');
				if (newline < 0) {
					break;
				}
				String text;
				if (text.append_utf8(reinterpret_cast<const char *>(client.input.ptr()), newline) != OK) {
					client.peer->disconnect_from_host();
					break;
				}
				client.input = client.input.slice(newline + 1);
				handle_line(client, text);
				if (!client.peer->is_connected()) {
					break;
				}
			}
			if (!flush(client)) {
				clients.remove_at(i);
			} else if (client.peer->has_remote_close() && client.peer->get_available_bytes() == 0 &&
					client.input.find('\n') < 0 && client.output.is_empty()) {
				client.peer->disconnect_from_host();
				clients.remove_at(i);
			}
		}
	}
	if (shutting_down) {
		bool pending = stdio_mode && stdio.has_pending_output();
		for (const Client &client : clients) {
			pending = pending || (websocket_mode ? !client.websocket->is_closed() : !client.output.is_empty());
		}
		return (!pending && tasks.is_stopped()) || OS::get_singleton()->get_ticks_msec() >= shutdown_deadline;
	}
	return false;
}

void AgentMainLoop::wait_for_events() {
	Vector<HANDLE> events;
	uint64_t now = OS::get_singleton()->get_ticks_msec();
	uint64_t next_deadline = shutting_down ? shutdown_deadline : 0;
	events.push_back(tasks.get_completion_event());
	if (stdio_mode) {
		if (stdio_input.find('\n') >= 0) {
			return;
		}
		events.push_back(stdio.get_event());
	}
	if (!stdio_mode && !shutting_down) {
		events.push_back(server->get_event());
	}
	for (const Client &client : clients) {
		if (websocket_mode) {
			if (client.websocket->needs_poll()) {
				return;
			}
			uint64_t deadline = client.websocket->get_deadline();
			if (deadline && (!next_deadline || deadline < next_deadline)) {
				next_deadline = deadline;
			}
			events.push_back(client.peer->get_event());
			continue;
		}
		// Buffered complete requests and writable output need no new kernel event.
		if (!client.peer->is_connected() || client.input.find('\n') >= 0 ||
				(client.peer->has_remote_close() && client.output.is_empty()) ||
				(!client.output.is_empty() && !client.peer->is_write_blocked())) {
			return;
		}
		events.push_back(client.peer->get_event());
	}
	if (events.is_empty()) {
		return;
	}
	DWORD timeout = INFINITE;
	if (next_deadline) {
		if (now >= next_deadline) {
			return;
		}
		timeout = static_cast<DWORD>(next_deadline - now);
	}
	idle_waits++;
	// Include the Windows message queue: engine initialization may create hidden windows.
	DWORD result = MsgWaitForMultipleObjectsEx(events.size(), events.ptr(), timeout, QS_ALLINPUT, MWMO_INPUTAVAILABLE);
	if (result == WAIT_FAILED) {
		print_error("AgentMainLoop: event wait failed.");
		OS::get_singleton()->set_exit_code(1);
		finished = true;
		return;
	}
	if (result != WAIT_TIMEOUT) {
		wakeups++;
	}
	if (result == WAIT_OBJECT_0 + events.size()) {
		MSG message;
		for (int i = 0; i < 64 && PeekMessageW(&message, nullptr, 0, 0, PM_REMOVE); i++) {
			if (message.message == WM_QUIT) {
				finished = true;
				return;
			}
			TranslateMessage(&message);
			DispatchMessageW(&message);
		}
	}
}

bool AgentMainLoop::process_websocket(Client &r_client) {
	r_client.websocket->poll();
	if (r_client.websocket->is_closed()) {
		return false;
	}
	for (int i = 0; i < LINES_PER_FRAME && r_client.websocket->get_available_messages() > 0; i++) {
		String message;
		if (!r_client.websocket->receive(message)) {
			break;
		}
		String response = AgentRPC::process_line(*this, message);
		if (!response.is_empty() && !r_client.websocket->send(response)) {
			break;
		}
	}
	r_client.websocket->poll();
	if (shutting_down && !r_client.websocket->has_pending_output()) {
		r_client.websocket->close(1001);
	}
	return !r_client.websocket->is_closed();
}

void AgentMainLoop::begin_shutdown() {
	if (!shutting_down) {
		shutting_down = true;
		shutdown_deadline = OS::get_singleton()->get_ticks_msec() + 2000;
		if (server.is_valid()) {
			server->stop();
		}
		stdio.stop_reading();
		tasks.request_stop();
	}
}

void AgentMainLoop::process_stdio() {
	Vector<uint8_t> received;
	bool eof = false;
	bool failed = false;
	stdio.drain_input(received, eof, failed);
	if (failed || received.size() + stdio_input.size() > MAX_BUFFER) {
		if (!shutting_down) {
			print_error("AgentMainLoop: STDIO failed or exceeded its buffer limit.");
		}
		OS::get_singleton()->set_exit_code(1);
		stdio_input.clear();
		begin_shutdown();
		return;
	}
	if (shutting_down) {
		return;
	}
	stdio_input.append_array(received);
	for (int i = 0; i < LINES_PER_FRAME && !shutting_down; i++) {
		int newline = stdio_input.find('\n');
		if (newline < 0) {
			break;
		}
		String line;
		if (line.append_utf8(reinterpret_cast<const char *>(stdio_input.ptr()), newline) != OK) {
			print_error("AgentMainLoop: invalid UTF-8 on STDIO.");
			OS::get_singleton()->set_exit_code(1);
			stdio_input.clear();
			begin_shutdown();
			break;
		}
		stdio_input = stdio_input.slice(newline + 1);
		String response = AgentRPC::process_line(*this, line);
		if (!response.is_empty() && !stdio.queue_output((response + "\n").to_utf8_buffer())) {
			print_error("AgentMainLoop: STDIO output failed or exceeded its buffer limit.");
			OS::get_singleton()->set_exit_code(1);
			stdio_input.clear();
			begin_shutdown();
			break;
		}
	}
	if (eof && stdio_input.find('\n') < 0) {
		stdio_input.clear();
		begin_shutdown();
	}
}

void AgentMainLoop::finalize() {
	tasks.finish();
	objects.clear();
	stdio.finish();
	for (Client &client : clients) {
		client.peer->disconnect_from_host();
	}
	clients.clear();
	if (server.is_valid()) {
		server->stop();
		server.unref();
	}
}
