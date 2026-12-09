/**************************************************************************/
/*  agent_stdio_windows.h                                                 */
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

#include "agent_stdio.h"

#include "core/os/mutex.h"
#include "core/os/thread.h"
#include "core/templates/vector.h"

#include <windows.h>

class AgentStdioWindows : public AgentStdioBackend {
	static constexpr int MAX_BUFFER = 65536;
	Mutex mutex;
	Thread reader;
	Thread writer;
	HANDLE input = nullptr;
	HANDLE output = nullptr;
	HANDLE reader_handle = nullptr;
	HANDLE writer_handle = nullptr;
	HANDLE reader_ready = nullptr;
	HANDLE writer_ready = nullptr;
	HANDLE reader_done = nullptr;
	HANDLE writer_done = nullptr;
	HANDLE io_event = nullptr;
	HANDLE output_event = nullptr;
	Vector<uint8_t> incoming;
	Vector<uint8_t> outgoing;
	int outstanding_output = 0;
	bool read_stopping = false;
	bool write_stopping = false;
	bool eof = false;
	bool failed = false;
	static void read_entry(void *p_self);
	static void write_entry(void *p_self);
	void read_loop();
	void write_loop();
	static void cancel_and_join(Thread &p_thread, HANDLE p_native_thread, HANDLE p_done);

public:
	bool start() override;
	AgentPlatform::WaitHandle get_event() const override { return { reinterpret_cast<intptr_t>(io_event) }; }
	void drain_input(Vector<uint8_t> &r_bytes, bool &r_eof, bool &r_failed) override;
	bool queue_output(const Vector<uint8_t> &p_bytes) override;
	bool has_pending_output() override;
	void stop_reading() override;
	void finish() override;
	~AgentStdioWindows() override;
};
