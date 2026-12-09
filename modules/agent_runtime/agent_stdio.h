/**************************************************************************/
/*  agent_stdio.h                                                         */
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
class AgentStdioBackend {
public:
	virtual bool start() = 0;
	virtual AgentPlatform::WaitHandle get_event() const = 0;
	virtual void drain_input(Vector<uint8_t> &r_bytes, bool &r_eof, bool &r_failed) = 0;
	virtual bool queue_output(const Vector<uint8_t> &p_bytes) = 0;
	virtual bool has_pending_output() = 0;
	virtual void stop_reading() = 0;
	virtual void finish() = 0;
	virtual ~AgentStdioBackend() = default;
};
AgentStdioBackend *create_agent_stdio_backend();
class AgentStdio {
	AgentStdioBackend *backend = nullptr;

public:
	AgentStdio();
	bool start() { return backend->start(); }
	AgentPlatform::WaitHandle get_event() const { return backend->get_event(); }
	void drain_input(Vector<uint8_t> &r_bytes, bool &r_eof, bool &r_failed) { backend->drain_input(r_bytes, r_eof, r_failed); }
	bool queue_output(const Vector<uint8_t> &p_bytes) { return backend->queue_output(p_bytes); }
	bool has_pending_output() { return backend->has_pending_output(); }
	void stop_reading() { backend->stop_reading(); }
	void finish() { backend->finish(); }
	~AgentStdio();
};
