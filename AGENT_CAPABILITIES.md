# LARP AI NEXUS — Agent Capabilities & Multi-Agent Council Specification

## 1. Persistent Organizational Agent Charter

LARP AI Nexus enforces **exactly five persistent specialist agents** stored idempotently in `nexus_agents`. Each agent holds an organizational identity, explicit least-privilege capabilities, and model independence (specific local Ollama weights are dynamically routed at runtime based on Model Arena evidence and hardware capacity).

| Agent ID | Callsign | Role | Tier | Primary Authority | Core Model Routing Profile |
| --- | --- | --- | --- | --- | --- |
| `agent_athena` | **ATHENA** | Chief Intelligence Architect | 4 | Assessment, task decomposition, coordination, disagreement resolution, strategic decision & Founder escalation | `advanced_reasoning` (experimental blocked, `<1.5B` blocked) |
| `agent_prometheus` | **PROMETHEUS** | Chief AI Research Scientist | 4 | Hypothesis design, generalization failure investigation, controlled sandbox experiments, gap/dataset & evaluation design | `research_analysis` (`<1.5B` blocked) |
| `agent_hephaestus` | **HEPHAESTUS** | Principal Systems Improvement Engineer | 3 | Failure reproduction in sandbox, isolated worktree code repairs, 16-category skill authoring, rollback plans | `coding_specialist` (`<1.5B` blocked) |
| `agent_argus` | **ARGUS** | Independent Intelligence Auditor | 4 | Independent verification, leakage/contamination auditing, deterministic sandbox pytest gating, rejection/disagreement authority | `independent_auditing` (experimental blocked, `<1.5B` blocked) |
| `agent_mnemos` | **MNEMOS** | Chief Knowledge and Learning Engineer | 3 | Obsidian `LARP-Nexus-Brain` curation, read-only Corp brain indexing, citation provenance, deduplication, training dataset preparation | `admin_lightweight` / `embedding_retrieval` |

---

## 2. Multi-Agent Intelligence Council Workflow (`TaskGraphOrchestrator`)

Missions do not execute as an unstructured sequence of chat prompts. Every mission creates a persistent SQLite DAG (`research_missions`, `mission_nodes`, `mission_edges`, `mission_checkpoints`):

```mermaid
flowchart LR
  FOUNDER["Founder Objective"] --> ATHENA_A["athena_assess (ATHENA)"]
  ATHENA_A --> PROM["prometheus_research (PROMETHEUS)"]
  ATHENA_A --> HEPH["hephaestus_experiment (HEPHAESTUS)"]
  PROM --> ARGUS["argus_audit (ARGUS)"]
  HEPH --> ARGUS
  ARGUS -->|REJECT: Revision <= 2| PROM
  ARGUS -->|REJECT: Revision <= 2| HEPH
  ARGUS -->|APPROVED or ESCALATED Dissent| MNEMOS["mnemos_curate (MNEMOS)"]
  MNEMOS --> ATHENA_D["athena_decide (ATHENA)"]
  ATHENA_D -->|SUPERVISED / High-Impact| APPROVAL["Founder Approval Queue"]
```

### Runtime Safeguards in the Council Loop
- **Physical GPU Serialization, Logical Parallelism:** `prometheus_research` and `hephaestus_experiment` become `READY` concurrently after `athena_assess`, while `SharedComputeGovernor._gpu_gate` serializes physical Ollama inference calls cleanly on the 6 GB RTX 3050.
- **Adversarial Disagreements & Bounded Revisions:** `ARGUS` parses structured JSON critique verdicts (`APPROVED` vs `REJECT`). Rejections log rows in `agent_disagreements` and re-queue targeted upstream nodes up to `max_revisions=2`, preventing infinite autonomous loops. After exhaustion, unresolved dissent escalates cleanly to `ATHENA` and the Founder (`ESCALATED`).
- **Chain-of-Thought Redaction (`agent_runtime.py`):** Private `<think>...</think>` reasoning blocks are stripped before persisting `output_summary`, `council_messages`, or Brain notes, storing only concise verified conclusions and evidence references.
- **Untrusted Input Boundary:** All imported Corporation strings and repository excerpts are wrapped with per-turn random boundary nonces and system-level anti-injection instructions before reaching any LLM.
- **Separation Between Memory and Training:** `MNEMOS` explicitly tags every Brain note with `modifies_model_weights: false` and distinguishes Obsidian retrieval curation from SFT/LoRA/QLoRA parameter updates.

