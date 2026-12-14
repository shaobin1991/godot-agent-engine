/**************************************************************************/
/*  agent_stdio_posix.cpp                                                 */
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

#include "agent_stdio.h"

#include "core/os/memory.h"
#include "core/os/mutex.h"
#include "core/os/thread.h"

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <sys/stat.h>
#include <unistd.h>

class AgentStdioPosix : public AgentStdioBackend {
	static constexpr int MAX_BUFFER = 65536;
	Mutex mutex;
	Thread reader, writer;
	AgentPlatform::Event input_stop = nullptr;
	AgentPlatform::Event output_stop = nullptr;
	AgentPlatform::Event io_event = nullptr;
	AgentPlatform::Event output_event = nullptr;
	Vector<uint8_t> incoming, outgoing;
	int outstanding_output = 0;
	int input_flags = -1, output_flags = -1;
	bool eof = false, failed = false;
	bool read_stopping = false, write_stopping = false;
	static void read_entry(void *p_self) { static_cast<AgentStdioPosix *>(p_self)->read_loop(); }
	static void write_entry(void *p_self) { static_cast<AgentStdioPosix *>(p_self)->write_loop(); }
	void read_loop() {
		Vector<AgentPlatform::WaitHandle> handles = { AgentPlatform::event_handle(input_stop), { STDIN_FILENO } };
		while (true) {
			int outcome = AgentPlatform::wait(handles);
			if (outcome != 1) {
				if (outcome == AgentPlatform::WAIT_ERROR) {
					MutexLock lock(mutex);
					failed = true;
					AgentPlatform::set_event(io_event);
				}
				break;
			}
			uint8_t buffer[4096];
			ssize_t count = read(STDIN_FILENO, buffer, sizeof(buffer));
			if (count < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) {
				continue;
			}
			MutexLock lock(mutex);
			if (read_stopping) {
				break;
			}
			if (count <= 0) {
				eof = eof || count == 0;
				failed = failed || count < 0;
				AgentPlatform::set_event(io_event);
				break;
			}
			if (incoming.size() + count > MAX_BUFFER) {
				failed = true;
				AgentPlatform::set_event(io_event);
				break;
			}
			int previous = incoming.size();
			incoming.resize(previous + count);
			memcpy(incoming.ptrw() + previous, buffer, count);
			AgentPlatform::set_event(io_event);
		}
	}
	void write_loop() {
		// A closed consumer must become an RPC failure, not terminate the engine via SIGPIPE.
		sigset_t signals;
		sigemptyset(&signals);
		sigaddset(&signals, SIGPIPE);
		pthread_sigmask(SIG_BLOCK, &signals, nullptr);
		while (true) {
			Vector<uint8_t> batch;
			{
				MutexLock lock(mutex);
				if (write_stopping) {
					break;
				}
				batch = outgoing;
				outgoing.clear();
				AgentPlatform::reset_event(output_event);
			}
			if (batch.is_empty()) {
				Vector<AgentPlatform::WaitHandle> ready = { AgentPlatform::event_handle(output_stop), AgentPlatform::event_handle(output_event) };
				if (AgentPlatform::wait(ready) != 1) {
					break;
				}
				continue;
			}
			int offset = 0;
			while (offset < batch.size()) {
				Vector<AgentPlatform::WaitHandle> ready = { AgentPlatform::event_handle(output_stop), { STDOUT_FILENO, true, false } };
				int outcome = AgentPlatform::wait(ready);
				if (outcome != 1) {
					if (outcome == AgentPlatform::WAIT_ERROR) {
						MutexLock lock(mutex);
						failed = true;
						AgentPlatform::set_event(io_event);
					}
					return;
				}
				ssize_t count = write(STDOUT_FILENO, batch.ptr() + offset, batch.size() - offset);
				if (count < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) {
					continue;
				}
				MutexLock lock(mutex);
				if (count <= 0) {
					failed = true;
					AgentPlatform::set_event(io_event);
					return;
				}
				offset += int(count);
				outstanding_output -= int(count);
				AgentPlatform::set_event(io_event);
			}
		}
	}

public:
	bool start() override {
		struct stat input_info = {}, output_info = {};
		if (fstat(STDIN_FILENO, &input_info) != 0 || fstat(STDOUT_FILENO, &output_info) != 0 ||
				(!S_ISFIFO(input_info.st_mode) && !S_ISSOCK(input_info.st_mode)) || (!S_ISFIFO(output_info.st_mode) && !S_ISSOCK(output_info.st_mode))) {
			return false;
		}
		input_stop = AgentPlatform::create_event();
		output_stop = AgentPlatform::create_event();
		io_event = AgentPlatform::create_event();
		output_event = AgentPlatform::create_event();
		if (!input_stop || !output_stop || !io_event || !output_event) {
			return false;
		}
		input_flags = fcntl(STDIN_FILENO, F_GETFL);
		output_flags = fcntl(STDOUT_FILENO, F_GETFL);
		if (input_flags < 0 || output_flags < 0 || fcntl(STDIN_FILENO, F_SETFL, input_flags | O_NONBLOCK) < 0 || fcntl(STDOUT_FILENO, F_SETFL, output_flags | O_NONBLOCK) < 0) {
			return false;
		}
		reader.start(read_entry, this);
		writer.start(write_entry, this);
		return reader.is_started() && writer.is_started();
	}
	AgentPlatform::WaitHandle get_event() const override { return AgentPlatform::event_handle(io_event); }
	void drain_input(Vector<uint8_t> &r_bytes, bool &r_eof, bool &r_failed) override {
		MutexLock lock(mutex);
		r_bytes = incoming;
		incoming.clear();
		r_eof = eof;
		r_failed = failed;
		AgentPlatform::reset_event(io_event);
	}
	bool queue_output(const Vector<uint8_t> &p_bytes) override {
		MutexLock lock(mutex);
		if (failed || outstanding_output + p_bytes.size() > MAX_BUFFER) {
			failed = true;
			AgentPlatform::set_event(io_event);
			return false;
		}
		outgoing.append_array(p_bytes);
		outstanding_output += p_bytes.size();
		AgentPlatform::set_event(output_event);
		return true;
	}
	bool has_pending_output() override {
		MutexLock lock(mutex);
		return outstanding_output > 0;
	}
	void stop_reading() override {
		MutexLock lock(mutex);
		read_stopping = true;
		AgentPlatform::set_event(input_stop);
	}
	void finish() override {
		{
			MutexLock lock(mutex);
			read_stopping = true;
			write_stopping = true;
		}
		AgentPlatform::set_event(input_stop);
		AgentPlatform::set_event(output_stop);
		if (reader.is_started()) {
			reader.wait_to_finish();
		}
		if (writer.is_started()) {
			writer.wait_to_finish();
		}
		if (input_flags >= 0) {
			fcntl(STDIN_FILENO, F_SETFL, input_flags);
			input_flags = -1;
		}
		if (output_flags >= 0) {
			fcntl(STDOUT_FILENO, F_SETFL, output_flags);
			output_flags = -1;
		}
	}
	~AgentStdioPosix() override {
		finish();
		for (AgentPlatform::Event event : { input_stop, output_stop, io_event, output_event }) {
			AgentPlatform::close_event(event);
		}
	}
};
AgentStdioBackend *create_agent_stdio_backend() {
	return memnew(AgentStdioPosix);
}
