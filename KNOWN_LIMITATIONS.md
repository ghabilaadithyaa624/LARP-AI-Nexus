# LARP AI NEXUS v1.0.0 — Known Limitations & Engineering Disclosures

**Document Version:** `1.0.0`  
**Product:** `LARP AI NEXUS` (`com.larptech.ainexus`)  
**Companion System:** `LARP AI Corporation` (`larp-ai-os.exe`, `v1.3.0`)

This disclosure documents verified engineering constraints, deferred executions, hardware ceilings, and build-session realities observed during the construction and verification of LARP AI NEXUS v1.0.0. No limitation is concealed or masked.

---

## 1. Hardware & Model Capacity Boundaries (6 GB VRAM / 16 GB System RAM)

1. **`qwen2.5-coder:14b` Blocked on Live Desktop Headroom**
   - On the target Windows 11 laptop (`NVIDIA RTX 3050 6 GB VRAM`, `16 GB RAM`), `qwen2.5-coder:14b` (`8.99 GB` weight footprint) was evaluated against live headroom by `SharedComputeGovernor`.
   - With `3,006 MiB` available system RAM headroom against a `3,800 MiB` minimum admission threshold, the governor intentionally returned `BLOCKED` rather than allowing GPU offloading collapse or Windows pagefile thrashing.
   - Executing 14B+ class models cleanly requires closing memory-heavy desktop workloads or shifting those runs to external high-VRAM hardware (such as an approved Colab/remote runtime).

2. **`qwen3:8b` Telemetry-Probed Only (`EDGE_VRAM_HYBRID`)**
   - `qwen3:8b` completed telemetry probing at `11.07 tok/s` under `EDGE_VRAM_HYBRID` placement, confirming hybrid VRAM/system-RAM spillover.
   - To respect local laptop thermal and latency budgets, `qwen3:8b` was excluded from the full 13-task comparative Arena sweep (`nexus_arena_v1`), which ran uncontended across 8 sub-6B/compact models (`qwen3.5:4b`, `qwen3:1.7b`, `larp-engineer:v1`, `larp-engineer:v2`, `qwen2.5:3b`, `qwen3:0.6b`, `llama3.2:3b`, `deepseek-r1:1.5b`).

3. **Thinking-Budget Overhead on Reasoning Models (`qwen3.5:4b`, `deepseek-r1:1.5b`)**
   - Reasoning models allocate tokens to internal chain-of-thought before emitting final JSON/code payloads.
   - During live `MISSION NEXUS-001` (`mission_ee261e3238d3`), `hephaestus_experiment` consumed `4,420` tokens (`rev=2`) and the entire 6-node mission consumed `9,100` tokens in `572.7s` on `ollama:qwen3.5:4b` because complex JSON structured outputs under tighter token caps require bounded retries or generous output budgets.
   - In the 13-task `nexus_arena_v1` sweep, `deepseek-r1:1.5b` averaged `14,523.57 ms` per task (`0.0%` pass rate) primarily due to verbose reasoning streams colliding with deterministic task evaluation caps.

4. **Sequential Physical GPU Execution**
   - While the Council task graph (`task_graph.py`) supports parallel logical DAG edges, `SharedComputeGovernor` intentionally serializes physical GPU inference on the single 6 GB RTX 3050 to avoid VRAM thrashing across competing local models.

---

## 2. Verification & Execution Boundaries

5. **Post-PEB-Fix Live Pytest vs Live Standalone Verification**
   - The opt-in live Ollama pytest suite (`NEXUS_LIVE_OLLAMA=1 pytest tests/test_live_ollama_and_mission001.py -v`) ran and passed (`1 passed in 2611.05s`) *prior* to the final `backend/hardware/monitor.py` Windows PEB prefilter optimization (which cut Windows process inspection overhead from `30.86s` on overview requests down to `2.5s`-cached millisecond lookups).
   - After the `monitor.py` edit and release rebuild, offline `pytest` (`tests` minus live Ollama) ran and passed (`17 passed, 1 skipped in 17.83s`), packaged Playwright/sidecar E2E passed (`14` pages, `0` errors), packaged Windows NSIS install/uninstall passed (`PACKAGED_INSTALL_E2E_OK`), and the full uncontended live suite executed via standalone orchestrator against `%LOCALAPPDATA%\LARP\LARP AI Nexus` (`8` models x `13` tasks = `104` evaluations + `MISSION NEXUS-001` + `39`-entry hash-chained audit verification, exit `0`).
   - Re-running `NEXUS_LIVE_OLLAMA=1 pytest tests/test_live_ollama_and_mission001.py` itself after the `monitor.py` optimization remains an optional repeat check rather than a post-edit gap in live coverage.

