def can_build(env, platform):
    env.module_add_dependencies("agent_runtime", ["websocket"])
    return platform in {"windows", "linuxbsd", "macos"}


def configure(env):
    pass
