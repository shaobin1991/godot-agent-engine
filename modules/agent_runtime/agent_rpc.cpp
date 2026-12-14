/**************************************************************************/
/*  agent_rpc.cpp                                                         */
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

#include "agent_rpc.h"

#include "core/io/json.h"

Dictionary AgentRPC::method_error(int p_code, const String &p_message) {
	Dictionary detail;
	detail["code"] = p_code;
	detail["message"] = p_message;
	Dictionary result;
	result["error"] = detail;
	return result;
}

Dictionary AgentRPC::error(int p_code, const String &p_message, const Variant &p_id) {
	Dictionary response = method_error(p_code, p_message);
	response["jsonrpc"] = "2.0";
	response["id"] = p_id;
	return response;
}

Variant AgentRPC::dispatch(AgentRPCMethods &p_methods, const Variant &p_request) {
	if (p_request.get_type() == Variant::ARRAY) {
		Array requests = p_request;
		if (requests.is_empty() || requests.size() > 64) {
			return error(-32600, "Batch must contain 1..64 requests.");
		}
		Array responses;
		for (const Variant &item : requests) {
			Variant response = item.get_type() == Variant::ARRAY ? Variant(error(-32600, "Invalid Request")) : dispatch(p_methods, item);
			if (response.get_type() != Variant::NIL) {
				responses.push_back(response);
			}
		}
		return responses.is_empty() ? Variant() : Variant(responses);
	}
	if (p_request.get_type() != Variant::DICTIONARY) {
		return error(-32600, "Invalid Request");
	}
	Dictionary request = p_request;
	Variant id = request.get("id", Variant());
	Variant version = request.get("jsonrpc", Variant());
	Variant method = request.get("method", Variant());
	if (version.get_type() != Variant::STRING || String(version) != "2.0" || method.get_type() != Variant::STRING ||
			(id.get_type() != Variant::NIL && id.get_type() != Variant::STRING && !id.is_num())) {
		return error(-32600, "Invalid Request");
	}
	Variant params = request.get("params", Dictionary());
	if (params.get_type() != Variant::DICTIONARY && params.get_type() != Variant::ARRAY) {
		return error(-32600, "params must be an object or array.");
	}
	Dictionary response = p_methods.invoke(method, params);
	if (!request.has("id")) {
		return Variant();
	}
	response["jsonrpc"] = "2.0";
	response["id"] = id;
	return response;
}

String AgentRPC::process_line(AgentRPCMethods &p_methods, const String &p_line) {
	JSON parser;
	Variant response = parser.parse(p_line) == OK ? dispatch(p_methods, parser.get_data()) : Variant(error(-32700, "Parse error"));
	return response.get_type() == Variant::NIL ? String() : JSON::stringify(response);
}
