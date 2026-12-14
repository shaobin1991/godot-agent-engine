/**************************************************************************/
/*  agent_objects.cpp                                                     */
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

#include "agent_objects.h"

#include "agent_rpc.h"

#include "core/crypto/crypto_core.h"
#include "core/math/math_funcs.h"
#include "core/os/thread.h"
#include "scene/2d/node_2d.h"

static Dictionary success(const Variant &p_value) {
	Dictionary response;
	response["result"] = p_value;
	return response;
}

static bool valid_name(const Variant &p_value) {
	if (p_value.get_type() != Variant::STRING) {
		return false;
	}
	String name = p_value;
	if (name.is_empty() || name.utf8().length() > 64 || name == "." || name == ".." || name != name.strip_edges() || name != name.validate_node_name()) {
		return false;
	}
	for (int i = 0; i < name.length(); i++) {
		if (name[i] < 32 || name[i] == 127 || name[i] == 0xfffd) {
			return false;
		}
	}
	return true;
}

static bool number(const Variant &p_value) {
	return p_value.is_num() && Math::is_finite(double(p_value)) && Math::abs(double(p_value)) <= 1000000.0;
}

static bool vector2(const Variant &p_value, Vector2 &r_vector) {
	if (p_value.get_type() != Variant::DICTIONARY) {
		return false;
	}
	Dictionary value = p_value;
	if (value.size() != 2 || !number(value.get("x", Variant())) || !number(value.get("y", Variant()))) {
		return false;
	}
	r_vector = Vector2(double(value["x"]), double(value["y"]));
	return true;
}

static Dictionary encode_vector(const Vector2 &p_value) {
	Dictionary value;
	value["x"] = p_value.x;
	value["y"] = p_value.y;
	return value;
}

Array AgentObjects::method_names() {
	Array methods;
	for (const char *name : { "object.describe", "object.create", "object.inspect", "object.set", "object.attach", "object.release" }) {
		methods.push_back(name);
	}
	return methods;
}

Node *AgentObjects::resolve(const String &p_handle) const {
	const ObjectID *id = objects.getptr(p_handle);
	return id ? Object::cast_to<Node>(ObjectDB::get_instance(*id)) : nullptr;
}

String AgentObjects::handle_for(const Node *p_node) const {
	if (p_node) {
		for (const KeyValue<String, ObjectID> &entry : objects) {
			if (entry.value == p_node->get_instance_id()) {
				return entry.key;
			}
		}
	}
	return String();
}

bool AgentObjects::name_available(const Node *p_parent, const Node *p_except, const String &p_name) const {
	if (p_parent) {
		for (int i = 0; i < p_parent->get_child_count(); i++) {
			const Node *child = p_parent->get_child(i);
			if (child != p_except && child->get_name() == p_name) {
				return false;
			}
		}
	}
	return true;
}

Dictionary AgentObjects::inspect(const String &p_handle, const Node *p_node) const {
	Dictionary result;
	result["handle"] = p_handle;
	result["class"] = p_node->get_class();
	result["parent"] = p_node->get_parent() ? Variant(handle_for(p_node->get_parent())) : Variant();
	Array children;
	for (int i = 0; i < p_node->get_child_count(); i++) {
		children.push_back(handle_for(p_node->get_child(i)));
	}
	result["children"] = children;
	Dictionary properties;
	properties["name"] = String(p_node->get_name());
	const Node2D *node = Object::cast_to<Node2D>(p_node);
	if (node) {
		properties["position"] = encode_vector(node->get_position());
		properties["rotation"] = node->get_rotation();
		properties["scale"] = encode_vector(node->get_scale());
		properties["visible"] = node->is_visible();
	}
	result["properties"] = properties;
	return result;
}

