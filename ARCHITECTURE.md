# LARP AI NEXUS v1.0.0 — System Architecture

> **Product Identity:** Independent Multi-Agent Intelligence, Research, Evaluation & System Improvement Laboratory  
> **Desktop Bundle Identifier:** `com.larptech.ainexus` (`Local\LarpAiNexusDesktopInstance` single-instance mutex)  
> **Repository:** `C:\Users\GHABILAADITHYAA P\Downloads\LARP-AI-Nexus`  
> **Runtime Data & Vault:** `%LOCALAPPDATA%\LARP\LARP AI Nexus\` (`nexus.sqlite3`, `LARP-Nexus-Brain\`)  
> **Companion System (Strictly Separate, Read-Only Source):** LARP AI Corporation (`LARP-AI-OS`)

---

## 1. Architectural Separation From LARP AI Corporation

LARP AI Nexus is engineered from the ground up as an independent Windows desktop product. Installing, operating, updating, or uninstalling Nexus does not alter, merge with, or delete LARP AI Corporation (`LARP-AI-OS`, `%LOCALAPPDATA%\LARP\LARP AI OS`, or `%LOCALAPPDATA%\Programs\LARP AI Corporation`).

| Subsystem | LARP AI Corporation | LARP AI Nexus |
| --- | --- | --- |
| Primary Role | Autonomous software engineering production | Intelligence research, auditing, failure forensics & verification |
| Repository | `...\Downloads\LARP-AI-OS` | `...\Downloads\LARP-AI-Nexus` |
| Install Directory | `%LOCALAPPDATA%\Programs\LARP AI Corporation\` | `%LOCALAPPDATA%\LARP AI Nexus\` |
| Desktop EXE | `larp-ai-os.exe` | `LARP AI Nexus.exe` |
| Installer EXE | `LARP AI Corporation Setup.exe` | `LARP AI Nexus Setup.exe` |
| Backend Sidecar | `larp-backend.exe` | `larp-nexus-backend.exe` |
| App Data Directory | `%LOCALAPPDATA%\LARP\LARP AI OS\` | `%LOCALAPPDATA%\LARP\LARP AI Nexus\` |
| SQLite Database | `workspace.sqlite3` | `nexus.sqlite3` (39 tables + FTS5) |
| Obsidian Vault | `LARP-Corporation-Brain\` | `LARP-Nexus-Brain\` (11 canonical folders) |
| Vite Dev Origin | `http://127.0.0.1:1420` | `http://127.0.0.1:1421` |
| Shared Compute Coordination | `%LOCALAPPDATA%\LARP\.compute_lease.json` (read/write cooperative) | `%LOCALAPPDATA%\LARP\.compute_lease.json` + `/api/ps` + process monitor |
| Model Weight Storage | Shared local Ollama daemon (`127.0.0.1:11434`) | Shared local Ollama daemon (`127.0.0.1:11434`, zero duplicate copies) |

---

## 2. Layered System Topology

```mermaid
flowchart TB
  UI["React 19 + TypeScript UI (14 Views, Vite :1421 / Tauri WebView2)"]
  TAURI["Rust Tauri v2 Host (LARP AI Nexus.exe, Job Object + Instance Mutex)"]
  API["FastAPI + Uvicorn Sidecar (larp-nexus-backend.exe, 127.0.0.1:0 + Bearer)"]
  DAG["TaskGraphOrchestrator & MonitorScheduler (5 Operating Modes)"]
  COUNCIL["5 Persistent Agents: ATHENA, PROMETHEUS, HEPHAESTUS, ARGUS, MNEMOS"]
  GOV["SharedComputeGovernor + IntelligenceRouter + OllamaGateway"]
  ARENA["ModelArena (Frozen 13-Capability nexus_arena_v1 Suite)"]
  LABS["FailureEngine, ResearchLab, SkillFactory, ProposalEngine, TrainingLab"]
  BRAIN["NexusBrain (11-Folder Obsidian Vault + SQLite FTS5 & Embeddings)"]
  BRIDGE["CorporationBridge (Strict sqlite3 mode=ro + Read-Only FS + Export Gate)"]
  SEC["LeastPrivilegePolicy, ApprovalEngine Nonces, Win32 Sandbox, Audit Hash Chain"]

  UI <-->|Tauri IPC + Bearer HTTP/WS| TAURI
  TAURI -->|Spawns & EOF-governs| API
  API --> DAG
  DAG --> COUNCIL
  COUNCIL --> GOV
  COUNCIL --> LABS
  COUNCIL --> BRAIN
  LABS --> ARENA
  LABS --> BRIDGE
  API --> SEC
  DAG --> SEC
  LABS --> SEC
```

