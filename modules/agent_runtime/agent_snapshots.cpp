/**************************************************************************/
/*  agent_snapshots.cpp                                                   */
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

#include "agent_snapshots.h"

#include "agent_rpc.h"

#include "core/math/math_funcs.h"
#include "core/os/thread.h"

void AgentSnapshots::ensure_fixture() {
	if (fixture) {
		return;
	}
	fixture = memnew(Node);
	fixture->set_name("SnapshotFixture");
	Node *marker = memnew(Node);
	marker->set_name("Marker");
	fixture->add_child(marker);
	marker->set_owner(fixture);
	marker->set_meta("value", 0);
}

Dictionary AgentSnapshots::state() const {
	Dictionary value;
	value["root"] = String(fixture->get_name());
	value["child_count"] = fixture->get_child_count();
	value["value"] = fixture->get_child(0)->get_meta("value");
	value["snapshots"] = snapshots.size();
	value["scope"] = "isolated-owned-node-subtree";
	return value;
}

Dictionary AgentSnapshots::call(const String &p_method, const Variant &p_params) {
	if (!Thread::is_main_thread()) {
		return AgentRPC::method_error(-32603, "Snapshot operations require the main thread.");
	}
	if (p_params.get_type() != Variant::DICTIONARY) {
		return AgentRPC::method_error(-32602, "Snapshot fixture requires named parameters.");
	}
	Dictionary params = p_params;
	ensure_fixture();
	Variant result;
	if (p_method == "experiment.state") {
		if (!params.is_empty()) {
			return AgentRPC::method_error(-32602, "experiment.state takes no arguments.");
		}
		result = state();
	} else if (p_method == "experiment.set") {
		Variant value = params.get("value", Variant());
		if (params.size() != 1 || !value.is_num() || !Math::is_finite(double(value)) || Math::floor(double(value)) != double(value) || double(value) < -1000000 || double(value) > 1000000) {
			return AgentRPC::method_error(-32602, "value must be an integer in -1000000..1000000.");
		}
		fixture->get_child(0)->set_meta("value", int64_t(value));
		result = state();
	} else if (p_method == "snapshot.create") {
		if (!params.is_empty()) {
			return AgentRPC::method_error(-32602, "snapshot.create takes no arguments.");
		}
		if (snapshots.size() >= 8) {
			return AgentRPC::method_error(-32030, "Snapshot limit reached; release snapshots first.");
		}
		Ref<PackedScene> packed;
		packed.instantiate();
		if (packed->pack(fixture) != OK) {
			return AgentRPC::method_error(-32603, "PackedScene packing failed.");
		}
		String id = "snapshot-" + itos(next_id++);
		snapshots.insert(id, packed);
		Dictionary created;
		created["snapshot_id"] = id;
		created["state"] = state();
		result = created;
	} else if (p_method == "snapshot.restore" || p_method == "snapshot.release") {
		Variant id = params.get("snapshot_id", Variant());
		if (params.size() != 1 || id.get_type() != Variant::STRING) {
			return AgentRPC::method_error(-32602, "Expected string snapshot_id.");
		}
		Ref<PackedScene> *packed = snapshots.getptr(String(id));
		if (!packed) {
			return AgentRPC::method_error(-32031, "Unknown or released snapshot.");
		}
		if (p_method == "snapshot.restore") {
			Node *replacement = (*packed)->instantiate();
			if (!replacement || replacement->get_child_count() != 1 || !replacement->get_child(0)->has_meta("value")) {
				if (replacement) {
					memdelete(replacement);
				}
				return AgentRPC::method_error(-32603, "Snapshot reconstruction failed; current fixture preserved.");
			}
			Node *old = fixture;
			fixture = replacement;
			memdelete(old);
		} else {
			snapshots.erase(String(id));
		}
		result = state();
	} else {
		return AgentRPC::method_error(-32601, "Unknown snapshot fixture method.");
	}
	Dictionary response;
	response["result"] = result;
	return response;
}

AgentSnapshots::~AgentSnapshots() {
	snapshots.clear();
	if (fixture) {
		memdelete(fixture);
	}
}
