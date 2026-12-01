# LARP AI NEXUS v1.0.0 — Shared Resource Governor & Hardware Performance Report

## 1. Host Hardware Profile Measured

- **Operating System:** Windows 11 (`10.0.26300`)
- **GPU:** NVIDIA GeForce RTX 3050 Laptop GPU (`6144 MiB` total VRAM)
- **System Memory:** `16,013 MiB` (`16 GB` RAM)
- **Storage Volume (`C:`):** `475.80 GB` total (`~20.23–20.76 GB` free headroom observed; reused existing Ollama weights & `LARP AI OS\training_env` without duplicating models)
- **Inference Engine:** Local Ollama loopback (`http://127.0.0.1:11434`, `20` discovered local models)

---

## 2. Dynamic Capacity Forecasting (`SharedComputeGovernor.forecast_fit`)

Before loading any local model, `SharedComputeGovernor` samples live host VRAM/RAM and plans memory placement:

| Model | Disk Size | Max Context | Placement Mode | Est. VRAM | Est. RAM | Admission Decision |
| --- | --- | --- | --- | --- | --- | --- |
| `larp-engineer:v1` (`1.5B Q8_0`) | `1,646 MB` | `32,768` | `FULL_GPU` | `2,061 MiB` | `512 MiB` | Admissible |
| `qwen2.5:3b` (`3.1B Q4_K_M`) | `1,930 MB` | `32,768` | `FULL_GPU` | `2,331 MiB` | `512 MiB` | Admissible |
| `qwen3.5:4b` (`4.2B Q4_K_M`) | `3,324 MB` | `262,144` | `FULL_GPU` | `3,661 MiB` | `512 MiB` | Admissible |
| `qwen3:8b` (`8.2B Q4_K_M`) | `5,225 MB` | `40,960` | `EDGE_VRAM_HYBRID` | `4,744 MiB` | `1,744 MiB` | Admissible (hybrid CPU/GPU spill) |
| `qwen2.5-coder:14b` (`14.8B Q4_K_M`) | `8,988 MB` | `32,768` | `BLOCKED` | `—` | `—` | Rejected (`free RAM 3,006 MiB < 3,800 MiB` minimum under active desktop load) |

### Measured Live Hybrid 8B Probe (`qwen3:8b`)
Executed directly via `SharedComputeGovernor.execute_chat`:
- **Placement:** `EDGE_VRAM_HYBRID`, `num_ctx=4096`
- **Measured Speed:** `11.07 tok/s` (`19` eval tokens, `33` prompt tokens, `20,329 ms` latency including load/prefill)
- **VRAM/RAM Footprint:** `3,049 MiB` peak VRAM, `13,021 MiB` total host RAM (`2,991 MiB` free)

---

## 3. Measured Live Throughput & Footprint Across Local Models (`nexus_arena_v1`, 13 Tasks Each)

| Model | Size / Quant | Peak VRAM (MiB) | Peak Host RAM (MiB) | Avg Speed (tok/s) | Avg Latency (ms) | Wall Time (13 Tasks) |
| --- | --- | --- | --- | --- | --- | --- |
| `qwen3:0.6b` | `751.63M Q4_K_M` | `1,393` | `13,748` | `138.55` | `1,422.14` | `23.1s` |
| `deepseek-r1:1.5b` | `1.8B Q4_K_M` | `1,708` | `14,122` | `87.21` | `14,523.57` | `291.1s` |
| `qwen3:1.7b` | `2.0B Q4_K_M` | `4,232` | `15,335` | `70.14` | `9,555.44` | `857.2s` |
| `larp-engineer:v2` | `1.5B Q8_0` | `2,681` | `12,820` | `63.35` | `2,496.13` | `379.6s` |
| `larp-engineer:v1` | `1.5B Q8_0` | `2,649` | `13,999` | `61.62` | `4,637.83` | `515.3s` |
| `qwen2.5:3b` | `3.1B Q4_K_M` | `2,974` | `15,339` | `52.27` | `5,093.62` | `474.6s` |
| `llama3.2:3b` | `3.2B Q4_K_M` | `2,958` | `15,571` | `48.74` | `3,934.25` | `536.1s` |
| `qwen3.5:4b` | `4.2B Q4_K_M` | `4,228` | `14,656` | `34.41` | `13,062.13` | `215.4s` |

---

## 4. Cooperative Coexistence With LARP AI Corporation & Runtime Optimizations Applied

### 4.1 Real-World Concurrent Contention Observed & Handled
While running Nexus development tests, an external `LARP-AI-OS` benchmark harness (`run_v140_benchmarks.py` and `recover_json_validator.py`) ran concurrently on the same RTX 3050 + Ollama daemon, driving GPU utilization to `89%–93%`, temperature to `78 °C`, and loading `qwen3.5:4b` / `qwen3:8b`.
- `SharedComputeGovernor.detect_external_inference()` detected both active Corporation processes and active foreign Ollama weights, transitioned cleanly into `WAITING_COMPUTE`, and never terminated or interfered with Corporation.
- After resolving an in-memory `_nexus_loaded_models` tracking bug (marking resident ownership before dispatch so timeouts/restarts don't orphan idle cached models, and distinguishing `idle_warm_cache` from active GPU/process contention) plus setting cooperative backoff to wait cleanly for concurrent tasks, both Arena batches and `MISSION NEXUS-001` executed end-to-end using shared `%LOCALAPPDATA%\LARP\.compute_lease.json`.

### 4.2 Thinking-Truncation Recovery (`think=True` -> `think=False`)
Under tight token budgets (`1024–1200` tokens), thinking models (`qwen3.5:4b`) occasionally exhausted output budget inside `<think>` leaving empty `content` (`done_reason == "length"`, `thinking_present == True`). `SharedComputeGovernor.execute_chat()` detected empty thinking truncation cleanly (`resource_recovery` events) and retried with `think=False` cleanly.

### 4.3 Windows `psutil` PEB Optimization (`5x–650x` Speedup)
Sidecar profiling initially showed `/api/nexus/overview` stalling `~30.86s` (`9.11s` + `21.75s`) because iterating `psutil.process_iter(["cmdline"])` opened PEB handles across ~250 unrelated Windows system processes. Filtering on `process_iter(["pid", "name"])` first before inspecting `cmdline()`/`cpu_times()` and moving scans into `asyncio.to_thread()` dropped offline `pytest` runtime from `94.15s` to `17.83s` (`test_governor_router_arena.py`: `25.29s` -> `5.21s`) and resolved frozen sidecar smoke timeouts cleanly.
