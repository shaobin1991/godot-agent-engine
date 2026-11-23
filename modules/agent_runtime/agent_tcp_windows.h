/**************************************************************************/
/*  agent_tcp_windows.h                                                   */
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

#include "core/object/ref_counted.h"
#include "core/templates/vector.h"

#include <windows.h>

#include <winsock2.h>

class AgentTCPPeer : public RefCounted {
	SOCKET socket = INVALID_SOCKET;
	WSAEVENT event = WSA_INVALID_EVENT;
	bool close_received = false;
	bool write_blocked = false;

public:
	bool attach(SOCKET p_socket);
	void poll();
	bool is_connected() const { return socket != INVALID_SOCKET; }
	bool is_write_blocked() const { return write_blocked; }
	bool has_remote_close() const { return close_received; }
	WSAEVENT get_event() const { return event; }
	int get_available_bytes();
	Error get_partial_data(uint8_t *p_buffer, int p_bytes, int &r_received);
	Error put_partial_data(const uint8_t *p_buffer, int p_bytes, int &r_sent);
	void disconnect_from_host();
	~AgentTCPPeer();
};

class AgentTCPServer : public RefCounted {
	SOCKET socket = INVALID_SOCKET;
	WSAEVENT event = WSA_INVALID_EVENT;
	bool winsock_started = false;

public:
	Error listen(int p_port);
	void clear_events();
	Ref<AgentTCPPeer> take_connection();
	WSAEVENT get_event() const { return event; }
	void stop();
	~AgentTCPServer();
};
