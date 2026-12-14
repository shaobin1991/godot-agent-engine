"""Prepare a persistent, editable example without overwriting user changes."""

import argparse
import json
from pathlib import Path

from client_example_data import PROJECT, SCENE, SCRIPT
from runtime_projects import ARTIFACTS


def first_prompt(project, chinese=False):
    path = Path(project).as_posix()
    if chinese:
        return f"""使用已连接的 Godot Agent MCP，验证临时示例工程 {path}。
只通过 MCP 操作这个示例，不使用 shell 代替工具调用，不操作其他工程。
1. 在 example.tscn 的根节点下添加名为 AgentMarker 的 Node2D，rotation=0.25，另存为 edited.tscn。
2. 打开 res://edited.tscn，rendering=true，320x180。先调用 describe 查看会话接口，再用 get 的 properties 数组读取 AgentMarker 的 rotation，预期为 0.25。
3. 截图并描述矩形。用 snapshot_create 创建快照，params 传空对象。
4. 按住 move_right，调用 step（steps=3），释放后再调用 step（steps=1）。返回图像并读取根节点 counter，预期为 4。
5. 恢复快照，用新的句柄读取 counter，应为 0；再次截图，与初始图像比较。
6. 关闭会话，汇报实际工具结果。遇到权限或工具错误就报告，不编造成功。
"""
    return f"""Use the connected Godot Agent MCP to validate the disposable project {path}.
Use MCP only for this example; do not substitute shell commands or touch other projects.
1. Add a Node2D named AgentMarker under the root of example.tscn, rotation=0.25; save as edited.tscn.
2. Open res://edited.tscn with rendering=true at 320x180. Call describe, then use get with a properties array to verify AgentMarker.rotation is 0.25.
3. Capture and describe the rectangle. Call snapshot_create with an empty params object.
4. Hold move_right and call step with steps=3. Release it and call step with steps=1. Return an image and check that the root counter is 4.
5. Restore the snapshot, use its fresh handle to read counter: 0, and compare a new capture with the initial image.
6. Close the session and report actual tool results. Report permission/tool failures instead of inventing success.
"""


def prepare(path=None):
    path = Path(path or ARTIFACTS / "client-example").absolute()
    if path.resolve() != path:
        raise ValueError("Example path must not use redirects")
    path.mkdir(parents=True, exist_ok=True)
    marker = path / ".agent-client-example-v1"
    if any(path.iterdir()):
        if not marker.is_file() or marker.is_symlink():
            raise ValueError("Refusing to overwrite an existing unowned directory")
        for name in ("project.godot", "example.tscn", "example.gd"):
            if not (path / name).is_file() or (path / name).resolve() != path / name:
                raise ValueError("Existing example is incomplete or redirected; choose a new directory")
        return path
    marker.write_text("Agent client example v1\n", encoding="utf-8")
    for name, data in {"project.godot": PROJECT, "example.tscn": SCENE, "example.gd": SCRIPT}.items():
        (path / name).write_text(data, encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    print(json.dumps(dict(project=str(prepare(args.output)), scene="res://example.tscn")), flush=True)


if __name__ == "__main__":
    main()
