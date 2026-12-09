/**************************************************************************/
/*  agent_platform_posix.cpp                                              */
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

#include "agent_platform.h"

#include "core/os/memory.h"
#include "core/os/mutex.h"
#include "core/os/os.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <unistd.h>

namespace AgentPlatform {
const char *loop_driver(bool p_stdio) {
	return p_stdio ? "posix-pipe-events" : "posix-poll-events";
}
struct Signal {
	int descriptors[2] = { -1, -1 };
	Mutex mutex;
	bool set = false;
};
Event create_event() {
	Signal *signal = memnew(Signal);
	if (pipe(signal->descriptors) != 0) {
		memdelete(signal);
		return nullptr;
	}
	for (int fd : signal->descriptors) {
		if (fcntl(fd, F_SETFD, FD_CLOEXEC) < 0 || fcntl(fd, F_SETFL, O_NONBLOCK) < 0) {
			close(signal->descriptors[0]);
			close(signal->descriptors[1]);
			memdelete(signal);
			return nullptr;
		}
	}
	return signal;
}
void set_event(Event p_event) {
	if (!p_event) {
		return;
	}
	Signal *signal = static_cast<Signal *>(p_event);
	MutexLock lock(signal->mutex);
	if (!signal->set) {
		uint8_t value = 1;
		ssize_t result;
		do {
			result = write(signal->descriptors[1], &value, 1);
		} while (result < 0 && errno == EINTR);
		if (result == 1) {
			signal->set = true;
		}
	}
}
void reset_event(Event p_event) {
	if (!p_event) {
		return;
	}
	Signal *signal = static_cast<Signal *>(p_event);
	MutexLock lock(signal->mutex);
	uint8_t buffer[32];
	while (true) {
		ssize_t result = read(signal->descriptors[0], buffer, sizeof(buffer));
		if (result < 0 && errno == EINTR) {
			continue;
		}
		if (result <= 0) {
			break;
		}
	}
	signal->set = false;
}
void close_event(Event p_event) {
	if (!p_event) {
		return;
	}
	Signal *signal = static_cast<Signal *>(p_event);
	close(signal->descriptors[0]);
	close(signal->descriptors[1]);
	memdelete(signal);
}
WaitHandle event_handle(Event p_event) {
	return { p_event ? static_cast<Signal *>(p_event)->descriptors[0] : -1 };
}
int wait(const Vector<WaitHandle> &p_handles, int64_t p_timeout_ms, bool p_process_messages) {
	Vector<pollfd> native;
	for (const WaitHandle &handle : p_handles) {
		pollfd fd = {};
		fd.fd = int(handle.value);
		fd.events = (handle.readable ? POLLIN : 0) | (handle.writable ? POLLOUT : 0);
		native.push_back(fd);
	}
	const uint64_t deadline = p_timeout_ms < 0 ? 0 : OS::get_singleton()->get_ticks_msec() + p_timeout_ms;
	while (true) {
		int timeout = p_timeout_ms < 0 ? -1 : int(MIN(int64_t(INT32_MAX), MAX(int64_t(0), int64_t(deadline) - int64_t(OS::get_singleton()->get_ticks_msec()))));
		int result = poll(native.ptrw(), native.size(), timeout);
		if (result < 0 && errno == EINTR) {
			continue;
		}
		if (result < 0) {
			return WAIT_ERROR;
		}
		if (result == 0) {
			return TIMED_OUT;
		}
		for (int i = 0; i < native.size(); i++) {
			if (native[i].revents & POLLNVAL) {
				return WAIT_ERROR;
			}
			if (native[i].revents) {
				return i;
			}
		}
	}
}
} //namespace AgentPlatform
