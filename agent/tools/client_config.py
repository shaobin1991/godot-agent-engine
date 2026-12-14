"""Render client-local MCP settings without editing user configuration."""

import json


def codex_config(configuration):
    def encode(value):
        # TOML requires literal non-BMP Unicode rather than JSON surrogate escapes.
        return json.dumps(value, ensure_ascii=False)

    lines = ["# Merge these server tables into Codex config.toml; keep your other settings.", ""]
    for name, server in configuration["mcpServers"].items():
        table = "mcp_servers." + encode(name)
        lines += [f"[{table}]", "command = " + encode(server["command"]),
                  "args = " + encode(server["args"]), "startup_timeout_sec = 60",
                  "tool_timeout_sec = 180", 'default_tools_approval_mode = "prompt"', ""]
        if server.get("env"):
            lines.append(f"[{table}.env]")
            lines += [encode(k) + " = " + encode(v) for k, v in server["env"].items()]
            lines.append("")
    return "\n".join(lines)
