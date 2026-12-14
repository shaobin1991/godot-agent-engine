"""Compare shared project operations with a stock editor and the paired server."""

import argparse
import asyncio
import json
import statistics
import subprocess
import tempfile
import time
from contextlib import AsyncExitStack
from pathlib import Path

from companion import sources
from runtime_projects import ARTIFACTS
from verify_external_mcp import EDITOR, PACKAGE
from verify_unified_mcp import connect


async def edit(client, project):
    (project / "project.godot").write_text("config_version=5\n", encoding="utf-8")
    (project / "main.tscn").write_text('[gd_scene format=3]\n[node name="Root" type="Node2D"]\n', encoding="utf-8")
    args = dict(projectPath=str(project), scenePath="main.tscn")
    start = time.perf_counter()
    for method, params in [
        ("add_node", dict(parentNodePath="root", nodeType="Node2D", nodeName="Marker", properties={"rotation": 0.25})),
        ("save_scene", dict(newPath="edited.tscn")),
    ]:
        result = await client.call_tool(method, {**args, **params})
        if result.isError:
            raise RuntimeError(result.content[0].text)
    elapsed = 1000 * (time.perf_counter() - start)
    text = (project / "edited.tscn").read_text(encoding="utf-8")
    assert text.count('name="Marker"') == 1 and "rotation = 0.25" in text
    return elapsed


async def compare(stock, pairs):
    profiles = {"stock": (PACKAGE / "build/index.js", stock), "paired": (sources()["build/index.js"], EDITOR)}
    samples = {name: [] for name in profiles}
    clients, versions = {}, {}
    async with AsyncExitStack() as stack:
        for name, (entry, binary) in profiles.items():
            client, _ = await stack.enter_async_context(connect(entry, extended=name == "paired", editor=binary))
            clients[name] = client
            version = subprocess.check_output([str(binary), "--version"], text=True).strip()
            response = await client.call_tool("get_godot_version", {})
            assert not response.isError and response.content[0].text.strip() == version
            versions[name] = version
        assert versions["stock"].startswith("4.7.2.stable.official.")
        assert versions["paired"].startswith("4.7.2.stable.custom_build.")
        for index in range(pairs + 1):
            order = list(clients) if index % 2 else list(reversed(clients))
            for name in order:
                with tempfile.TemporaryDirectory(dir=ARTIFACTS) as tmp:
                    elapsed = await edit(clients[name], Path(tmp))
                    if index:
                        samples[name].append(elapsed)
    return dict(versions=versions, samples_ms=samples,
                median_ms={key: statistics.median(values) for key, values in samples.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-editor", required=True, type=Path)
    parser.add_argument("--pairs", type=int, default=10)
    options = parser.parse_args()
    if options.pairs < 2 or options.pairs % 2:
        parser.error("--pairs must be a positive even number")
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    report = asyncio.run(compare(options.stock_editor.resolve(strict=True), options.pairs))
    (ARTIFACTS / "project-edit.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
