/**************************************************************************/
/*  agent_tcp_windows.cpp                                                 */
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

#include "agent_tcp.h"

#include <windows.h>

#include <winsock2.h>

bool AgentTCPPeer::attach(intptr_t p_socket) {
	socket = p_socket;
	event = WSACreateEvent();
	if (event == WSA_INVALID_EVENT || WSAEventSelect(socket, event, FD_READ | FD_WRITE | FD_CLOSE) == SOCKET_ERROR) {
		disconnect_from_host();
		return false;
	}
	BOOL no_delay = TRUE;
	setsockopt(socket, IPPROTO_TCP, TCP_NODELAY, reinterpret_cast<const char *>(&no_delay), sizeof(no_delay));
	return true;
}

void AgentTCPPeer::poll() {
	if (!is_connected()) {
		return;
	}
	WSANETWORKEVENTS events = {};
	if (WSAEnumNetworkEvents(socket, event, &events) == SOCKET_ERROR) {
		disconnect_from_host();
		return;
	}
	if (events.lNetworkEvents & FD_WRITE) {
		write_blocked = false;
	}
	if (events.lNetworkEvents & FD_CLOSE) {
		close_received = true;
	}
	// The dispatcher must drain its own buffered requests before closing this peer.
}

int AgentTCPPeer::get_available_bytes() {
	u_long available = 0;
	if (!is_connected() || ioctlsocket(socket, FIONREAD, &available) == SOCKET_ERROR) {
		return 0;
	}
	return available > INT32_MAX ? INT32_MAX : static_cast<int>(available);
}

Error AgentTCPPeer::get_partial_data(uint8_t *p_buffer, int p_bytes, int &r_received) {
	r_received = 0;
	int count = recv(socket, reinterpret_cast<char *>(p_buffer), p_bytes, 0);
	if (count > 0) {
		r_received = count;
		return OK;
	}
	if (count == SOCKET_ERROR && WSAGetLastError() == WSAEWOULDBLOCK) {
		return OK;
	}
	disconnect_from_host();
	return FAILED;
}

Error AgentTCPPeer::put_partial_data(const uint8_t *p_buffer, int p_bytes, int &r_sent) {
	r_sent = 0;
	int count = send(socket, reinterpret_cast<const char *>(p_buffer), p_bytes, 0);
	if (count > 0) {
		r_sent = count;
		write_blocked = false;
		return OK;
	}
	if (count == SOCKET_ERROR && WSAGetLastError() == WSAEWOULDBLOCK) {
		write_blocked = true;
		return ERR_BUSY;
	}
	disconnect_from_host();
	return FAILED;
}

void AgentTCPPeer::disconnect_from_host() {
	if (socket != INVALID_SOCKET) {
		closesocket(socket);
		socket = INVALID_SOCKET;
	}
	if (event != WSA_INVALID_EVENT) {
		WSACloseEvent(event);
		event = WSA_INVALID_EVENT;
	}
}

AgentTCPPeer::~AgentTCPPeer() {
	disconnect_from_host();
}

Error AgentTCPServer::listen(int p_port) {
	WSADATA data;
	if (WSAStartup(MAKEWORD(2, 2), &data) != 0) {
		return FAILED;
	}
	network_initialized = true;
	socket = ::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
	event = WSACreateEvent();
	if (socket == INVALID_SOCKET || event == WSA_INVALID_EVENT) {
		stop();
		return FAILED;
	}
	BOOL exclusive = TRUE;
	if (setsockopt(socket, SOL_SOCKET, SO_EXCLUSIVEADDRUSE, reinterpret_cast<const char *>(&exclusive), sizeof(exclusive)) == SOCKET_ERROR) {
		stop();
		return FAILED;
	}
	sockaddr_in address = {};
	address.sin_family = AF_INET;
	address.sin_port = htons(p_port);
	address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
	if (bind(socket, reinterpret_cast<const sockaddr *>(&address), sizeof(address)) == SOCKET_ERROR ||
			::listen(socket, 8) == SOCKET_ERROR || WSAEventSelect(socket, event, FD_ACCEPT | FD_CLOSE) == SOCKET_ERROR) {
		stop();
		return FAILED;
	}
	return OK;
}

void AgentTCPServer::clear_events() {
	if (socket != INVALID_SOCKET) {
		WSANETWORKEVENTS events = {};
		WSAEnumNetworkEvents(socket, event, &events);
	}
}

Ref<AgentTCPPeer> AgentTCPServer::take_connection() {
	SOCKET accepted = accept(socket, nullptr, nullptr);
	if (accepted == INVALID_SOCKET) {
		return Ref<AgentTCPPeer>();
	}
	Ref<AgentTCPPeer> peer;
	peer.instantiate();
	if (!peer->attach(accepted)) {
		return Ref<AgentTCPPeer>();
	}
	return peer;
}

void AgentTCPServer::stop() {
	if (socket != INVALID_SOCKET) {
		closesocket(socket);
		socket = INVALID_SOCKET;
	}
	if (event != WSA_INVALID_EVENT) {
		WSACloseEvent(event);
		event = WSA_INVALID_EVENT;
	}
}

AgentTCPServer::~AgentTCPServer() {
	stop();
	if (network_initialized) {
		WSACleanup();
	}
}

AgentPlatform::WaitHandle AgentTCPPeer::get_event() const {
	return { reinterpret_cast<intptr_t>(event) };
}
AgentPlatform::WaitHandle AgentTCPServer::get_event() const {
	return { reinterpret_cast<intptr_t>(event) };
}
