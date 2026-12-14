/**************************************************************************/
/*  agent_tasks.cpp                                                       */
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

#include "agent_tasks.h"

bool AgentTasks::terminal(const String &p_state) {
	return p_state == "succeeded" || p_state == "cancelled" || p_state == "failed";
}

Dictionary AgentTasks::failure(int p_code, const String &p_message) {
	Dictionary error;
	error["code"] = p_code;
	error["message"] = p_message;
	Dictionary response;
	response["error"] = error;
	return response;
}

Dictionary AgentTasks::snapshot_locked(const String &p_id, const Task &p_task) const {
	Dictionary result;
	result["task_id"] = p_id;
	result["operation"] = "diagnostics.delay";
	result["state"] = p_task.state;
	result["duration_ms"] = p_task.duration_ms;
	return result;
}

bool AgentTasks::start() {
	work_event = AgentPlatform::create_event();
	stop_event = AgentPlatform::create_event();
	completion_event = AgentPlatform::create_event();
	if (!work_event || !stop_event || !completion_event) {
		return false;
	}
	worker_exited = false;
	worker.start(worker_entry, this);
	if (!worker.is_started()) {
		worker_exited = true;
		return false;
	}
	return true;
}

void AgentTasks::worker_entry(void *p_self) {
	static_cast<AgentTasks *>(p_self)->run();
}

void AgentTasks::notify_locked() {
	notifications++;
	AgentPlatform::set_event(completion_event);
}

void AgentTasks::run() {
	Thread::set_name("AgentTasks");
	while (true) {
		String id;
		int duration = 0;
		AgentPlatform::Event cancel = nullptr;
		{
			MutexLock lock(mutex);
			if (stopping) {
				break;
			}
			if (!pending.is_empty()) {
				id = pending[0];
				pending.remove_at(0);
				Task &task = records[id];
				task.state = "running";
				duration = task.duration_ms;
				cancel = task.cancel_event;
			} else {
				AgentPlatform::reset_event(work_event);
			}
		}
		if (id.is_empty()) {
			Vector<AgentPlatform::WaitHandle> events = { AgentPlatform::event_handle(stop_event), AgentPlatform::event_handle(work_event) };
			if (AgentPlatform::wait(events) != 1) {
				break;
			}
			continue;
		}
		// Diagnostic workload only. No SceneTree, resource or rendering access here.
		Vector<AgentPlatform::WaitHandle> events = { AgentPlatform::event_handle(stop_event), AgentPlatform::event_handle(cancel) };
		int outcome = AgentPlatform::wait(events, duration);
		{
			MutexLock lock(mutex);
			Task &task = records[id];
			if (task.state == "cancelling" || stopping || outcome == 0 || outcome == 1) {
				task.state = "cancelled";
			} else {
				task.state = outcome == AgentPlatform::TIMED_OUT ? "succeeded" : "failed";
			}
			notify_locked();
		}
	}
	MutexLock lock(mutex);
	worker_exited = true;
	notify_locked();
}

Dictionary AgentTasks::call(const String &p_method, const Variant &p_params) {
	if (p_params.get_type() != Variant::DICTIONARY) {
		return failure(-32602, "Task methods require named parameters.");
	}
	Dictionary params = p_params;
	MutexLock lock(mutex);
	Dictionary result;
	if (p_method == "tasks.submit") {
		Variant duration = params.get("duration_ms", Variant());
		if (params.size() != 2 || params.get("operation", Variant()) != Variant("diagnostics.delay") ||
				!duration.is_num() || double(duration) < 1 || double(duration) > 30000 || double(duration) != int64_t(duration)) {
			return failure(-32602, "Expected operation diagnostics.delay and integer duration_ms in 1..30000.");
		}
		if (stopping) {
			return failure(-32014, "Service is stopping.");
		}
		if (records.size() >= MAX_RECORDS) {
			return failure(-32011, "Task record limit reached; release terminal records.");
		}
		if (pending.size() >= MAX_PENDING) {
			return failure(-32010, "Task queue is full.");
		}
		Task task;
		task.duration_ms = duration;
		task.cancel_event = AgentPlatform::create_event();
		if (!task.cancel_event) {
			return failure(-32603, "Cannot allocate task cancellation event.");
		}
		String id = "task-" + itos(next_id++);
		records.insert(id, task);
		pending.push_back(id);
		AgentPlatform::set_event(work_event);
		result = snapshot_locked(id, task);
	} else if (p_method == "tasks.stats") {
		if (!params.is_empty()) {
			return failure(-32602, "tasks.stats takes no parameters.");
		}
		int active = 0;
		for (const KeyValue<String, Task> &entry : records) {
			if (entry.value.state == "running" || entry.value.state == "cancelling") {
				active++;
			}
		}
		result["pending"] = pending.size();
		result["active"] = active;
		result["records"] = records.size();
		result["max_pending"] = MAX_PENDING;
		result["max_records"] = MAX_RECORDS;
		result["worker_count"] = 1;
		result["stopping"] = stopping;
	} else if (p_method == "tasks.get" || p_method == "tasks.cancel" || p_method == "tasks.release") {
		Variant key = params.get("task_id", Variant());
		if (params.size() != 1 || key.get_type() != Variant::STRING) {
			return failure(-32602, "Expected a string task_id.");
		}
		String id = key;
		Task *task = records.getptr(id);
		if (!task) {
			return failure(-32012, "Unknown task_id.");
		}
		if (p_method == "tasks.release") {
			if (!terminal(task->state)) {
				return failure(-32013, "Only terminal tasks can be released.");
			}
			AgentPlatform::close_event(task->cancel_event);
			records.erase(id);
			result["released"] = true;
		} else {
			if (p_method == "tasks.cancel" && !terminal(task->state)) {
				if (task->state == "queued") {
					pending.erase(id);
					task->state = "cancelled";
					notify_locked();
				} else {
					task->state = "cancelling";
					AgentPlatform::set_event(task->cancel_event);
				}
			}
			result = snapshot_locked(id, *task);
		}
	} else {
		return failure(-32601, "Method not found");
	}
	Dictionary response;
	response["result"] = result;
	return response;
}

void AgentTasks::request_stop() {
	MutexLock lock(mutex);
	stopping = true;
	for (KeyValue<String, Task> &entry : records) {
		if (entry.value.state == "queued") {
			entry.value.state = "cancelled";
			notify_locked();
		} else if (!terminal(entry.value.state)) {
			entry.value.state = "cancelling";
			AgentPlatform::set_event(entry.value.cancel_event);
		}
	}
	pending.clear();
	if (stop_event) {
		AgentPlatform::set_event(stop_event);
	}
}

bool AgentTasks::is_stopped() {
	MutexLock lock(mutex);
	return worker_exited;
}

uint64_t AgentTasks::drain_notifications() {
	MutexLock lock(mutex);
	uint64_t count = notifications;
	notifications = 0;
	AgentPlatform::reset_event(completion_event);
	return count;
}

void AgentTasks::finish() {
	request_stop();
	if (worker.is_started()) {
		worker.wait_to_finish();
	}
}

AgentTasks::~AgentTasks() {
	finish();
	for (const KeyValue<String, Task> &entry : records) {
		AgentPlatform::close_event(entry.value.cancel_event);
	}
	for (AgentPlatform::Event event : { work_event, stop_event, completion_event }) {
		if (event) {
			AgentPlatform::close_event(event);
		}
	}
}
