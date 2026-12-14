# Performance measurements

English | [简体中文](benchmarks.zh.md)

## Scene queries in the development build

Build the paired MCP server and run `python agent/tools/verify_query_replay.py` from the engine repository. In the artifact directory, `query-replay.json` stores individual rounds under `samples` and medians under `summary`.

The test used one paused Godot 4.7.2 session on Windows x64 with 100 direct children. Each method ran once to warm up, followed by ten rounds with the order reversed each round. Timing includes MCP round trips, parsing and client filtering. Bytes count UTF-8 JSON text in the actual responses summed across calls, excluding protocol envelopes, metadata and images.

| Method | Calls | Text bytes | Median latency |
| --- | ---: | ---: | ---: |
| Page through 32 nodes at a time and count names locally | 4 | 14,748 | 44.32 ms |
| Count matching names in Godot | 1 | 292 | 10.67 ms |
| Run four filters separately | 4 | 1,166 | 44.86 ms |
| Run four filters in one scan | 1 | 279 | 10.88 ms |

The first pair checks 96 names containing Enemy. The second checks name, timer, group and control counts of `[96, 3, 96, 1]`. The engine query includes the root while pagination reads direct children. Here the root name does not match and there are no deeper descendants. Different trees, cold starts and other machines can give different timings. Batching saves round trips while still evaluating filters per node.

## Repeated visual checks

The same script stores a separate measurement in `visual`. The scene stayed paused at step zero with the first image already available to the client. Both paths warmed up once, then alternated order over ten rounds. Both checked counts, a script property and the image digest. Timing includes client parsing and image verification.

| Path | Calls per round | PNG bytes per round | Median latency |
| --- | ---: | ---: | ---: |
| `observe` for properties and image followed by `query` for counts | 2 | 717 | 42.20 ms |
| One `observe` with counts and the prior hash | 1 | 0 | 20.29 ms |

The comparison changes both request count and image transfer, so it cannot attribute the latency difference to either alone. PNG bytes exclude JSON and Base64 overhead. Changed images are still returned.

## 0.1.0 baseline

The numbers below describe a Windows x64 development run of 0.1.0 with Godot 4.7.2. Results depend on storage, graphics drivers and system load. The fixtures are deliberately small.

## Shared project editing

The same client added a Node2D with rotation 0.25 and saved a copy of the scene. Each profile had one warm-up, then ten timed pairs in alternating order with fresh project directories. Timing spans the two MCP calls after connection. The test verifies the saved node and property.

| Editor and server | Median | Range |
| --- | ---: | ---: |
| Official Godot and Coding-Solo MCP 0.1.1 | 632 ms | 586–764 ms |
| Godot Agent Engine and Godot Agent MCP | 624 ms | 576–954 ms |

The samples overlap. These measurements cannot establish a general speed advantage for ordinary editing.

## Runtime measurements

- **Opening a scene.** In eight opens of a 2D scene with an imported SVG, two full imports with reuse disabled took a median 18.11 s. Four cache hits took 10.10 s, a 44% reduction. The other two opens populated the cache. Timing ends when the session is ready. The test checks frame 12 properties and image hashes, then changes the texture to verify invalidation. This uses the paired MCP connection.
- **Concurrent imports.** Three serial imports completed at 0.096 jobs/s. Three pairs of concurrent imports completed at 0.161 jobs/s. Throughput is completed jobs divided by total elapsed time in each mode. Each job uses a private copy.
- **Responsiveness.** While both import processes were active, 228 session-list calls had a 5.57 ms P95 latency. This measures only `engine_session_control(operation="list")`.
- **Preview.** Refreshing the imported copy took 43.72 s. The first 320 × 180 preview took 6.73 s. The next eight calls to the same renderer took a median 115 ms and a P95 of 120 ms. Refreshing and capturing are different operations.

The last three measurements use the runtime adapter directly. All runtime comparisons use the same custom engine. Ordinary project editing is the only comparison here with upstream MCP.

## Reproduce from source

Follow the [build guide](../README.md) and provide a separate official Godot 4.7.2 executable. Run from the engine repository root.

```powershell
.venv\Scripts\python.exe agent/tools/benchmark_project_edit.py --stock-editor "C:/Tools/Godot/Godot_v4.7.2-stable_win64.exe"
.venv\Scripts\python.exe agent/tools/verify_session_reuse.py
.venv\Scripts\python.exe agent/tools/verify_engine_jobs.py
```

Read `project-edit.json`, `session-reuse.json` and `engine-jobs-verification.json` under `agent/artifacts/` or the configured `GODOT_AGENT_ARTIFACT_ROOT`. Keep the same machine, power settings, project and editor versions across comparisons.
