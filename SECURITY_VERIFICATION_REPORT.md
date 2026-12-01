# LARP AI NEXUS v1.0.0 — Security & Governance Verification Report

## 1. Security Posture Summary

LARP AI Nexus operates under a default-deny, loopback-only, human-governed security model engineered specifically to ensure that autonomous AI research, experimentation, code patching, and dataset preparation can never compromise the host operating system or mutate LARP AI Corporation production assets.

**Overall Security Verification Status:** **VERIFIED (`PASS`)** across static review, cryptographic audit verification, automated security unit tests, frozen sidecar tests, and packaged Windows E2E tests.

---

## 2. Implemented & Verified Security Controls

### 2.1 Transport, Authentication & CORS Isolation
- **Loopback Binding Only (`127.0.0.1:0`):** `backend/serve.py` explicitly binds sockets to `127.0.0.1` (`proxy_headers=False`, `server_header=False`). No network interfaces or external LAN ports are opened.
- **Session Ephemeral Bearer Authentication:** On every desktop launch, `src-tauri/src/main.rs` generates a fresh 256-bit cryptographically random session token (`getrandom`) passed via `NEXUS_API_TOKEN` environment variable (never persisted to disk or CLI args).
- **Constant-Time Verification:** `backend/api/dependencies.py` verifies `Authorization: Bearer <token>` on every HTTP request and WebSocket upgrade (`/ws/hardware`, `/api/nexus/ws`) using `hmac.compare_digest`. Both unauthenticated `/api/health` and `/api/nexus/overview` requests deterministically return HTTP `401 Unauthorized` (verified in both offline integration checks and frozen sidecar `scripts/smoke_sidecar.py` + `tests/test_packaged_windows_e2e.mjs`).
- **Strict CORS & TrustedHost:** Only Tauri origins (`http://tauri.localhost`, `https://tauri.localhost`, `tauri://localhost`) and explicit `NEXUS_DEV_ORIGIN` (`http://127.0.0.1:1421`) are permitted; `TrustedHostMiddleware` restricts `Host` headers to `127.0.0.1`.
- **Payload Boundedness & Transfer-Encoding Guard:** `app.py` middleware rejects chunked `Transfer-Encoding` (`411`), caps normal writes (`MAX_REQUEST_BYTES`), and bounds training dataset uploads (`MAX_DATASET_BYTES`), returning `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.
- **Swagger/OpenAPI Disabled:** `docs_url=None`, `redoc_url=None`, `openapi_url=None` prevent unauthenticated API surface enumeration.

### 2.2 Strict Corporation Non-Mutation & Read-Only Boundary
- **SQLite `mode=ro` Enforcement:** Every Corporation DB reader (`backend/bridge/corporation.py`, `backend/engine/monitor_daemon.py`, `backend/intelligence/failure_engine.py`, `backend/intelligence/training_lab.py`) opens `workspace.sqlite3` strictly via SQLite URI `?mode=ro`.
- **Protected Write Path Guard (`validate_corp_target_protection`):** Resolves canonical paths (`Path.resolve()`) and raises `PolicyDeniedError` (`403`) if any write target, proposal file edit, export directory, or worktree overlaps `LARP-AI-OS`, `LARP AI OS`, `LARP AI Corporation`, or `claude-obsidian` paths.
- **Protected Governance/Security Targets in Proposal Engine:** Proposals targeting governance, security, approval, or acceptance paths (`backend/lcie/governance.py`, `backend/security/*`, etc.) are blocked immediately at authoring time (`test_proposals_and_training_lab_safety_gates`).

### 2.3 Least-Privilege RBAC & Separation of Duties
- **`LeastPrivilegePolicy` (`backend/security/policy.py`):** Maps fine-grained capability permissions per agent (`agent_athena`, `agent_prometheus`, `agent_hephaestus`, `agent_argus`, `agent_mnemos`).
  - `agent_hephaestus` cannot invoke `proposal.verify` or `skill.verify` (prevents self-approval of code patches or skills).
  - `agent_argus` cannot invoke `patch.propose` or `skill.author`.
  - No agent holds `corp.write_prod`.
- **Runtime Permission Revocation & Nonce-Gated Re-Grant:** Founder revocations take effect immediately; re-granting revoked permissions requires a verified Founder approval request + cryptographic nonce (`test_least_privilege_separation_and_revocation`).

### 2.4 Cryptographic Single-Use Founder Approval Nonces
- **`ApprovalEngine` (`backend/security/policy.py`):**
  1. Creating a request (`create_request`) stores `payload_json` and canonical `payload_sha256` with `status='PENDING'` and **does not mint or disclose an active nonce before Founder approval**.
  2. When the Founder approves (`decide(..., approved=True)`), a single-use 24-byte `secrets.token_urlsafe` nonce is generated, its SHA-256 hash (`nonce_hash`) is stored (plaintext is never persisted in SQLite), and the nonce is returned once to the approving UI/caller.
  3. Consumption (`consume_verified`) validates `status == 'APPROVED'`, `consumed == 0`, matching `action_type`, exact canonical `payload_sha256` (`hmac.compare_digest`), and constant-time `nonce_hash` digest before atomically marking `consumed = 1` (`STATUS='CONSUMED'`). Replay or payload-tampering attempts raise `PolicyDeniedError`.

### 2.5 Isolated Sandboxed Execution (`backend/security/sandbox.py`)
- **Win32 Restricted Token + Job Object (`win32_restricted_token+job_object`):** Subprocess research experiments, failure reproductions, ARGUS skill verifications, and isolated worktree pytests execute inside jailed workspace directories with `resolve_jailed_path()` traversal blocking, minimal scrubbed environment (`SYSTEMROOT`, `PATH`, sanitized temp), and `CREATE_NO_WINDOW`.
- **Package/Import Safety:** Proposals and candidate code reject unsafe execution patterns and cannot bypass the jail via `..` path traversal (`test_path_traversal_corp_protection_sanitization_and_sandbox`).

### 2.6 Local-Only AI Gateway & Prompt Injection / Leakage Defense
- **Local Model Enforcement (`remote_ollama_model`):** `OllamaGateway` blocks `-cloud`, `:cloud`, and remote endpoint tags, forcing strictly local Ollama loopback execution (`test_gateway_rejects_cloud_models`).
- **Prompt Sanitization (`redact_secrets`, XML Boundary Wrapping):** `AgentRuntime` wraps untrusted Corporation text in nonce-tagged XML containers; `Brain` & `CorporationBridge` redact bearer tokens, API keys (`sk-*`), and credentials before storing notes or export bundles.
- **Anti-Leakage Training & Benchmark Gates:**
  - `TrainingLaboratory.prepare_dataset()` blocks datasets containing leaked secret patterns (`PolicyDeniedError`), deduplicates exact/near-duplicate prompts, and splits examples grouped by prompt family (`overlap_count=0`).
  - `ModelArena` computes frozen SHA-256 suite integrity (`FROZEN_SUITE_SHA256`) and embeds unique canary strings per task to flag memorization/contamination automatically.

### 2.7 Tamper-Evident SHA-256 Audit Chain (`backend/security/audit.py`)
- Every sensitive action (mission lifecycle, permission change, approval creation/decision/consumption, proposal verification/staging/rollback, dataset preparation, skill verification, bridge export) appends a hash-linked entry (`prev_hash` + `entry_hash`) starting from `"GENESIS"`.
- Tampering with any row (`test_audit_log_hash_chain_detects_tampering`) causes `verify_audit_chain()` to fail immediately and pinpoint the tampered `seq`.
- Live production DB audit verification confirmed `valid: true` across **33+ live entries**.
