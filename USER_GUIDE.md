# LARP AI NEXUS v1.0.0 — User Guide

## 1. System Requirements & Installation

- **OS:** Windows 11 (64-bit)
- **Hardware Baseline Verified:** NVIDIA RTX 3050 Laptop GPU (6 GB VRAM), 16 GB system RAM
- **Local Services:** Ollama running on `http://127.0.0.1:11434` (reuses existing local model fleet cleanly — no duplicate weights created)
- **Optional Companion:** LARP AI Corporation (`LARP-AI-OS`) installed separately (Nexus runs standalone even if Corporation is closed or uninstalled)

### Installing via Windows Installer
1. Run `release\LARP AI Nexus Setup.exe` (silent install supported with `/S`).
2. Default per-user install location: `%LOCALAPPDATA%\LARP AI Nexus\LARP AI Nexus.exe`.
3. Runtime data & Obsidian knowledge vault: `%LOCALAPPDATA%\LARP\LARP AI Nexus\` (`nexus.sqlite3`, `LARP-Nexus-Brain\`).
4. Uninstalling via **Uninstall** (`%LOCALAPPDATA%\LARP AI Nexus\uninstall.exe`) removes only Nexus binaries while preserving `LARP AI Corporation`, `LARP AI OS`, shared Ollama models, and Nexus research data.

### Running From Source (Developer Mode)
- Setup virtual environment & dependencies:
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts\Setup-Windows.ps1
  ```
- Launch sidecar + Vite desktop development UI (`http://127.0.0.1:1421`):
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts\Start-Windows.ps1 -Browser
  ```
- Launch Tauri desktop window in dev mode:
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts\Start-Windows.ps1
  ```
- Build release EXE + frozen sidecar + NSIS installer into `release/`:
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts\Build-Windows.ps1
  ```

---

## 2. Operating Modes & Founder Controls

Switch modes from the top navigation header (`Command Centre` or `Live Operations`):

| Mode | Behavior |
| --- | --- |
| `MANUAL` | Passive inspection only; agents wait for explicit Founder commands per step. |
| `SUPERVISED` | Recommended default: executes multi-agent Council DAGs with checkpointing, ARGUS audits, and mandatory Founder approval for exports, patches, and training jobs. |
| `RESEARCH` | Focuses on controlled sandbox experiments, Model Arena evaluations, and Brain curation. |
| `MONITOR` | Runs periodic lightweight background Corporation health & failure checks (zero GPU consumption). |
| `IMPROVEMENT` | Enables end-to-end Failure Investigation -> HEPHAESTUS isolated worktree patch drafting -> ARGUS verification -> Founder staging queue. |

### Emergency Stop & Mission Controls
- **Emergency Stop** in the top shell bar latches `operating_state.emergency_stop`, immediately pre-empting active GPU inference and blocking new dispatches until reset.
- Active missions in `Command Centre` / `Live Operations` support **Pause**, **Resume** (resuming from SQLite checkpoints), and **Cancel**.

---

## 3. Core Workflows Across the 14 Views

1. **Command Centre:** View active operating mode, agent operational states, summary telemetry, and launch new Multi-Agent Research Missions (`Ctrl+K` quick command palette jumps to any view).
2. **Corporation Connection:** Click **Discover** to inspect `LARP-AI-OS` version, Git commit, database status, brain vault, and `training_env` strictly read-only. Click **Import Evidence** to sync Corporation projects, benchmarks, and optional read-only source snapshots.
3. **Model Arena:** Discover all installed Ollama models dynamically and execute `nexus_arena_v1` (13 capabilities) or targeted capability subsets. Inspect capability deltas between `larp-engineer:v1`/`v2` and general-purpose models, plus advisory Corporation routing recommendations.
4. **Failure Intelligence:** Select imported failed projects (e.g. `proj_b9cd9918bf`) to classify across the 14-class taxonomy, inspect source read-only, compare `v1.2.1` fixes vs remaining bugs, and reproduce failures safely in Nexus's isolated sandbox.
5. **Research Laboratory:** Author hypotheses with required sources, assumptions, and limitations; run baseline vs candidate code inside the Win32 restricted sandbox. Failing candidates stay `FAILED` cleanly (`VERIFIED` requires clean execution + ARGUS sign-off).
6. **Engineering Skill Factory:** Browse all 16 verified engineering skill categories, inspect contracts/procedures/known limitations, or re-run independent ARGUS sandbox verification.
7. **Organizational Brain:** Open `%LOCALAPPDATA%\LARP\LARP AI Nexus\LARP-Nexus-Brain` directly in Obsidian, index `LARP-Corporation-Brain` read-only (disputed notes excluded from default retrieval), search via FTS5/hybrid retrieval, and transition note lifecycle states (`Candidate` -> `Review required` -> `Verified` -> `Approved` / `Disputed`).
8. **Improvement Proposals (12-Stage Pipeline):** Author isolated patches (`HEPHAESTUS`) -> **Verify Isolated Worktree** (`ARGUS` runs security scan + pytest in isolated copy) -> **Request Approval** -> Founder approves in **Approvals & Security** to receive single-use nonce -> paste Approval ID + single-use nonce to **Approve & Stage** export package (`Rollback` available if needed).
9. **Training Laboratory:** Mandatory gap-first workflow: run **Analyze Gaps** -> prepare secret-scanned, deduplicated, disjoint `train`/`val`/`test` dataset (`prepare_dataset`) -> plan LoRA/QLoRA/SFT/DPO job (`PENDING_APPROVAL` until Founder signs off).
10. **Approvals & Security / Hardware Monitor / Settings:** Manage Founder approval signatures (one-click Approve mints single-use payload-bound nonce), toggle agent RBAC permissions, verify the SHA-256 hash chain, monitor live RTX 3050 GPU/VRAM/RAM + `.compute_lease.json` status, and configure loopback endpoints.
