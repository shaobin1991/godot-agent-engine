/**************************************************************************/
/*  agent_tasks.h                                                         */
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

#include "agent_platform.h"

#include "core/os/mutex.h"
#include "core/os/thread.h"
#include "core/string/ustring.h"
#include "core/templates/hash_map.h"
#include "core/templates/vector.h"
#include "core/variant/dictionary.h"
#include "core/variant/variant.h"

class AgentTasks {
	struct Task {
		String state = "queued";
		int duration_ms = 0;
		AgentPlatform::Event cancel_event = nullptr;
	};
	static constexpr int MAX_PENDING = 8;
	static constexpr int MAX_RECORDS = 32;
	Mutex mutex;
	Thread worker;
	HashMap<String, Task> records;
	Vector<String> pending;
	uint64_t next_id = 1;
	uint64_t notifications = 0;
	bool stopping = false;
	bool worker_exited = true;
	AgentPlatform::Event work_event = nullptr;
	AgentPlatform::Event stop_event = nullptr;
	AgentPlatform::Event completion_event = nullptr;

	static void worker_entry(void *p_self);
	void run();
	void notify_locked();
	Dictionary snapshot_locked(const String &p_id, const Task &p_task) const;
	static bool terminal(const String &p_state);
	static Dictionary failure(int p_code, const String &p_message);

public:
	bool start();
	void request_stop();
	void finish();
	bool is_stopped();
	AgentPlatform::WaitHandle get_completion_event() const { return AgentPlatform::event_handle(completion_event); }
	uint64_t drain_notifications();
	Dictionary call(const String &p_method, const Variant &p_params);
	~AgentTasks();
};
