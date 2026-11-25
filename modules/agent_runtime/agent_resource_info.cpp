/**************************************************************************/
/*  agent_resource_info.cpp                                               */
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

#include "agent_resource_info.h"

#include "core/io/resource_format_binary.h"
#include "core/io/resource_uid.h"
#include "core/object/class_db.h"
#include "scene/resources/resource_format_text.h"

String AgentResourceInfo::get_file_uid(const String &p_path) {
	ResourceUID::ID uid = ResourceUID::INVALID_ID;
	const String extension = p_path.get_extension().to_lower();
	// Read file metadata through the format loader; runtime UID lookup only consults the editor cache.
	if (extension == "res") {
		Ref<ResourceFormatLoaderBinary> loader;
		loader.instantiate();
		uid = loader->get_resource_uid(p_path);
	} else if (extension == "tscn" || extension == "tres") {
		Ref<ResourceFormatLoaderText> loader;
		loader.instantiate();
		uid = loader->get_resource_uid(p_path);
	}
	return uid == ResourceUID::INVALID_ID ? String() : ResourceUID::get_singleton()->id_to_text(uid);
}

void AgentResourceInfo::_bind_methods() {
	ClassDB::bind_static_method("AgentResourceInfo", D_METHOD("get_file_uid", "path"), &AgentResourceInfo::get_file_uid);
}
