/**************************************************************************/
/*  agent_websocket.cpp                                                   */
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

#include "agent_websocket.h"

#include "core/crypto/crypto_core.h"
#include "core/io/stream_peer_tcp.h"
#include "core/os/os.h"

// Only the connected stream operations used by WebSocketPeer are supported.
class AgentPeerSocket : public NetSocket {
	Ref<AgentTCPPeer> peer;
	Vector<uint8_t> prefix;
	int prefix_offset = 0;

public:
	AgentPeerSocket(const Ref<AgentTCPPeer> &p_peer, const Vector<uint8_t> &p_prefix) :
			peer(p_peer), prefix(p_prefix) {}
	Error open(Family, Type, IP::Type &) override { return ERR_UNAVAILABLE; }
	void close() override { peer->disconnect_from_host(); }
	Error bind(Address) override { return ERR_UNAVAILABLE; }
	Error listen(int) override { return ERR_UNAVAILABLE; }
	Error connect_to_host(Address) override { return ERR_UNAVAILABLE; }
	Error poll(PollType p_type, int) const override {
		if (!peer->is_connected()) {
			return FAILED;
		}
		if (p_type == POLL_TYPE_IN) {
			return get_available_bytes() > 0 || peer->has_remote_close() ? OK : ERR_BUSY;
		}
		return peer->is_write_blocked() ? ERR_BUSY : OK;
	}
	Error recv(uint8_t *p_buffer, int p_len, int &r_read) override {
		if (prefix_offset < prefix.size()) {
			r_read = MIN(p_len, prefix.size() - prefix_offset);
			memcpy(p_buffer, prefix.ptr() + prefix_offset, r_read);
			prefix_offset += r_read;
			return OK;
		}
		Error error = peer->get_partial_data(p_buffer, p_len, r_read);
		return error == OK && r_read == 0 ? ERR_BUSY : error;
	}
	Error send(const uint8_t *p_buffer, int p_len, int &r_sent) override { return peer->put_partial_data(p_buffer, p_len, r_sent); }
	Error recvfrom(uint8_t *, int, int &, IPAddress &, uint16_t &, bool) override { return ERR_UNAVAILABLE; }
	Error sendto(const uint8_t *, int, int &, IPAddress, uint16_t) override { return ERR_UNAVAILABLE; }
	Ref<NetSocket> accept(Address &) override { return Ref<NetSocket>(); }
	bool is_open() const override { return peer->is_connected(); }
	int get_available_bytes() const override { return prefix.size() - prefix_offset + peer->get_available_bytes(); }
	Error get_socket_address(Address *r_address) const override {
		if (r_address) {
			*r_address = Address(IPAddress("127.0.0.1"), 0);
		}
		return OK;
	}
	Error set_broadcasting_enabled(bool) override { return ERR_UNAVAILABLE; }
	void set_blocking_enabled(bool) override {}
	void set_ipv6_only_enabled(bool) override {}
	void set_tcp_no_delay_enabled(bool) override {} // Already enabled by AgentTCPPeer.
	void set_reuse_address_enabled(bool) override {}
	Error join_multicast_group(const IPAddress &, const String &) override { return ERR_UNAVAILABLE; }
	Error leave_multicast_group(const IPAddress &, const String &) override { return ERR_UNAVAILABLE; }
};

AgentWebSocket::AgentWebSocket(const Ref<AgentTCPPeer> &p_peer) :
		peer(p_peer) {
	deadline = OS::get_singleton()->get_ticks_msec() + 5000;
}

void AgentWebSocket::reject(int p_status) {
	rejection = (vformat("HTTP/1.1 %d Rejected\r\nConnection: close\r\nContent-Length: 0\r\n\r\n", p_status)).to_utf8_buffer();
	deadline = OS::get_singleton()->get_ticks_msec() + 1000;
	closing = true;
}

bool AgentWebSocket::validate_header() {
	String text;
	if (text.append_utf8(reinterpret_cast<const char *>(header.ptr()), header.size()) != OK) {
		reject(400);
		return false;
	}
	Vector<String> lines = text.split("\r\n");
	Vector<String> request = lines[0].split(" ", false);
	if (request.size() != 3 || request[0] != "GET" || request[2] != "HTTP/1.1") {
		reject(400);
		return false;
	}
	if (request[1] != "/rpc") {
		reject(404);
		return false;
	}
	HashMap<String, String> headers;
	for (int i = 1; i < lines.size() && !lines[i].is_empty(); i++) {
		Vector<String> pair = lines[i].split(":", true, 1);
		if (pair.size() != 2 || pair[0].is_empty() || headers.has(pair[0].to_lower())) {
			reject(400);
			return false;
		}
		headers.insert(pair[0].to_lower(), pair[1].strip_edges());
	}
	if (headers.has("origin")) {
		reject(403); // Browser origins are outside this local native-client slice.
		return false;
	}
	bool upgrade = false;
	auto value = [&headers](const String &p_name) -> String {
		const String *entry = headers.getptr(p_name);
		return entry ? *entry : String();
	};
	for (const String &token : value("connection").to_lower().split(",")) {
		upgrade = upgrade || token.strip_edges() == "upgrade";
	}
	String key = value("sec-websocket-key");
	uint8_t decoded[64];
	size_t decoded_size = 0;
	CharString key_bytes = key.utf8();
	if (value("host").is_empty() || value("upgrade").to_lower() != "websocket" || !upgrade ||
			value("sec-websocket-version") != "13" || key.length() != 24 ||
			CryptoCore::b64_decode(decoded, sizeof(decoded), &decoded_size, reinterpret_cast<const uint8_t *>(key_bytes.ptr()), key_bytes.length()) != OK || decoded_size != 16) {
		reject(400);
		return false;
	}
	return true;
}

