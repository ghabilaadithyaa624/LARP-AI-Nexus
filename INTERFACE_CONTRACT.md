# LARP AI NEXUS v1.0.0 — Internal Interface & Ownership Contract

This document defines the strict module boundaries, SQLite schema contract, Python service interfaces, REST/WebSocket API schema, and disjoint file ownership across the 5 implementation workstreams.

## 1. Independent Product Constants
- **Product Name:** `LARP AI Nexus`
- **Version:** `1.0.0`
- **Tauri Identifier:** `com.larptech.ainexus`
- **Main Binary:** `LARP AI Nexus.exe` (installed under `%LOCALAPPDATA%\Programs\LARP AI Nexus\`)
- **Sidecar Binary:** `larp-nexus-backend.exe` (`larp-nexus-backend-x86_64-pc-windows-msvc.exe`)
- **Single-Instance Mutex:** `Local\LarpAiNexusDesktopInstance`
- **App Data Directory:** `%LOCALAPPDATA%\LARP\LARP AI Nexus` (override via `NEXUS_DATA_DIR`)
- **SQLite Database:** `%LOCALAPPDATA%\LARP\LARP AI Nexus\nexus.sqlite3`
- **Obsidian Vault:** `%LOCALAPPDATA%\LARP\LARP AI Nexus\LARP-Nexus-Brain`
- **Cooperative Compute Lease:** `%LOCALAPPDATA%\LARP\.compute_lease.json`
- **Dev Vite Origin:** `http://127.0.0.1:1421`
- **Backend Handshake:** `NEXUS_READY {"port": <ephemeral_int>}`
- **Backend Env Vars:** `NEXUS_PORT`, `NEXUS_API_TOKEN`, `NEXUS_DATA_DIR`, `NEXUS_DEV_ORIGIN`, `NEXUS_SHUTDOWN_ON_EOF`, `NEXUS_PARENT_PID`, `NEXUS_ALLOW_MULTI_INSTANCE`, `NEXUS_SANDBOX_PYTHON_ACTIVE` (`--nexus-sandbox-py`)

## 2. Corporation Read-Only Compatibility Paths
- **Corporation Repo:** `~/Downloads/LARP-AI-OS` (strictly read-only inspection; worktrees/clones copied into Nexus isolated dirs only)
- **Corporation Data Dir:** `%LOCALAPPDATA%\LARP\LARP AI OS`
- **Corporation DB:** `%LOCALAPPDATA%\LARP\LARP AI OS\workspace.sqlite3` (opened strictly with `mode=ro` URI)
- **Corporation Brain:** `%LOCALAPPDATA%\LARP\LARP AI OS\LARP-Corporation-Brain` (read-only)
- **Corporation Training Env:** `%LOCALAPPDATA%\LARP\LARP AI OS\training_env` (optional read-only accelerator reuse)

## 3. Persistent Agent IDs (Exact 5)
1. `agent_athena` — **ATHENA** (Chief Intelligence Architect)
2. `agent_prometheus` — **PROMETHEUS** (Chief AI Research Scientist)
3. `agent_hephaestus` — **HEPHAESTUS** (Principal Systems Improvement Engineer)
4. `agent_argus` — **ARGUS** (Independent Intelligence Auditor)
5. `agent_mnemos` — **MNEMOS** (Chief Knowledge and Learning Engineer)

## 4. Python Backend Module Interfaces

### `backend.core.config`
- `NexusConfig(data_dir: Path, token: str, browser_origin: str | None = None, corp_repo_dir: Path | None = None, corp_data_dir: Path | None = None)`
- `NexusConfig.from_environment() -> NexusConfig`
- `.origins -> list[str]` (`tauri://localhost`, `http://tauri.localhost`, `https://tauri.localhost`, optional `http://127.0.0.1:1421`)

### `backend.core.database`
- `NexusDatabase(path: Path)`
  - `.connect() -> ContextManager[sqlite3.Connection]` (WAL mode, FK ON, `busy_timeout=10000`, `row_factory=sqlite3.Row`)
  - `.settings() -> dict[str, Any]`
  - `.update_settings(patch: dict[str, Any]) -> dict[str, Any]`
  - `.recent_activity(limit: int = 20) -> list[dict[str, Any]]`
  - `.record_activity(conn, kind: str, summary: str) -> None`

### `backend.security.*` (Dev 3)
- `backend.security.vault`: `Vault`, `SystemVault`, `MemoryVault`, `VaultUnavailable`
- `backend.security.audit`: `append_audit(conn, *, actor, category, action, target_ref='', detail=None) -> str`, `verify_audit_chain(db) -> dict`, `emit_event(db, *, event_type, actor, summary, mission_id=None, node_id=None, detail=None) -> int`
- `backend.security.sandbox`: `PolicyDeniedError`, `SandboxResult`, `resolve_jailed_path(workspace_root, rel_path) -> Path`, `ensure_isolated_workspace(data_dir, slug) -> Path`, `run_sandboxed_python(workspace_root, argv, timeout=20.0, mem_mb=768) -> SandboxResult`, `sandbox_python_command(*args) -> list[str]`
- `backend.security.policy`:
  - `AGENT_PERMISSIONS: dict[str, frozenset[str]]`
  - `LeastPrivilegePolicy(db)`: `check_permission(agent_id, permission)`, `revoke_permission(agent_id, permission, actor='founder', reason='')`, `grant_permission(agent_id, permission, approval_id, approval_nonce)`, `list_policies() -> list[dict]`
  - `ApprovalEngine(db)`: `create_request(*, requested_by, action_type, title, description, payload, mission_id=None) -> dict`, `decide(approval_id, *, approved: bool, note='', actor='founder') -> dict`, `consume_verified(approval_id, nonce, expected_action_type, expected_payload=None) -> dict`, `list_requests(status=None) -> list[dict]`
  - `sanitize_untrusted_text(text: str) -> tuple[str, list[str]]`
  - `redact_secrets(text: str) -> str`
  - `scan_sensitive_content(text: str) -> dict[str, Any]` (`{"clean": bool, "findings": list[str], "classification": str}`)
  - `validate_corp_target_protection(target_path: Path) -> None` (raises `PolicyDeniedError` if path is inside live Corporation app/DB/repo/brain)

### `backend.inference.*` & `backend.agents.*` & `backend.arena.*` (Dev 2)
- `backend.inference.ollama_gateway.OllamaGateway(http: httpx.AsyncClient, vault: Vault)`:
  - `discover_models(settings) -> list[dict]`
  - `ollama_status(settings) -> dict` (`{"online": bool, "active": [...], "endpoint": str}`)
  - `unload_model(model_name, settings) -> bool`
  - `chat_once(model, settings, messages, system='', temperature=0.2, max_tokens=1024, num_ctx=4096, num_gpu=None, think=None, keep_alive='90s', response_format=None, timeout_seconds=120.0, cancel_event=None) -> tuple[str, dict]`
  - `embed_texts(model, settings, texts: list[str]) -> list[list[float]]`
- `backend.inference.governor.SharedComputeGovernor(db, monitor, gateway, data_dir)`:
  - `snapshot_resources() -> dict`
  - `detect_external_inference(settings) -> dict` (checks `.compute_lease.json`, Ollama `/api/ps`, `nvidia-smi`, and `larp-backend.exe` activity conservatively)
  - `plan_placement(model_name, disk_bytes, capabilities, max_context_tokens, profile, prefer_thinking, settings) -> InferencePlan`
  - `execute_chat(...) -> tuple[str, dict]` (respects cooperative lease, `WAITING_COMPUTE`, single heavyweight inference slot, emergency stop, cancel_event)
  - `unload_resident(settings) -> list[str]`
  - `set_emergency_stop(active: bool, reason: str = '') -> dict`
  - `is_emergency_stopped() -> bool`
- `backend.inference.router.IntelligenceRouter(db, governor)`:
  - `sync_models(discovered: list[dict]) -> list[dict]`
  - `select_model(role_or_profile: str, *, agent_id: str | None = None, task_signature: str = '', min_context: int = 2048, prefer_reasoning: bool = False) -> ModelChoice`
  - `record_strategy_outcome(task_signature: str, model_id: str, success: bool, failure_class: str = '') -> None`
  - `recommend_corporation_routing() -> list[dict]`
- `backend.agents.registry`:
  - `ensure_nexus_agents(db) -> list[dict]`
  - `list_agents(db) -> list[dict]`
  - `set_agent_state(db, agent_id, state, current_node_id=None, assigned_model_id=None) -> None`
- `backend.agents.runtime.AgentRuntime(db, governor, router, policy)`:
  - `run_agent_turn(*, agent_id, role_profile, system_prompt, user_prompt, mission_id=None, node_id=None, task_signature='', max_tokens=1200, require_json=False, cancel_event=None) -> dict`
- `backend.arena.evaluator.ModelArena(db, governor, router)`:
  - `list_suites() -> list[dict]`
  - `run_suite(suite_id: str, model_names: list[str] | None = None, *, use_live_ollama: bool = True, task_limit: int | None = None) -> dict`
  - `list_runs(limit: int = 30) -> list[dict]`
  - `compare_models(suite_id: str | None = None) -> dict`

### `backend.bridge.*`, `backend.brain.*`, `backend.intelligence.*` (Dev 3)
- `backend.bridge.corporation.CorporationBridge(db, config)`:
  - `discover_corporation() -> dict` (reads Corporation git HEAD/status, installed exe version, DB `user_version`, project/model/eval counts strictly read-only)
  - `import_evidence(*, include_source_snapshot: bool = False) -> dict`
  - `export_package(package_kind: str, payload: dict, approval_id: str, approval_nonce: str) -> dict`
- `backend.brain.obsidian.NexusBrain(db, config, gateway=None)`:
  - `vault_root: Path` (always `data_dir / 'LARP-Nexus-Brain'`, creates all 11 folders)
  - `write_note(folder, slug, title, content, *, lifecycle_state='Candidate', provenance='', links=None, metadata=None, modifies_model_weights=False) -> dict`
  - `index_corporation_brain_readonly() -> dict`
  - `search_notes(query: str, *, mode: str = 'hybrid', lifecycle_filter: str | None = None, limit: int = 10) -> list[dict]`
  - `list_notes() -> list[dict]`
  - `transition_state(note_id: str, new_state: str, actor: str, reason: str = '') -> dict`
- `backend.intelligence.failure_engine.FailureIntelligenceEngine(db, config)`:
  - `FAILURE_CLASSES` (exact 14 classes)
  - `classify_failure(evidence_text: str, raw_category: str = '', context: dict | None = None) -> dict`
  - `investigate_project(project_id: str, *, use_live_llm: bool = False, runtime=None) -> dict`
  - `list_investigations() -> list[dict]`
- `backend.intelligence.research_lab.ResearchLaboratory(db, config)`:
  - `create_experiment(*, title, hypothesis, sources, assumptions, limitations, baseline_code, candidate_code, agent_id='agent_prometheus') -> dict`
  - `run_experiment(experiment_id: str) -> dict`
  - `list_experiments() -> list[dict]`
- `backend.intelligence.skill_factory.SkillFactory(db, config, policy)`:
  - `ensure_seed_skills() -> list[dict]` (16 initial skills)
  - `verify_skill_independently(skill_id: str, verifier_agent_id: str = 'agent_argus') -> dict`
  - `list_skills() -> list[dict]`
- `backend.intelligence.proposals.ProposalEngine(db, config, policy, approvals)`:
  - `create_proposal(*, proposer_agent_id, title, source_version, source_commit, problem_statement, evidence, affected_files, proposed_diff, candidate_edits, expected_benefits, regression_risks, rollback_instructions, test_targets=None) -> dict`
  - `verify_proposal_isolated(proposal_id: str, *, verifier_agent_id: str = 'agent_argus') -> dict`
  - `request_founder_approval(proposal_id: str, requested_by: str = 'agent_athena') -> dict`
  - `approve_and_stage_package(proposal_id: str, approval_id: str, approval_nonce: str, actor: str = 'founder') -> dict`
  - `rollback_package(proposal_id: str, actor: str = 'founder') -> dict`
  - `list_proposals() -> list[dict]`
- `backend.intelligence.training_lab.TrainingLaboratory(db, config, approvals, policy)`:
  - `analyze_specialist_gaps(model_name: str = 'larp-engineer:v1') -> dict`
  - `prepare_dataset(name: str, items: list[dict], *, purpose: str = 'sft') -> dict`
  - `detect_training_capabilities() -> dict` (checks `LARP AI OS\training_env` read-only + GPU + Colab availability without duplicating weights)
  - `plan_training_job(*, experiment_name, dataset_id, base_model, method, execution_target='local_isolated', requested_by='agent_prometheus') -> dict`
  - `list_datasets() -> list[dict]`, `list_jobs() -> list[dict]`

### `backend.engine.task_graph.TaskGraphOrchestrator` (Dev 1)
- Coordinates ATHENA → PROMETHEUS → HEPHAESTUS → ARGUS → MNEMOS → ATHENA DAG workflows!
- `create_mission(*, title, objective, mode='SUPERVISED', mission_code='', token_budget=60000, run_async=True) -> dict`
- `run_mission(mission_id: str) -> dict` (executes DAG nodes respecting dependencies, parallel logical readiness, sequential physical GPU via `SharedComputeGovernor`, real ARGUS disagreement & bounded revision support, MNEMOS knowledge writing, ATHENA final decision & approval queuing)
- `pause_mission(mission_id)`, `resume_mission(mission_id)`, `cancel_mission(mission_id)`
- `recover_interrupted_missions() -> dict`
- `set_operating_mode(mode: str, actor: str = 'founder') -> dict`
- `get_mission_detail(mission_id: str) -> dict`
- `list_missions() -> list[dict]`

## 5. REST & WebSocket Endpoints
- `GET /api/health`
- `GET /api/dashboard`
- `GET /api/hardware`
- `WS  /api/telemetry`
- `GET /api/settings`, `PATCH /api/settings`
- `GET /api/nexus/overview`
- `GET /api/nexus/agents`, `POST /api/nexus/agents/{agent_id}/state`
- `GET /api/nexus/missions`, `POST /api/nexus/missions`, `GET /api/nexus/missions/{mission_id}`
- `POST /api/nexus/missions/{mission_id}/pause`, `POST /api/nexus/missions/{mission_id}/resume`, `POST /api/nexus/missions/{mission_id}/cancel`
- `GET /api/nexus/council/messages`, `GET /api/nexus/council/disagreements`, `GET /api/nexus/council/decisions`
- `GET /api/nexus/bridge/status`, `POST /api/nexus/bridge/import`
- `GET /api/nexus/models`, `POST /api/nexus/models/discover`, `POST /api/nexus/models/unload`
- `GET /api/nexus/arena/suites`, `POST /api/nexus/arena/run`, `GET /api/nexus/arena/runs`, `GET /api/nexus/arena/recommendations`
- `GET /api/nexus/router/policies`, `POST /api/nexus/router/recommend`
- `GET /api/nexus/failures`, `POST /api/nexus/failures/investigate`
- `GET /api/nexus/research`, `POST /api/nexus/research/experiments`, `POST /api/nexus/research/experiments/{exp_id}/run`
- `GET /api/nexus/skills`, `POST /api/nexus/skills/{skill_id}/verify`
- `GET /api/nexus/brain`, `POST /api/nexus/brain/sync`, `GET /api/nexus/brain/search`
- `GET /api/nexus/training/gaps`, `GET /api/nexus/training/datasets`, `POST /api/nexus/training/datasets`, `GET /api/nexus/training/capabilities`, `GET /api/nexus/training/jobs`, `POST /api/nexus/training/jobs`
- `GET /api/nexus/proposals`, `POST /api/nexus/proposals`, `POST /api/nexus/proposals/{id}/verify`, `POST /api/nexus/proposals/{id}/request-approval`, `POST /api/nexus/proposals/{id}/approve`, `POST /api/nexus/proposals/{id}/rollback`
- `GET /api/nexus/operations` (mode, monitor ticks, events, checkpoints)
- `POST /api/nexus/operations/mode`, `POST /api/nexus/operations/emergency-stop`, `POST /api/nexus/operations/monitor-tick`
- `GET /api/nexus/approvals`, `POST /api/nexus/approvals/{id}/decide`
- `GET /api/nexus/security/policies`, `POST /api/nexus/security/revoke`, `GET /api/nexus/security/audit`
- `GET /api/nexus/governor`
