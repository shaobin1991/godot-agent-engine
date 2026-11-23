/**************************************************************************/
/*  agent_bindings.cpp                                                    */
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

#include "agent_bindings.h"

#include "agent_rpc.h"

#include "core/config/engine.h"
#include "core/io/json.h"
#include "core/math/math_funcs.h"
#include "core/object/class_db.h"
#include "core/object/method_bind.h"
#include "core/version.h"

struct AllowedBinding {
	const char *rpc;
	const char *singleton;
	const char *class_name;
	const char *method;
};
struct GeneratedBinding {
	const char *rpc;
	Dictionary (*call)(const Variant &);
};

#include "generated/allowlist.gen.h"
#include "generated/bindings.gen.h"

static Dictionary success(const Variant &p_value) {
	Dictionary response;
	response["result"] = p_value;
	return response;
}

static bool json_safe(const Variant &p_value, Variant &r_value, int p_depth, int &r_budget) {
	if (p_depth > 8 || --r_budget < 0) {
		return false;
	}
	switch (p_value.get_type()) {
		case Variant::NIL:
		case Variant::BOOL:
			r_value = p_value;
			return true;
		case Variant::INT:
			if (int64_t(p_value) < -9007199254740991LL || int64_t(p_value) > 9007199254740991LL) {
				return false;
			}
			r_value = p_value;
			return true;
		case Variant::FLOAT:
			if (!Math::is_finite(double(p_value))) {
				return false;
			}
			r_value = p_value;
			return true;
		case Variant::STRING:
		case Variant::STRING_NAME:
			if (String(p_value).utf8().length() > 4096) {
				return false;
			}
			r_value = String(p_value);
			return true;
		case Variant::DICTIONARY: {
			Dictionary input = p_value;
			Dictionary output;
			for (const Variant *key = input.next(nullptr); key; key = input.next(key)) {
				if (key->get_type() != Variant::STRING && key->get_type() != Variant::STRING_NAME) {
					return false;
				}
				Variant value;
				if (!json_safe(input[*key], value, p_depth + 1, r_budget)) {
					return false;
				}
				output[String(*key)] = value;
			}
			r_value = output;
			return true;
		}
		case Variant::ARRAY: {
			Array input = p_value;
			Array output;
			for (const Variant &item : input) {
				Variant value;
				if (!json_safe(item, value, p_depth + 1, r_budget)) {
					return false;
				}
				output.push_back(value);
			}
			r_value = output;
			return true;
		}
		default:
			return false;
	}
}

Dictionary AgentBindings::metadata() {
	Array methods;
	for (const AllowedBinding &rule : ALLOWED_BINDINGS) {
		const MethodBind *bind = ClassDB::get_method(rule.class_name, rule.method);
		MethodInfo info;
		if (!bind || !ClassDB::get_method_info(rule.class_name, rule.method, &info)) {
			return AgentRPC::method_error(-32603, "Allowlisted method is absent from this ClassDB build.");
		}
		Dictionary item;
		item["rpc"] = rule.rpc;
		item["singleton"] = rule.singleton;
		item["class"] = rule.class_name;
		item["method"] = rule.method;
		item["method_hash"] = int64_t(bind->get_hash());
		item["vararg"] = bind->is_vararg();
		item["static"] = bind->is_static();
		item["return_type"] = Variant::get_type_name(info.return_val.type);
		Array arguments;
		int required = info.arguments.size() - info.default_arguments.size();
		for (int index = 0; index < info.arguments.size(); index++) {
			Dictionary argument;
			argument["name"] = info.arguments[index].name;
			argument["type"] = Variant::get_type_name(info.arguments[index].type);
			if (index >= required) {
				argument["default"] = info.default_arguments[index - required];
			}
			arguments.push_back(argument);
		}
		item["arguments"] = arguments;
		methods.push_back(item);
	}
	Dictionary result;
	result["schema_version"] = 1;
	result["policy_sha256"] = POLICY_SHA256;
	result["engine_version"] = GODOT_VERSION_FULL_CONFIG;
	result["methods"] = methods;
	return success(result);
}

Dictionary AgentBindings::describe() {
	Dictionary result = JSON::parse_string(GENERATED_MANIFEST);
	if (result.get("policy_sha256", "") != Variant(POLICY_SHA256)) {
		return AgentRPC::method_error(-32020, "Generated bindings differ from the compiled policy; regenerate and rebuild.");
	}
	return success(result);
}

