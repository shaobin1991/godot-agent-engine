/**************************************************************************/
/*  agent_stdio_windows.cpp                                               */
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

#include "agent_stdio_windows.h"

bool AgentStdioWindows::start() {
	input = GetStdHandle(STD_INPUT_HANDLE);
	output = GetStdHandle(STD_OUTPUT_HANDLE);
	if (GetFileType(input) != FILE_TYPE_PIPE || GetFileType(output) != FILE_TYPE_PIPE) {
		return false;
	}
	reader_ready = CreateEventW(nullptr, TRUE, FALSE, nullptr);
	writer_ready = CreateEventW(nullptr, TRUE, FALSE, nullptr);
	reader_done = CreateEventW(nullptr, TRUE, FALSE, nullptr);
	writer_done = CreateEventW(nullptr, TRUE, FALSE, nullptr);
	io_event = CreateEventW(nullptr, TRUE, FALSE, nullptr);
	output_event = CreateEventW(nullptr, FALSE, FALSE, nullptr);
	if (!reader_ready || !writer_ready || !reader_done || !writer_done || !io_event || !output_event) {
		return false;
	}
	reader.start(read_entry, this);
	writer.start(write_entry, this);
	if (reader.is_started()) {
		WaitForSingleObject(reader_ready, INFINITE);
	}
	if (writer.is_started()) {
		WaitForSingleObject(writer_ready, INFINITE);
	}
	return reader.is_started() && writer.is_started() && reader_handle && writer_handle;
}

void AgentStdioWindows::read_entry(void *p_self) {
	static_cast<AgentStdioWindows *>(p_self)->read_loop();
}

void AgentStdioWindows::write_entry(void *p_self) {
	static_cast<AgentStdioWindows *>(p_self)->write_loop();
}

void AgentStdioWindows::read_loop() {
	reader_handle = OpenThread(THREAD_TERMINATE, FALSE, GetCurrentThreadId());
	SetEvent(reader_ready);
	if (reader_handle) {
		while (true) {
			{
				MutexLock lock(mutex);
				if (read_stopping) {
					break;
				}
			}
			uint8_t buffer[4096];
			DWORD count = 0;
			BOOL ok = ReadFile(input, buffer, sizeof(buffer), &count, nullptr);
			DWORD read_error = ok ? ERROR_SUCCESS : GetLastError();
			MutexLock lock(mutex);
			if (read_stopping) {
				break;
			}
			if (!ok || count == 0) {
				eof = true;
				failed = !ok && read_error != ERROR_BROKEN_PIPE;
				SetEvent(io_event);
				break;
			}
			if (incoming.size() + count > MAX_BUFFER) {
				failed = true;
				SetEvent(io_event);
				break;
			}
			for (DWORD i = 0; i < count; i++) {
				incoming.push_back(buffer[i]);
			}
			SetEvent(io_event);
		}
	}
	SetEvent(reader_done);
}

void AgentStdioWindows::write_loop() {
	writer_handle = OpenThread(THREAD_TERMINATE, FALSE, GetCurrentThreadId());
	SetEvent(writer_ready);
	if (writer_handle) {
		while (true) {
			WaitForSingleObject(output_event, INFINITE);
			Vector<uint8_t> bytes;
			{
				MutexLock lock(mutex);
				if (write_stopping) {
					break;
				}
				bytes = outgoing;
				outgoing.clear();
			}
			int offset = 0;
			while (offset < bytes.size()) {
				{
					MutexLock lock(mutex);
					if (write_stopping) {
						break;
					}
				}
				DWORD count = 0;
				BOOL ok = WriteFile(output, bytes.ptr() + offset, bytes.size() - offset, &count, nullptr);
				MutexLock lock(mutex);
				if (write_stopping) {
					break;
				}
				if (!ok || count == 0) {
					failed = true;
					SetEvent(io_event);
					SetEvent(writer_done);
					return;
				}
				offset += count;
				outstanding_output -= count;
				SetEvent(io_event);
			}
		}
	}
	SetEvent(writer_done);
}

void AgentStdioWindows::drain_input(Vector<uint8_t> &r_bytes, bool &r_eof, bool &r_failed) {
	MutexLock lock(mutex);
	r_bytes = incoming;
	incoming.clear();
	r_eof = eof;
	r_failed = failed;
	ResetEvent(io_event);
}

bool AgentStdioWindows::queue_output(const Vector<uint8_t> &p_bytes) {
	MutexLock lock(mutex);
	if (failed || outstanding_output + p_bytes.size() > MAX_BUFFER) {
		failed = true;
		SetEvent(io_event);
		return false;
	}
	outgoing.append_array(p_bytes);
	outstanding_output += p_bytes.size();
	SetEvent(output_event);
	return true;
}

bool AgentStdioWindows::has_pending_output() {
	MutexLock lock(mutex);
	return outstanding_output > 0;
}

void AgentStdioWindows::stop_reading() {
	MutexLock lock(mutex);
	read_stopping = true;
	if (reader_handle) {
		CancelSynchronousIo(reader_handle);
	}
}

void AgentStdioWindows::cancel_and_join(Thread &p_thread, HANDLE p_native_thread, HANDLE p_done) {
	if (!p_thread.is_started()) {
		return;
	}
	// A cancellation can race with the interval immediately before ReadFile/WriteFile.
	while (WaitForSingleObject(p_done, 10) == WAIT_TIMEOUT) {
		if (p_native_thread) {
			CancelSynchronousIo(p_native_thread);
		}
	}
	p_thread.wait_to_finish();
}

void AgentStdioWindows::finish() {
	{
		MutexLock lock(mutex);
		read_stopping = true;
		write_stopping = true;
	}
	if (output_event) {
		SetEvent(output_event);
	}
	cancel_and_join(reader, reader_handle, reader_done);
	cancel_and_join(writer, writer_handle, writer_done);
}

AgentStdioWindows::~AgentStdioWindows() {
	finish();
	for (HANDLE event : { reader_handle, writer_handle, reader_ready, writer_ready, reader_done, writer_done, io_event, output_event }) {
		if (event) {
			CloseHandle(event);
		}
	}
}

AgentStdioBackend *create_agent_stdio_backend() {
	return memnew(AgentStdioWindows);
}
