# LARP AI Corporation ↔ LARP AI Nexus Integration Architecture

## 1. Design Principles

1. **Strict Non-Interference:** Nexus operates solely as an external research, auditing, and improvement authority. It must never mutate `LARP-AI-OS` production files, `%LOCALAPPDATA%\LARP\LARP AI OS\workspace.sqlite3`, `LARP-Corporation-Brain`, or `%LOCALAPPDATA%\Programs\LARP AI Corporation\larp-ai-os.exe`.
2. **Dynamic Discovery Over Hardcoded Assumptions:** On startup and before research runs, `CorporationBridge.discover_corporation()` inspects the live Corporation repository, SQLite `PRAGMA user_version`, installed executable version/timestamp, Obsidian vault note count, `training_env`, and `temp_artifacts`.
3. **Standalone Mutual Availability:** Both Nexus and Corporation continue functioning normally if the other application is closed, absent, or running concurrently.

---

## 2. Live Discovered Corporation Baseline

During Nexus development and live bridge verification on this workstation, dynamic discovery observed the active Corporation environment transitioning across releases:
- **Repository:** `C:\Users\GHABILAADITHYAA P\Downloads\LARP-AI-OS` (Git HEAD dynamically observed advancing through `59ba9dc` [`v1.2.1`] -> `117522f7dfefd58aac46f2f8c70f261c64762f08` [`v1.3.0`], clean/dirty tree tracked dynamically without writing).
- **Corporation SQLite Database:** `%LOCALAPPDATA%\LARP\LARP AI OS\workspace.sqlite3` (`PRAGMA user_version = 10`, containing `4` projects, `2` `model_versions` [`larp-engineer:v1`, `larp-engineer:v2`], `8` `model_eval_runs`, `18` `engineering_skills`, `5` `training_datasets`, `5` `training_jobs`).
- **Installed Desktop Executable:** `%LOCALAPPDATA%\Programs\LARP AI Corporation\larp-ai-os.exe` (`11,890,688` bytes, detected at version `1.3.0`).
- **Corporation Brain Vault:** `%LOCALAPPDATA%\LARP\LARP AI OS\LARP-Corporation-Brain` (`112` Markdown files observed on live import).
- **Training Environment Reuse:** `%LOCALAPPDATA%\LARP\LARP AI OS\training_env` Python + `.larp_probe_cache.json` inspected read-only without copying multi-GB PyTorch/CUDA/Unsloth packages.

---

## 3. Authenticated & Read-Only Bridge Implementation

Implemented in `backend/bridge/corporation.py`:

### 3.1 Read-Only Ingestion (`mode=ro`)
- **`_open_corp_db_ro()`:** Opens `workspace.sqlite3` exclusively with SQLite URI `file://...?mode=ro` (`uri=True`). No SQL `INSERT`, `UPDATE`, `DELETE`, `PRAGMA journal_mode`, or WAL-writing statements are ever issued against Corporation.
- **Data Imported Into Nexus SQLite:**
  - `corp_snapshots`: Metadata snapshot capturing repo HEAD/dirty state, installed EXE metadata, brain note counts, and DB row counts.
  - `corp_imported_projects`: Project objectives, token usage, failure categories, error details, task escalation summaries, verification reviews (`verdict` + `audit_status`), quality gate reports, and workspace paths (`proj_b9cd9918bf` — *LARP JSON Validator*).
  - `corp_imported_evals`: Historical specialist & baseline evaluation records (`v1.2-heldout`, `0.9383`/`0.9438` `larp-engineer:v1`, `0.566` `larp-engineer:v2` rejected candidate, `0.4072` base, `0.448`–`0.489` `qwen3.5:4b` baselines).
  - Read-only source snapshot copies (`include_source_snapshot=True`) placed under `%LOCALAPPDATA%\LARP\LARP AI Nexus\snapshots\<snapshot_id>\` so Nexus agents analyze source files locally without touching `LARP-AI-OS`.

### 3.2 Protected Path Enforcement (`backend/security/policy.py`)
Every filesystem write, proposal worktree apply, sandbox run, or export operation invokes `validate_corp_target_protection(target_path)`:
- Unconditionally denies (`PolicyDeniedError`, HTTP `403`) any write target whose resolved path lies inside or contains markers for `LARP-AI-OS`, `LARP AI OS`, `LARP AI Corporation`, or `claude-obsidian`.
- Verifies Nexus worktree isolation (`worktrees`/`workspaces` under `data_dir`) so `git` never registers worktrees inside `Downloads\LARP-AI-OS\.git`.

### 3.3 Controlled Staged Export Gate
When Founder-approved recommendations, verified skill bundles, model-routing advisories, or reviewed patches are exported (`CorporationBridge.export_package()`):
1. Requires an explicit `PENDING` -> `APPROVED` `ApprovalEngine` request signed by the Founder with a single-use cryptographic `nonce` verified against both `action_type` and canonical SHA-256 `payload_sha256`.
2. Writes artifacts exclusively into `%LOCALAPPDATA%\LARP\LARP AI Nexus\exports\exp_<kind>_<id>\` (`bundle.json`, `EXPORT_BUNDLE.md`, `manifest.sha256`) with secret redaction (`redact_secrets`) applied.
3. Advisory model-routing recommendations (`IntelligenceRouter.recommend_corporation_routing()`) include `"advisory_only": true` and never write into Corporation's `employee_model_assignments` table.

---

## 4. Cooperative Resource & Concurrency Boundary

Because both applications share one NVIDIA RTX 3050 Laptop GPU (6 GB VRAM), 16 GB system RAM, and the local Ollama daemon (`127.0.0.1:11434`):
- **Lease Protocol:** Nexus reads/writes `%LOCALAPPDATA%\LARP\.compute_lease.json` using PID-liveness and UTC TTL checks (`SharedComputeGovernor`).
- **Active Corporation Detection:** Nexus detects running Corporation backends/benchmark scripts (`larp-backend.exe`, `LARP-AI-OS` Python/PowerShell runners), active foreign models in Ollama `/api/ps`, and external GPU utilization >= 40%. When external inference is active, Nexus transitions into `WAITING_COMPUTE` cleanly and backs off instead of terminating Corporation processes.
- **Sidecar Independence Verification:** Tested live with `LARP AI Corporation` running concurrently during `LARP AI OS` v1.4.0 benchmarks (`PID 31536`, `PID 33416`, `PID 31832`) and validated that Corporation's `workspace.sqlite3` and `larp-ai-os.exe` remained uncorrupted across installs, runs, and uninstalls.
