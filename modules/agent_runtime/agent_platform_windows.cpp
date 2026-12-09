/**************************************************************************/
/*  agent_platform_windows.cpp                                            */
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

#include <windows.h>

namespace AgentPlatform {
const char *loop_driver(bool p_stdio) {
	return p_stdio ? "windows-pipe-events" : "windows-network-events";
}
Event create_event() {
	return CreateEventW(nullptr, TRUE, FALSE, nullptr);
}
void set_event(Event p_event) {
	if (p_event) {
		SetEvent(p_event);
	}
}
void reset_event(Event p_event) {
	if (p_event) {
		ResetEvent(p_event);
	}
}
void close_event(Event p_event) {
	if (p_event) {
		CloseHandle(p_event);
	}
}
WaitHandle event_handle(Event p_event) {
	return { reinterpret_cast<intptr_t>(p_event) };
}
int wait(const Vector<WaitHandle> &p_handles, int64_t p_timeout_ms, bool p_process_messages) {
	Vector<HANDLE> native;
	for (const WaitHandle &handle : p_handles) {
		native.push_back(reinterpret_cast<HANDLE>(handle.value));
	}
	DWORD timeout = p_timeout_ms < 0 ? INFINITE : DWORD(MIN(p_timeout_ms, int64_t(INFINITE - 1)));
	DWORD result = p_process_messages ? MsgWaitForMultipleObjectsEx(native.size(), native.ptr(), timeout, QS_ALLINPUT, MWMO_INPUTAVAILABLE) : WaitForMultipleObjects(native.size(), native.ptr(), FALSE, timeout);
	if (result == WAIT_FAILED) {
		return WAIT_ERROR;
	}
	if (result == WAIT_TIMEOUT) {
		return TIMED_OUT;
	}
	if (p_process_messages && result == WAIT_OBJECT_0 + DWORD(native.size())) {
		MSG message;
		for (int i = 0; i < 64 && PeekMessageW(&message, nullptr, 0, 0, PM_REMOVE); i++) {
			if (message.message == WM_QUIT) {
				return QUIT;
			}
			TranslateMessage(&message);
			DispatchMessageW(&message);
		}
	}
	return int(result - WAIT_OBJECT_0);
}
} //namespace AgentPlatform