---

## 3. Verified Least-Privilege Permission Matrix (`permission_grants`)

| Agent | Explicitly Granted Permissions | Explicitly Forbidden / Blocked |
| --- | --- | --- |
| `agent_athena` | `mission.orchestrate`, `mission.plan`, `council.decide`, `approval.request`, `proposal.review`, `router.recommend`, `corp.read`, `brain.read`, `brain.write`, `audit.read` | `corp.write_prod`, `proposal.verify`, direct code mutation, running experimental models (`larp-engineer:v1`/`v2`) |
| `agent_prometheus` | `research.design`, `research.execute`, `experiment.run_sandbox`, `arena.evaluate`, `failure.investigate`, `training.analyze`, `training.plan`, `training.prepare_dataset`, `corp.read`, `brain.read`, `brain.write` | `corp.write_prod`, `proposal.verify`, autonomous training execution without Founder approval |
| `agent_hephaestus` | `failure.reproduce`, `patch.propose`, `skill.author`, `workspace.read`, `workspace.write_isolated`, `test.run_sandbox`, `corp.read`, `brain.read` | `proposal.verify` (cannot verify own patches), `skill.verify` (cannot verify own skills), `corp.write_prod` |
| `agent_argus` | `audit.execute`, `audit.read`, `experiment.verify`, `proposal.verify`, `skill.verify`, `security.scan`, `test.run_acceptance`, `test.run_sandbox`, `corp.read`, `brain.read` | `patch.propose`, `skill.author`, `corp.write_prod`, modifying acceptance test baselines, running experimental models |
| `agent_mnemos` | `brain.curate`, `brain.read`, `brain.write`, `brain.sync_corp_ro`, `failure.catalog`, `training.analyze`, `training.prepare_dataset`, `corp.read` | `corp.write_prod`, `proposal.verify`, claiming Markdown note edits update neural weights |

---

## 4. Engineering Skill Factory — 16 ARGUS-Verified Categories

All 16 seeded engineering skills in `SkillFactory` (`backend/intelligence/skill_factory.py`) include preconditions, explicit input/output JSON contracts, executable procedures, known limitations, provenance citations, and deterministic sandbox verification scripts executed independently by `agent_argus` (`win32_restricted_token+job_object`):

1. `python_project_init` (`skill_python_project_init`) — Package marker (`src/__init__.py`) & workspace layout
2. `cli_development` (`skill_cli_development`) — Argparse entry points & predictable exit/stderr contracts
3. `json_csv_processing` (`skill_json_csv_processing`) — Strict JSON duplicate-key detection (`object_pairs_hook`) & CSV parsing
4. `sqlite_persistence` (`skill_sqlite_persistence`) — Idempotent WAL/FK schema & reconnect verification
5. `database_transactions` (`skill_database_transactions`) — Atomic rollback-safe SQLite transactions
6. `tkinter_ttk_apps` (`skill_tkinter_ttk_apps`) — Headless-testable Tkinter/ttk controller separation
7. `gui_event_handling` (`skill_gui_event_handling`) — Thread-safe `queue.Queue` UI event dispatch
8. `windows_temp_management` (`skill_windows_temp_management`) — WinError-32 safe atomic replace & handle cleanup
9. `pytest_generation` (`skill_pytest_generation`) — Requirement-mapped subprocess/Unicode/edge-case tests
10. `static_analysis_repair` (`skill_static_analysis_repair`) — AST syntax & truncation validation before commit
11. `repository_inspection` (`skill_repository_inspection`) — Read-only AST symbol & module graph discovery
12. `git_workflows` (`skill_git_workflows`) — Non-interactive isolated worktree diff & prompt suppression
13. `dependency_verification` (`skill_dependency_verification`) — Stdlib-only compliance & hallucinated import checks
14. `documentation_generation` (`skill_documentation_generation`) — CLI-verified README usage instructions
15. `requirement_traceability` (`skill_requirement_traceability`) — Requirement-to-assertion gating
16. `model_response_validation` (`skill_model_response_validation`) — `<think>` balance, template echo & truncation guards