Dictionary AgentObjects::call(const String &p_method, const Variant &p_params) {
	Dictionary response = dispatch(p_method, p_params);
	if (response.has("error")) {
		Dictionary error = response["error"];
		Dictionary context;
		context["method"] = p_method;
		if (p_params.get_type() == Variant::DICTIONARY) {
			Dictionary params = p_params;
			for (const char *key : { "handle", "property", "parent" }) {
				Variant value = params.get(key, Variant());
				if (value.get_type() == Variant::STRING && String(value).utf8().length() <= 128) {
					context[key] = value;
				}
			}
		}
		error["data"] = context;
	}
	return response;
}

Dictionary AgentObjects::dispatch(const String &p_method, const Variant &p_params) {
	if (!Thread::is_main_thread()) {
		return AgentRPC::method_error(-32603, "Object operations require the main thread.");
	}
	if (!method_names().has(p_method)) {
		return AgentRPC::method_error(-32601, "Object method is not allowlisted.");
	}
	if (p_params.get_type() != Variant::DICTIONARY) {
		return AgentRPC::method_error(-32602, "Object methods require named parameters.");
	}
	Dictionary params = p_params;
	if (p_method == "object.describe") {
		if (!params.is_empty()) {
			return AgentRPC::method_error(-32602, "object.describe takes no arguments.");
		}
		Dictionary properties;
		properties["name"] = "node-name";
		Dictionary spatial = properties.duplicate();
		spatial["position"] = "vector2";
		spatial["rotation"] = "number-radians";
		spatial["scale"] = "nonzero-vector2";
		spatial["visible"] = "boolean";
		Dictionary classes;
		classes["Node"] = properties;
		classes["Node2D"] = spatial;
		Dictionary policy;
		policy["classes"] = classes;
		policy["methods"] = method_names();
		policy["scope"] = "service-owned-detached-nodes";
		policy["max_objects"] = MAX_OBJECTS;
		policy["live_objects"] = objects.size();
		return success(policy);
	}
	if (p_method == "object.create") {
		Variant type = params.get("class", Variant());
		Variant name = params.get("name", type);
		if (params.size() != (params.has("name") ? 2 : 1) || type.get_type() != Variant::STRING || !valid_name(name)) {
			return AgentRPC::method_error(-32602, "Expected class and optional valid name (1..64 UTF-8 bytes).");
		}
		if (type != Variant("Node") && type != Variant("Node2D")) {
			return AgentRPC::method_error(-32042, "Only Node and Node2D can be created.");
		}
		if (objects.size() >= MAX_OBJECTS) {
			return AgentRPC::method_error(-32041, "Object limit reached; release owned nodes first.");
		}
		if (session.is_empty()) {
			CryptoCore::RandomGenerator random;
			uint8_t bytes[16];
			if (random.init() != OK || random.get_random_bytes(bytes, sizeof(bytes)) != OK) {
				return AgentRPC::method_error(-32603, "Cannot initialize object handle namespace.");
			}
			session = String::hex_encode_buffer(bytes, sizeof(bytes));
		}
		String handle = "object-" + session + "-" + itos(next_id++);
		Node *node = type == Variant("Node2D") ? memnew(Node2D) : memnew(Node);
		node->set_name(String(name));
		objects.insert(handle, node->get_instance_id());
		return success(inspect(handle, node));
	}
	Variant raw_handle = params.get("handle", Variant());
	if (raw_handle.get_type() != Variant::STRING || String(raw_handle).is_empty() || String(raw_handle).utf8().length() > 128) {
		return AgentRPC::method_error(-32602, "Expected a non-empty handle string (at most 128 UTF-8 bytes).");
	}
	String handle = raw_handle;
	int expected = p_method == "object.set" ? 3 : (p_method == "object.attach" ? 2 : 1);
	if (params.size() != expected || (p_method == "object.set" && (!params.has("property") || !params.has("value"))) ||
			(p_method == "object.attach" && !params.has("parent"))) {
		return AgentRPC::method_error(-32602, "Missing or unknown object arguments.");
	}
	Node *node = resolve(handle);
	if (!node) {
		return AgentRPC::method_error(-32040, "Unknown, released or foreign object handle.");
	}
	if (p_method == "object.inspect") {
		return success(inspect(handle, node));
	}
	if (p_method == "object.set") {
		Variant raw_property = params["property"];
		if (raw_property.get_type() != Variant::STRING) {
			return AgentRPC::method_error(-32602, "property must be a string.");
		}
		String property = raw_property;
		Variant value = params["value"];
		Node2D *spatial = Object::cast_to<Node2D>(node);
		Vector2 vector;
		if (property == "name") {
			if (!valid_name(value)) {
				return AgentRPC::method_error(-32602, "Invalid node name.");
			}
			if (!name_available(node->get_parent(), node, value)) {
				return AgentRPC::method_error(-32042, "Sibling name already exists.");
			}
			node->set_name(String(value));
		} else if (spatial && (property == "position" || property == "scale")) {
			if (!vector2(value, vector) || (property == "scale" && (Math::abs(vector.x) < 0.0001 || Math::abs(vector.y) < 0.0001))) {
				return AgentRPC::method_error(-32602, "Expected finite x/y in -1000000..1000000; scale components must have magnitude at least 0.0001.");
			}
			if (property == "position") {
				spatial->set_position(vector);
			} else {
				spatial->set_scale(vector);
			}
		} else if (spatial && property == "rotation") {
			if (!number(value)) {
				return AgentRPC::method_error(-32602, "Expected a finite number in -1000000..1000000 radians.");
			}
			spatial->set_rotation(double(value));
		} else if (spatial && property == "visible") {
			if (value.get_type() != Variant::BOOL) {
				return AgentRPC::method_error(-32602, "visible must be a boolean.");
			}
			spatial->set_visible(bool(value));
		} else {
			return AgentRPC::method_error(-32042, "Property is not allowlisted for this class.");
		}
		return success(inspect(handle, node));
	}
	if (p_method == "object.attach") {
		Variant parent_handle = params["parent"];
		Node *parent = nullptr;
		if (parent_handle.get_type() != Variant::NIL) {
			if (parent_handle.get_type() != Variant::STRING) {
				return AgentRPC::method_error(-32602, "parent must be an owned handle or null to detach.");
			}
			parent = resolve(parent_handle);
			if (!parent) {
				return AgentRPC::method_error(-32040, "Unknown, released or foreign parent handle.");
			}
			if (parent == node || node->is_ancestor_of(parent) || !name_available(parent, node, node->get_name())) {
				return AgentRPC::method_error(-32042, "Attachment would create a cycle or a duplicate sibling name.");
			}
		}
		if (node->get_parent() != parent) {
			if (node->get_parent()) {
				node->get_parent()->remove_child(node);
			}
			if (parent) {
				parent->add_child(node);
			}
		}
		return success(inspect(handle, node));
	}
	Array released;
	for (const KeyValue<String, ObjectID> &entry : objects) {
		Node *candidate = resolve(entry.key);
		if (candidate == node || (candidate && node->is_ancestor_of(candidate))) {
			released.push_back(entry.key);
		}
	}
	for (const Variant &id : released) {
		objects.erase(String(id));
	}
	if (node->get_parent()) {
		node->get_parent()->remove_child(node);
	}
	memdelete(node);
	Dictionary result;
	result["released"] = released;
	result["live_objects"] = objects.size();
	return success(result);
}

void AgentObjects::clear() {
	Vector<Node *> roots;
	for (const KeyValue<String, ObjectID> &entry : objects) {
		Node *node = resolve(entry.key);
		if (node && !node->get_parent()) {
			roots.push_back(node);
		}
	}
	objects.clear();
	for (Node *root : roots) {
		memdelete(root);
	}
}

AgentObjects::~AgentObjects() {
	clear();
}
