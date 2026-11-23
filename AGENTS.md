# Agent engine development

- The upstream release is declared in `agent/baseline.json`. Check the actual source and build configuration before changing compatibility requirements.
- Native Agent code belongs in `modules/agent_runtime/`; tools, fixtures and documentation belong in `agent/`. Keep changes to upstream engine files small and explain their purpose.
- Never push, delete remote refs or force-push unless the user explicitly requests that remote operation. Fetch, merge, build and local commits do not authorize a push.
- Keep discussions, temporary Git state, naming research, personal background and unadopted plans outside the repository in `../local-notes/`. Keep code, usage, implementation documentation and reproducible verification scripts in the repository. Keep execution reports, screenshots and dated result summaries outside Git.
- Use fixed executable paths under `bin/`. Report antivirus quarantine rather than relocating executables to bypass it.
- Configure preview project paths in ignored `agent/local.json`. Keep application-specific adapters and regressions outside this repository. Import and render trusted projects only in isolated copies; do not modify their source caches or saves.
- Keep project documentation English-first, with a matching `.zh.md` Simplified Chinese translation and language switch links. Update both versions together. Keep commands and technical identifiers consistent across translations.
- Update the README when capabilities change. Keep build instructions in `agent/README.md`, implementation details in `agent/docs/architecture.md`, and checks in `agent/docs/validation.md`. Run the relevant verification scripts after changing source, build options or resources.
- Select stable release tags for upgrades, validate on a short-lived branch, then merge. Do not routinely merge upstream development changes into the stable custom engine.
- Reuse the pinned Coding-Solo/godot-mcp dependency in `agent/mcp/` for general project tools. Keep the native MCP adapter thin and test upstream integration against the matching editor on isolated projects. Keep `node_modules` and local client configuration out of Git.
