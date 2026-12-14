"""Repeatable small-workload checks; no hardware-independent performance claims."""

import asyncio
import hashlib
import json
import math
import platform
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

from runtime_projects import ARTIFACTS
from verify_mcp import session, tool
from verify_native import DEFAULT_BINARY, Connection, daemon


def summary(samples):
    values = sorted(samples)
    return dict(
        samples=len(values),
        p50_ms=round(statistics.median(values), 3),
        p95_ms=round(values[max(0, math.ceil(len(values) * 0.95) - 1)], 3),
        percentile_method="nearest-rank",
    )


def native_benchmark():
    result = {}
    with daemon(DEFAULT_BINARY) as (_, client, port):
        for workers in [1, 2, 4]:

            def run(index):
                peer = Connection(port)
                latencies = []
                try:
                    for number in range(160 // workers):
                        started = time.perf_counter()
                        response = peer.call("godot.engine_version", f"{index}:{number}")
                        assert response["result"]["major"] == 4
                        latencies.append((time.perf_counter() - started) * 1000)
                finally:
                    peer.close()
                return latencies

            started = time.perf_counter()
            with ThreadPoolExecutor(max_workers=workers) as executor:
                samples = sum(executor.map(run, range(workers)), [])
            elapsed = time.perf_counter() - started
            result[str(workers) + "_clients"] = dict(
                **summary(samples), requests=160, failures=0, requests_per_second=round(160 / elapsed, 1)
            )
        sequential = []
        batched = []
        for _ in range(15):
            started = time.perf_counter()
            for index in range(20):
                assert client.call("godot.engine_version", index)["result"]
            sequential.append((time.perf_counter() - started) * 1000)
            started = time.perf_counter()
            client.send([dict(jsonrpc="2.0", method="godot.engine_version", id=i) for i in range(20)])
            responses = client.read()
            assert len(responses) == 20 and {r["id"] for r in responses} == set(range(20))
            assert all("result" in response for response in responses)
            batched.append((time.perf_counter() - started) * 1000)
        result["20_queries_separate"] = summary(sequential)
        result["20_queries_one_batch"] = summary(batched)
    return result


async def mcp_benchmark():
    async with session(diagnostics=True) as (client, initialized):
        await tool(client, "fixture_set", value=0)
        separate = []
        combined = []
        for index in range(17):
            started = time.perf_counter()
            before = await tool(client, "fixture_state")
            snapshot = await tool(client, "snapshot_create")
            await tool(client, "fixture_set", value=index + 1)
            await tool(client, "snapshot_restore", snapshot_id=snapshot["snapshot_id"])
            final = await tool(client, "snapshot_release", snapshot_id=snapshot["snapshot_id"])
            elapsed_separate = (time.perf_counter() - started) * 1000
            assert final["value"] == before["value"] == 0 and final["snapshots"] == 0
            started = time.perf_counter()
            result = await tool(client, "apply_change", value=index + 1, fail_after_change=True)
            elapsed_combined = (time.perf_counter() - started) * 1000
            assert result["rolled_back"] and result["state"]["value"] == 0 and result["state"]["snapshots"] == 0
            if index >= 2:  # Two warm-up workflows per mode.
                separate.append(elapsed_separate)
                combined.append(elapsed_combined)
        return dict(
            protocol_version=initialized.protocolVersion,
            five_mcp_calls=summary(separate),
            one_composite_mcp_call=summary(combined),
            native_calls_per_workflow=5,
            mcp_roundtrips=dict(separate=5, composite=1),
            invariant="same two-node fixture restored to zero and snapshots released every time",
        )


if __name__ == "__main__":
    (ARTIFACTS).mkdir(exist_ok=True)
    native = native_benchmark()
    mcp = asyncio.run(mcp_benchmark())
    actual = DEFAULT_BINARY.with_name(DEFAULT_BINARY.name.replace(".console.exe", ".exe"))
    report = dict(
        status="passed",
        executable_sha256=hashlib.sha256(actual.read_bytes()).hexdigest(),
        platform=platform.platform(),
        processor=platform.processor(),
        native=native,
        mcp=mcp,
        limitations=[
            "small loopback debug build, one machine and one run",
            "native throughput includes connection/thread setup; per-request latency excludes setup",
            "batch timings measure whole groups, not individual batched-request latency",
            "MCP timings include adapter and IPC, exclude process startup and LLM inference",
            "no real import/rendering/physics workload, no production SLA or representative resource/rendering/physics performance conclusion",
        ],
    )
    (ARTIFACTS / "minimal-benchmark.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