---

## 3. Core Subsystems & Source Modules

### 3.1 Desktop Host (`apps/desktop/src-tauri/`)
- **`src/main.rs`:** Acquires `Local\LarpAiNexusDesktopInstance` single-instance mutex (`exit code 101` on duplicate launch unless `NEXUS_ALLOW_MULTI_INSTANCE=1`), generates a 256-bit ephemeral Bearer token per session (`getrandom`), assigns the sidecar child to a Win32 Job Object, spawns `larp-nexus-backend`, reads the `NEXUS_READY {"port": ...}` stdout handshake, exposes `backend_connection` IPC only to the `"main"` WebView2 window, and closes sidecar stdin cleanly on `RunEvent::Exit`.
- **`src/process_guard.rs`:** Implements Win32 `CreateMutexW` instance locking and `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` orphan prevention (2 Cargo unit tests).
- **`tauri.conf.json`:** Enforces restrictive CSP (`default-src 'self'`, loopback-only `connect-src`), offline WebView2 mode, and current-user NSIS installer bundling.

### 3.2 API & Sidecar Runtime (`backend/`)
- **`backend/serve.py`:** Dual-mode sidecar entrypoint:
  1. HTTP/WebSocket daemon binding exclusively `127.0.0.1` (`port=0`) with stdin-EOF + parent-PID shutdown watchers and Uvicorn `timeout_graceful_shutdown=3`.
  2. Embedded frozen Python runner (`--nexus-sandbox-py`) so sandboxed child experiments and tests execute cleanly even on machines without system Python in packaged deployments.
- **`backend/api/app.py` & `backend/api/dependencies.py`:** FastAPI application with constant-time Bearer token verification (`hmac.compare_digest`), origin-checked WebSocket handshake (`/ws/hardware`, `/api/nexus/ws`), `TrustedHostMiddleware(["127.0.0.1"])`, request size limits (`MAX_REQUEST_BYTES` / `MAX_DATASET_BYTES`), and `Cache-Control: no-store`.
- **`backend/api/routes_nexus.py`:** Exposes unified REST endpoints under `/api/nexus/*` plus `/api/health` and `/api/dashboard` covering overview telemetry, operating mode switching (`MANUAL`, `SUPERVISED`, `RESEARCH`, `MONITOR`, `IMPROVEMENT`), emergency stop, mission CRUD/pause/resume/cancel, council messages/disagreements/decisions, Model Arena runs & comparisons, hardware placement forecasting, Corporation bridge discovery/import/export, Failure Intelligence investigations, Research Lab experiments, 16-category Skill Factory CRUD & ARGUS verification, Obsidian Brain search/lifecycle, Training Lab gap analysis/datasets/plans, 12-stage Improvement Proposals, Founder approvals, permissions, and audit verification.

### 3.3 Persistent Intelligence Council (`backend/engine/`, `backend/agents/`)
- **`backend/agents/registry.py` & `backend/agents/runtime.py`:** Seeds the 5 persistent specialist agents idempotently (`agent_athena`, `agent_prometheus`, `agent_hephaestus`, `agent_argus`, `agent_mnemos`), wraps untrusted prompt evidence in nonce-delimited XML boundaries to resist prompt injection, strips private `<think>` scratchpads before database storage, and computes grounding/citation metadata.
- **`backend/engine/task_graph.py`:** Executes persistent SQLite DAG workflows (`research_missions`, `mission_nodes`, `mission_edges`, `mission_checkpoints`, `council_messages`, `agent_disagreements`, `council_decisions`) supporting dynamic dependencies, parallel logical readiness (`PROMETHEUS` + `HEPHAESTUS`), physical GPU serialization through `SharedComputeGovernor`, ARGUS challenge-revision loops (`max_revisions=2`), unresolved dissent escalation, token budget enforcement, pause/resume/cancel checkpoints, and crash recovery (`recover_interrupted_missions()`).
- **`backend/engine/monitor_daemon.py`:** Background `MonitorScheduler` running periodic lightweight passive checks in `MONITOR` mode (no GPU inference) to flag newly failed Corporation projects for Founder/SUPERVISED investigation.