6. **Training Laboratory `job_ba01049129ad` Staged Without Autonomous GPU Fine-Tuning**
   - `TrainingLaboratory` generated dataset candidate `ds_88ec0215172b` and staged QLoRA training job `job_ba01049129ad` in `PENDING_APPROVAL` (`apr_ac3ebba1e791`).
   - Availability of the external training environment at `LARP AI OS\training_env` was probed via `.larp_probe_cache.json` (`available=True`), but live QLoRA training was intentionally **not** executed automatically on the 6 GB GPU because Founder approval (`ApprovalEngine` one-time nonce) is required before consuming compute/disk for weight adapter training.

7. **Cooperative Cross-App Compute Leasing Assumes Voluntary Adoption by Companion Processes**
   - `SharedComputeGovernor` honors `.compute_lease.json`, monitors GPU utilization, detects `idle_warm_cache`, and opens `LARP-AI-OS` SQLite strictly read-only (`?mode=ro`).
   - However, because Nexus enforces zero modification to installed `LARP AI Corporation` code during v1.0.0 development, third-party or Corporation processes running concurrently outside Nexus (observed during verification when external `LARP-AI-OS` processes wrote to `workspace.sqlite3`) are not forcibly suspended or blocked by Nexus; Nexus yields cleanly and avoids interfering with Corporation files.

---

## 3. Windows Packaging & Installation Path Notes

8. **Per-User NSIS Default Install Location**
   - Tauri v2 NSIS `currentUser` installation deploys `LARP AI Nexus.exe`, `larp-nexus-backend.exe`, and `uninstall.exe` to `%LOCALAPPDATA%\LARP AI Nexus\` by default rather than `%LOCALAPPDATA%\Programs\LARP AI Nexus\`.
   - This keeps Nexus completely separate from `%LOCALAPPDATA%\Programs\LARP AI Corporation\`, and was verified with silent install, uninstall, and side-by-side binary hash integrity checks.

9. **Local Build Tooling Note (Multi-Agent Development Quota Fallback)**
   - During initial multi-agent build orchestration, parallel developer subagents (`dev2`, `dev3`, `dev4`) encountered `429 RESOURCE_EXHAUSTED` API quota limits after generating their primary module sets.
   - Following operational fallback rules, integration wiring, policy alignment fixes, performance fixes, live `MISSION NEXUS-001` + 8-model Arena execution, Windows NSIS packaging, packaged E2E tests, and final release documentation were completed sequentially in the primary engineering session with full end-to-end verification.

---

## 4. Product Scope & Non-Goals in v1.0.0

10. **No Unapproved Live Patch Application to LARP AI Corporation**
    - Proposals (such as `prop_90d95681298f`) are generated and verified strictly in isolated sandbox worktrees/directories (`2 passed in 0.16s`) and packaged for Founder review (`PENDING_APPROVAL` / `apr_362fb4fbc739`). Automatic binary or repository writes to `LARP-AI-OS` or `%LOCALAPPDATA%\Programs\LARP AI Corporation` are structurally prohibited.

11. **Single-User Local Workstation Threat Model**
    - Control-plane HTTP/SSE binds strictly to loopback (`127.0.0.1`) with per-session bearer tokens and SHA-256 hashed single-use Founder approval nonces minted at approval time. Nexus v1.0.0 is designed as a single-Founder local desktop application rather than a multi-tenant network service.
