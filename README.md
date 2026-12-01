# LARP AI NEXUS `v1.0.0`

**Independent Multi-Agent Intelligence, Research, Verification & System Improvement Laboratory**  
Companion Intelligence Authority for **LARP AI Corporation** (`LARP-AI-OS`) on Windows 11.

---

## Overview

**LARP AI NEXUS** is a completely separate, standalone Windows 11 desktop application built to investigate, benchmark, verify, and improve the intelligence, reasoning quality, engineering skills, organizational knowledge, and model routing of **LARP AI Corporation**—without ever merging with, mutating, or compromising the production Corporation codebase or database.

### Core Guarantees
- **Strict Separation:** Independent repository (`LARP-AI-Nexus`), identifier (`com.larptech.ainexus`), Win32 mutex (`Local\LarpAiNexusDesktopInstance`), install path (`%LOCALAPPDATA%\LARP AI Nexus\`), database (`%LOCALAPPDATA%\LARP\LARP AI Nexus\nexus.sqlite3`), Obsidian Knowledge Vault (`LARP-Nexus-Brain`), and local HTTP/SSE sidecar (`larp-nexus-backend.exe`).
- **Zero Unapproved Production Mutations:** Reads Corporation SQLite strictly read-only (`?mode=ro`) and indexes Corporation Brain notes without writing back. Every strategic decision, patch proposal, and QLoRA job requires explicit Founder approval via single-use SHA-256 nonces minted at approval time (`ApprovalEngine`).
- **Hardware-Respectful Local Inference:** Dynamically discovers all 20 installed Ollama models with zero downloads or duplicate weights, enforces cooperative compute leasing (`.compute_lease.json`) and RAM/VRAM limits on `NVIDIA RTX 3050 6 GB / 16 GB RAM`, and cleanly blocks unsafe placements (e.g., `14B` models at low RAM headroom).

---

## Five-Agent Intelligence Council

| Agent ID | Role | Primary Authority |
| :--- | :--- | :--- |
| `ATHENA` | Chief Intelligence Architect | Strategic synthesis, mission decomposition, evidence-based arbitration |
| `PROMETHEUS` | Chief AI Research Scientist | Controlled experiments, generalization diagnostics, synthetic data & prompt studies |
| `HEPHAESTUS` | Principal Systems Improvement Engineer | Read-only defect analysis, isolated sandbox patch generation, 16-category Skill Factory |
| `ARGUS` | Independent Intelligence Auditor | Uncontaminated adversarial review, deterministic test verification, dissent escalation |
| `MNEMOS` | Chief Knowledge and Learning Engineer | Obsidian Brain indexing, contradictory-note detection, provenance & dataset curation |

All missions run on a persistent SQLite task DAG (`task_graph.py`) with dynamic dependencies, bounded revisions, checkpoint recovery, pause/resume/cancel controls, and tamper-evident audit logging (`verify_audit_chain`).

---

## Key Capabilities Implemented in v1.0.0

- **14-View Mission-Control Desktop UI (`apps/desktop`):** Tauri v2 + React TypeScript UI covering `CommandCentrePage`, `IntelligenceCouncilPage`, `LiveOperationsPage`, `CorporationBridgePage`, `ResearchLabPage`, `ModelArenaPage`, `FailureIntelligencePage`, `SkillFactoryPage`, `BrainPage`, `TrainingLabPage`, `ProposalsPage`, `SecurityApprovalsPage`, `HardwarePage`, and `SettingsPage`.
- **Independent Model Arena (`nexus_arena_v1`):** Frozen 13-task uncontaminated suite benchmarking 8 local Ollama models side by side (`qwen3.5:4b` `46.15%`, `qwen3:1.7b` `23.08%`, `larp-engineer:v1` `23.08%`, `larp-engineer:v2` `15.38%`, `qwen2.5:3b` `15.38%`, `qwen3:0.6b` `7.69%`, `llama3.2:3b` `7.69%`, `deepseek-r1:1.5b` `0.0%`).
- **14-Class Failure Intelligence Engine:** Imports failed projects, reproduces defects in isolated sandboxes (`inv_f4c163c0549c`), and feeds verified fixes into proposals and training gaps.
- **Controlled Research & 16-Category Skill Factory:** Verified experimental methodology with negative controls (`exp_7cf621676781` `VERIFIED`, `exp_da61486a2f66` `FAILED`) and `16/16` ARGUS-verified reusable skills.
- **Isolated Proposal & Training Laboratories:** Verified sandbox code patches (`prop_90d95681298f`) and gap-first dataset/QLoRA staging (`ds_88ec0215172b`, `job_ba01049129ad`) held strictly behind Founder approval gates.

---

## Release Artifacts (`release/`)

- `release/LARP AI Nexus Setup.exe` — NSIS Windows Installer (`333,391,410` B)
- `release/LARP AI Nexus.exe` — Standalone Tauri Desktop Host (`11,931,648` B)
- `release/larp-nexus-backend.exe` — PyInstaller Python FastAPI Sidecar (`32,442,102` B)
- `release/SHA256SUMS.txt` — Verified SHA-256 manifest

---

## Quickstart

### End Users (Windows 11 Installer)
1. Run `release\LARP AI Nexus Setup.exe`.
2. Launch **LARP AI Nexus** from the Start Menu or `%LOCALAPPDATA%\LARP AI Nexus\LARP AI Nexus.exe`.
3. Confirm sidecar health in the Hardware / Command Centre view, import Corporation state via **Corporation Bridge**, or launch missions in **Intelligence Council**.

### Developers (Local Source Run & Build)
- **Setup & Dev Launch:** Run `scripts/Setup-Windows.ps1`, `scripts/dev.py`, or `scripts/Start-Windows.ps1`.
- **Release Packaging:** Run `powershell -File scripts/Build-Windows.ps1` (builds PyInstaller sidecar + Tauri NSIS bundle and updates `release/SHA256SUMS.txt`).
- **Offline Verification:**
  - `.venv\Scripts\pytest.exe tests -rs -q`
  - `npm --prefix apps/desktop test`
  - `cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml --locked --offline`

---

## Companion Documentation Index

- [ARCHITECTURE.md](ARCHITECTURE.md) — System architecture, SQLite schema, DAG, and isolation model
- [INTERFACE_CONTRACT.md](INTERFACE_CONTRACT.md) — Internal & desktop/sidecar API contracts
- [CORPORATION_INTEGRATION.md](CORPORATION_INTEGRATION.md) — Read-only bridge & export bundle specification
- [AGENT_CAPABILITIES.md](AGENT_CAPABILITIES.md) — Five-agent mandates, routing rules, and Model Arena evidence
- [SECURITY_VERIFICATION_REPORT.md](SECURITY_VERIFICATION_REPORT.md) — Loopback auth, nonce approvals, path guards, audit chain
- [RESOURCE_GOVERNOR_REPORT.md](RESOURCE_GOVERNOR_REPORT.md) — 6 GB VRAM / 16 GB RAM governor, leases, PEB telemetry
- [MODEL_ARENA_REPORT.md](MODEL_ARENA_REPORT.md) — 13-task uncontaminated `nexus_arena_v1` benchmark results
- [FIRST_RESEARCH_MISSION.md](FIRST_RESEARCH_MISSION.md) — `MISSION NEXUS-001` execution & ARGUS dissent trace
- [FINAL_TEST_REPORT.md](FINAL_TEST_REPORT.md) — Complete test, E2E, installer, and binary integrity results
- [OPERATIONAL_READINESS_REPORT.md](OPERATIONAL_READINESS_REPORT.md) — Production companion Go/No-Go readiness scorecard
- [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) — Honest technical limitations, quotas, and deferred GPU items
- [RELEASE_NOTES.md](RELEASE_NOTES.md) — `v1.0.0` changelog, artifacts, and SHA-256 checksums
- [USER_GUIDE.md](USER_GUIDE.md) — Operator guide for all 14 UI views and approval flows