Array AgentBindings::method_names() {
	Array names;
	for (const GeneratedBinding &binding : GENERATED_BINDINGS) {
		if (binding.rpc) {
			names.push_back(binding.rpc);
		}
	}
	return names;
}

Dictionary AgentBindings::call(const String &p_name, const Variant &p_params) {
	for (const GeneratedBinding &binding : GENERATED_BINDINGS) {
		if (binding.rpc && p_name == binding.rpc) {
			return binding.call(p_params);
		}
	}
	return AgentRPC::method_error(-32601, "Generated method is not allowlisted.");
}

Dictionary AgentBindings::invoke_checked(const char *p_rpc, const char *p_singleton, const char *p_class, const char *p_method,
		uint32_t p_hash, const AgentBindingArgument *p_arguments, int p_count, const Variant &p_params) {
	bool allowed = false;
	for (const AllowedBinding &rule : ALLOWED_BINDINGS) {
		allowed = allowed || (String(rule.rpc) == p_rpc && String(rule.singleton) == p_singleton && String(rule.class_name) == p_class && String(rule.method) == p_method);
	}
	const MethodBind *bind = ClassDB::get_method(p_class, p_method);
	Object *object = Engine::get_singleton()->get_singleton_object(p_singleton);
	MethodInfo info;
	if (p_count < 0 || p_count > 8 || !allowed || !bind || bind->get_hash() != p_hash || !object || !object->is_class(p_class) ||
			!ClassDB::get_method_info(p_class, p_method, &info) || info.arguments.size() != p_count || bind->is_vararg() || bind->is_static()) {
		return AgentRPC::method_error(-32020, "Binding policy, signature or singleton mismatch; regenerate against this build.");
	}
	int required = p_count - info.default_arguments.size();
	for (int i = 0; i < p_count; i++) {
		const AgentBindingArgument &argument = p_arguments[i];
		bool has_default = i >= required;
		if (info.arguments[i].name != argument.name || info.arguments[i].type != argument.type || bool(argument.default_json) != has_default) {
			return AgentRPC::method_error(-32020, "Binding argument metadata changed; regenerate.");
		}
		if (has_default && JSON::parse_string(argument.default_json) != info.default_arguments[i - required]) {
			return AgentRPC::method_error(-32020, "Binding default value changed; regenerate.");
		}
	}
	if (p_params.get_type() != Variant::DICTIONARY) {
		return AgentRPC::method_error(-32602, "Generated methods require named parameters.");
	}
	Dictionary params = p_params;
	for (const Variant *key = params.next(nullptr); key; key = params.next(key)) {
		bool known = false;
		for (int i = 0; i < p_count; i++) {
			known = known || String(*key) == p_arguments[i].name;
		}
		if (!known) {
			return AgentRPC::method_error(-32602, "Unknown argument.");
		}
	}
	Variant values[8];
	const Variant *pointers[8];
	for (int i = 0; i < p_count; i++) {
		const AgentBindingArgument &argument = p_arguments[i];
		if (!params.has(argument.name) && !argument.default_json) {
			return AgentRPC::method_error(-32602, "Missing required argument.");
		}
		Variant value = params.has(argument.name) ? params[argument.name] : JSON::parse_string(argument.default_json);
		bool valid = false;
		switch (argument.type) {
			case Variant::BOOL:
				valid = value.get_type() == Variant::BOOL;
				break;
			case Variant::INT:
				valid = value.is_num() && Math::is_finite(double(value)) && double(value) >= -9007199254740991.0 && double(value) <= 9007199254740991.0 && Math::floor(double(value)) == double(value);
				if (valid) {
					value = int64_t(value);
				}
				break;
			case Variant::FLOAT:
				valid = value.is_num() && Math::is_finite(double(value));
				break;
			case Variant::STRING:
			case Variant::STRING_NAME:
				valid = value.get_type() == Variant::STRING && String(value).utf8().length() <= 4096;
				if (valid && argument.type == Variant::STRING_NAME) {
					value = StringName(String(value));
				}
				break;
			default:
				break;
		}
		if (!valid) {
			return AgentRPC::method_error(-32602, "Argument type or JSON-safe range mismatch.");
		}
		values[i] = value;
		pointers[i] = &values[i];
	}
	Callable::CallError error;
	Variant raw = bind->call(object, pointers, p_count, error);
	Variant result;
	int budget = 1024;
	if (error.error != Callable::CallError::CALL_OK || !json_safe(raw, result, 0, budget)) {
		return AgentRPC::method_error(-32603, "Engine call or JSON return conversion failed.");
	}
	return success(result);
}