### 3.4 Compute Governance, Routing & Model Arena (`backend/inference/`, `backend/arena/`, `backend/hardware/`)
- **`backend/hardware/monitor.py`:** Samples CPU, RAM, NTFS disk, `nvidia-smi` GPU utilization/VRAM/temperature, and active compute processes using fast image-name prefiltering prior to PEB command-line inspection.
- **`backend/inference/ollama_gateway.py`:** Strict loopback-only HTTP client (`http://127.0.0.1:11434`) that queries `/api/tags`, `/api/show`, `/api/ps`, `/api/chat`, and `/api/embed` while blocking `:cloud`/remote model specs (`remote_ollama_model()`).
- **`backend/inference/governor.py`:** Serializes physical GPU inference under `_gpu_gate`, forecasts VRAM/RAM fit (`FULL_GPU`, `EDGE_VRAM_HYBRID`, `BOUNDED_HYBRID_14B`, `BLOCKED`), coordinates `.compute_lease.json` and `/api/ps` ownership cleanly (distinguishing active external Corporation compute from idle cached weights), recovers from thinking-token truncation (`think=True` -> `think=False`), and halts immediately on Emergency Stop.
- **`backend/inference/router.py`:** Capability- and benchmark-aware router (`select_model`) blocking experimental models (`larp-engineer:v1`, `larp-engineer:v2`) from primary reasoning/auditing roles (`agent_athena`, `agent_argus`), preventing sub-`1.5B` nano models from taking primary reasoning/coding leadership over qualified `1.7B–8B` models, avoiding repeated failed strategies (`failed_strategy_history`), and emitting non-mutating advisory recommendations for Corporation employee roles.
- **`backend/arena/suites.py` & `backend/arena/evaluator.py`:** Frozen SHA-256 checksummed 13-capability benchmark suite (`nexus_arena_v1`, `FROZEN_SUITE_SHA256`), canary leakage detection, sandboxed code execution, and registry metric synchronization (preserving verified benchmarks if a contended run executes zero tokens).

### 3.5 Intelligence Engines, Knowledge Vault & Security (`backend/intelligence/`, `backend/brain/`, `backend/bridge/`, `backend/security/`)
- **`backend/bridge/corporation.py`:** Strictly read-only inspection (`?mode=ro` SQLite URI) and snapshot importer (`corp_snapshots`, `corp_imported_projects`, `corp_imported_evals`) plus Founder-approved, payload-bound JSON/Markdown export packaging (`data_dir/exports/`).
- **`backend/brain/obsidian.py`:** Manages the 11-folder `LARP-Nexus-Brain` Markdown + YAML frontmatter vault, SQLite FTS5 + embedding hybrid search, provenance tracking, duplicate/contradiction detection, and 5-state knowledge lifecycle (`Candidate` -> `Review required` -> `Verified` -> `Approved` / `Disputed` / `Superseded`), explicitly setting `modifies_model_weights: false`.
- **`backend/intelligence/failure_engine.py`:** 14-class failure taxonomy classifying Corporation evidence, inspecting project workspaces read-only, reproducing failures inside Nexus's isolated sandbox, and checking `LARP-AI-OS` `v1.2.1` fixes vs unresolved root causes.
- **`backend/intelligence/research_lab.py`:** Baseline-vs-candidate sandboxed experimentation requiring hypothesis, sources, assumptions, and limitations, strictly marking failing candidates `FAILED` with `verified_by_argus=False`.
- **`backend/intelligence/skill_factory.py`:** Seeds and manages 16 deterministic engineering skills across Python packaging, CLI contracts, strict JSON/CSV, SQLite persistence/transactions, Tkinter/GUI, Windows file hygiene, pytest authoring, AST repair, repo inspection, Git worktrees, dependency audit, docs accuracy, requirement traceability, and LLM output sanitization, independently verified in sandbox by `agent_argus`.
- **`backend/intelligence/proposals.py`:** 12-stage controlled patch pipeline enforcing separation of duties (proposer `agent_hephaestus` cannot verify; only `agent_argus` can verify isolated worktrees), protected Corporation path exclusion, Founder approval nonces, staged export manifests, and rollback tracking.
- **`backend/intelligence/training_lab.py`:** Gap-first SFT/LoRA/QLoRA/DPO planning reusing existing `LARP AI OS\training_env` strictly read-only, enforcing secret/PII scanning, fuzzy deduplication, disjoint family-grouped train/val/test splits (`overlap_count=0`), Founder approval gating, and holdout verification prior to recommendation.
- **`backend/security/`:** `LeastPrivilegePolicy` (`policy.py`), `ApprovalEngine` single-use SHA-256 payload-bound nonces (`policy.py`), Win32 Restricted Token + Job Object sandbox (`sandbox.py`), DPAPI/Keyring secret storage (`vault.py`), and tamper-evident SHA-256 hash-chained `audit_log` (`audit.py`).

