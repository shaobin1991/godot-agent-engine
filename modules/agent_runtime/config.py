def can_build(env, platform):
    env.module_add_dependencies("agent_runtime", ["websocket"])
    return platform == "windows"


def configure(env):
    pass