void AgentWebSocket::poll() {
	if (!peer->is_connected()) {
		return;
	}
	uint64_t now = OS::get_singleton()->get_ticks_msec();
	if (deadline && now >= deadline) {
		peer->disconnect_from_host();
		return;
	}
	if (!rejection.is_empty()) {
		int sent = 0;
		Error error = peer->put_partial_data(rejection.ptr() + rejection_offset, rejection.size() - rejection_offset, sent);
		rejection_offset += sent;
		if ((error != OK && error != ERR_BUSY) || rejection_offset == rejection.size()) {
			peer->disconnect_from_host();
		}
		return;
	}
	if (websocket.is_null()) {
		while (peer->get_available_bytes() > 0) {
			uint8_t byte;
			int read = 0;
			if (peer->get_partial_data(&byte, 1, read) != OK || read == 0) {
				return;
			}
			header.push_back(byte);
			int size = header.size();
			if (size >= 4 && header[size - 4] == '\r' && header[size - 3] == '\n' && header[size - 2] == '\r' && header[size - 1] == '\n') {
				if (!validate_header()) {
					return;
				}
				Ref<NetSocket> adapter = memnew(AgentPeerSocket(peer, header));
				Ref<StreamPeerTCP> stream;
				stream.instantiate();
				stream->accept_socket(adapter, NetSocket::Address(IPAddress("127.0.0.1"), 0));
				websocket = WebSocketPeer::create();
				if (websocket.is_null()) {
					peer->disconnect_from_host();
					return;
				}
				websocket->set_inbound_buffer_size(65536);
				websocket->set_outbound_buffer_size(65536);
				websocket->set_max_queued_packets(64);
				if (websocket->accept_stream(stream) != OK) {
					peer->disconnect_from_host();
					return;
				}
				break;
			}
			if (header.size() >= 4096) {
				reject(431);
				return;
			}
		}
	}
	if (websocket.is_valid()) {
		websocket->poll();
		if (websocket->get_ready_state() == WebSocketPeer::STATE_OPEN && !closing) {
			deadline = 0;
		} else if (websocket->get_ready_state() == WebSocketPeer::STATE_CLOSING && !closing) {
			closing = true;
			deadline = now + 1000;
		} else if (websocket->get_ready_state() == WebSocketPeer::STATE_CLOSED) {
			peer->disconnect_from_host();
		}
	}
	if (peer->has_remote_close() && peer->get_available_bytes() == 0) {
		peer->disconnect_from_host();
	}
}

bool AgentWebSocket::is_closed() const {
	return !peer->is_connected();
}

bool AgentWebSocket::needs_poll() const {
	return is_closed() || get_available_messages() > 0 ||
			(!peer->is_write_blocked() && ((!rejection.is_empty()) || has_pending_output() || (websocket.is_valid() && websocket->get_ready_state() == WebSocketPeer::STATE_CONNECTING)));
}

bool AgentWebSocket::has_pending_output() const {
	return websocket.is_valid() && websocket->get_current_outbound_buffered_amount() > 0;
}

int AgentWebSocket::get_available_messages() const {
	return websocket.is_valid() ? websocket->get_available_packet_count() : 0;
}

bool AgentWebSocket::receive(String &r_message) {
	const uint8_t *bytes = nullptr;
	int size = 0;
	if (websocket->get_packet(&bytes, size) != OK) {
		return false;
	}
	if (!websocket->was_string_packet()) {
		close(1003);
		return false;
	}
	if (r_message.append_utf8(reinterpret_cast<const char *>(bytes), size) != OK) {
		close(1007);
		return false;
	}
	return true;
}

bool AgentWebSocket::send(const String &p_message) {
	CharString bytes = p_message.utf8();
	if (has_pending_output() && websocket->get_current_outbound_buffered_amount() + bytes.length() > 65536) {
		close(1013);
		return false;
	}
	if (websocket->send(reinterpret_cast<const uint8_t *>(bytes.ptr()), bytes.length(), WebSocketPeer::WRITE_MODE_TEXT) != OK) {
		close(1013);
		return false;
	}
	return true;
}

void AgentWebSocket::close(int p_code) {
	if (!closing) {
		closing = true;
		deadline = OS::get_singleton()->get_ticks_msec() + 1000;
		if (websocket.is_valid()) {
			websocket->close(p_code);
		} else {
			peer->disconnect_from_host();
		}
	}
}

AgentWebSocket::~AgentWebSocket() {
	if (websocket.is_valid()) {
		websocket->close(-1);
	}
	peer->disconnect_from_host();
}
