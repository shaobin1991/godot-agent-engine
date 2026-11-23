/**************************************************************************/
/*  agent_websocket.h                                                     */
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

#include "agent_tcp_windows.h"

#include "modules/websocket/websocket_peer.h"

class AgentWebSocket : public RefCounted {
	Ref<AgentTCPPeer> peer;
	Ref<WebSocketPeer> websocket;
	Vector<uint8_t> header;
	Vector<uint8_t> rejection;
	int rejection_offset = 0;
	uint64_t deadline = 0;
	bool closing = false;
	bool validate_header();
	void reject(int p_status);

public:
	explicit AgentWebSocket(const Ref<AgentTCPPeer> &p_peer);
	void poll();
	bool is_closed() const;
	bool needs_poll() const;
	bool has_pending_output() const;
	uint64_t get_deadline() const { return deadline; }
	int get_available_messages() const;
	bool receive(String &r_message);
	bool send(const String &p_message);
	void close(int p_code = 1000);
	~AgentWebSocket();
};
