/**************************************************************************/
/*  agent_tcp_posix.cpp                                                   */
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

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>

static bool configure_socket(int p_fd) {
	int flags = fcntl(p_fd, F_GETFL);
	return flags >= 0 && fcntl(p_fd, F_SETFL, flags | O_NONBLOCK) == 0 && fcntl(p_fd, F_SETFD, FD_CLOEXEC) == 0;
}

bool AgentTCPPeer::attach(intptr_t p_socket) {
	socket = p_socket;
	if (!configure_socket(int(socket))) {
		disconnect_from_host();
		return false;
	}
	int enabled = 1;
	setsockopt(int(socket), IPPROTO_TCP, TCP_NODELAY, &enabled, sizeof(enabled));
#ifdef SO_NOSIGPIPE
	if (setsockopt(int(socket), SOL_SOCKET, SO_NOSIGPIPE, &enabled, sizeof(enabled)) != 0) {
		disconnect_from_host();
		return false;
	}
#endif
	return true;
}

void AgentTCPPeer::poll() {
	if (!is_connected()) {
		return;
	}
	pollfd fd = {};
	fd.fd = int(socket);
	fd.events = POLLIN | (write_blocked ? POLLOUT : 0);
	int outcome = ::poll(&fd, 1, 0);
	if (outcome < 0 && errno == EINTR) {
		return;
	}
	if (outcome < 0 || (fd.revents & (POLLERR | POLLNVAL))) {
		disconnect_from_host();
		return;
	}
	if (fd.revents & POLLOUT) {
		write_blocked = false;
	}
	if (fd.revents & POLLHUP) {
		close_received = true;
	}
	if (fd.revents & POLLIN) {
		uint8_t byte;
		ssize_t count = recv(int(socket), &byte, 1, MSG_PEEK);
		if (count == 0) {
			close_received = true;
		} else if (count < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
			disconnect_from_host();
		}
	}
}

int AgentTCPPeer::get_available_bytes() {
	int available = 0;
	return is_connected() && ioctl(int(socket), FIONREAD, &available) == 0 ? MAX(0, available) : 0;
}

Error AgentTCPPeer::get_partial_data(uint8_t *p_buffer, int p_bytes, int &r_received) {
	r_received = 0;
	ssize_t count = recv(int(socket), p_buffer, p_bytes, 0);
	if (count > 0) {
		r_received = int(count);
		return OK;
	}
	if (count < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) {
		return OK;
	}
	disconnect_from_host();
	return FAILED;
}

Error AgentTCPPeer::put_partial_data(const uint8_t *p_buffer, int p_bytes, int &r_sent) {
	r_sent = 0;
	int flags = 0;
#ifdef MSG_NOSIGNAL
	flags = MSG_NOSIGNAL;
#endif
	ssize_t count = send(int(socket), p_buffer, p_bytes, flags);
	if (count > 0) {
		r_sent = int(count);
		write_blocked = false;
		return OK;
	}
	if (count < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) {
		write_blocked = true;
		return ERR_BUSY;
	}
	disconnect_from_host();
	return FAILED;
}

void AgentTCPPeer::disconnect_from_host() {
	if (socket != -1) {
		close(int(socket));
		socket = -1;
	}
}
AgentTCPPeer::~AgentTCPPeer() {
	disconnect_from_host();
}
AgentPlatform::WaitHandle AgentTCPPeer::get_event() const {
	return { socket, write_blocked };
}

Error AgentTCPServer::listen(int p_port) {
	stop();
	socket = ::socket(AF_INET, SOCK_STREAM, 0);
	if (socket < 0 || !configure_socket(int(socket))) {
		stop();
		return FAILED;
	}
	sockaddr_in address = {};
	address.sin_family = AF_INET;
	address.sin_port = htons(p_port);
	address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
	if (bind(int(socket), reinterpret_cast<sockaddr *>(&address), sizeof(address)) != 0 || ::listen(int(socket), 8) != 0) {
		stop();
		return FAILED;
	}
	return OK;
}
void AgentTCPServer::clear_events() {}
Ref<AgentTCPPeer> AgentTCPServer::take_connection() {
	int accepted = accept(int(socket), nullptr, nullptr);
	if (accepted < 0) {
		return Ref<AgentTCPPeer>();
	}
	Ref<AgentTCPPeer> peer;
	peer.instantiate();
	if (!peer->attach(accepted)) {
		return Ref<AgentTCPPeer>();
	}
	return peer;
}
AgentPlatform::WaitHandle AgentTCPServer::get_event() const {
	return { socket };
}
void AgentTCPServer::stop() {
	if (socket != -1) {
		close(int(socket));
		socket = -1;
	}
}
AgentTCPServer::~AgentTCPServer() {
	stop();
}