---

## 4. SQLite Persistence Schema (`nexus.sqlite3` — 39 Tables)

WAL-enabled SQLite database with foreign keys enabled (`nexus.sqlite3`):
- **Core & Control:** `schema_migrations`, `settings`, `operating_state`, `activity`, `nexus_events`, `adapter_registry`, `monitor_ticks`
- **Agents & Council:** `nexus_agents`, `research_missions`, `mission_nodes`, `mission_edges`, `mission_checkpoints`, `council_messages`, `agent_disagreements`, `council_decisions`
- **Compute & Arena:** `model_registry`, `compute_leases`, `routing_policies`, `failed_strategy_history`, `arena_suites`, `arena_runs`, `arena_results`
- **Corporation Bridge & Brain:** `corp_snapshots`, `corp_imported_projects`, `corp_imported_evals`, `brain_notes`, `brain_notes_fts`, `brain_links`
- **Intelligence Labs:** `failure_investigations`, `research_experiments`, `engineering_skills`, `skill_verifications`, `improvement_proposals`, `training_gap_analyses`, `training_datasets`, `training_jobs`
- **Security & Governance:** `permission_grants`, `approval_requests`, `audit_log`

---

## 5. Desktop User Interface (`apps/desktop/src/`)

Dark slate/indigo/cyan interface implemented in React 19 + TypeScript (`apps/desktop/src/pages/`):
1. `CommandCentrePage` — Operating mode selector, Mission launchpad, agent state strip, emergency stop banner
2. `IntelligenceCouncilPage` — 5 agent charters, task DAG graph nodes/edges, disagreements & decisions
3. `LiveOperationsPage` — Active mission pause/resume/cancel controls, monitor daemon ticks, checkpoints
4. `CorporationBridgePage` — Read-only Corp version/commit discovery, imported projects/evals, controlled exports
5. `ResearchLabPage` — Controlled experiment creation, baseline-vs-candidate stdout/stderr comparison, ARGUS badges
6. `ModelArenaPage` — Frozen `nexus_arena_v1` leaderboard, 13-capability matrix, specialist vs general comparison, advisory routing table
7. `FailureIntelligencePage` — 14-class classifier, sandbox reproduction logs, `v1.2.1` fix vs residual defect diff
8. `SkillFactoryPage` — 16 engineering skills catalog with contracts, limitations, and independent ARGUS verification runs
9. `BrainPage` — 11-folder `LARP-Nexus-Brain` explorer, FTS/hybrid search, lifecycle transitions, zero-weight-claim indicator
10. `TrainingLabPage` — Specialist gap analysis, PII/leak-checked dataset curation, disjoint split stats, Founder-gated plans
11. `ProposalsPage` — 12-stage isolated HEPHAESTUS patch pipeline, ARGUS pytest report, Founder nonce approval/staging/rollback
12. `SecurityApprovalsPage` — Pending Founder approval queue with one-click Approve/Reject nonce issuance, agent RBAC policies, SHA-256 audit verification
13. `HardwarePage` — Real-time WebSocket CPU/RAM/disk/RTX 3050 GPU telemetry, placement forecast, cooperative lease status
14. `SettingsPage` — Operating defaults, loopback Ollama configuration, read-only Corporation path inspection
