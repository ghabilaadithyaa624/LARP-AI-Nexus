# LARP AI NEXUS v1.0.0 — Release Notes

**Release Tag:** `v1.0.0`  
**Release Date:** `2026-12-01`  
**Platform:** Windows 11 (x86_64)  
**Target Companion:** LARP AI Corporation (`LARP-AI-OS` `v1.3.0`, untouched side-by-side installation)

---

## Highlights

`LARP AI NEXUS v1.0.0` is the first complete, independent Windows desktop release of the multi-agent intelligence, verification, benchmarking, and system-improvement laboratory for `LARP AI Corporation`.

### What Was Built in v1.0.0

1. **Completely Independent Product & Windows Shell**
   - Dedicated repository (`LARP-AI-Nexus`), application ID (`com.larptech.ainexus`), single-instance Win32 mutex (`Local\LarpAiNexusDesktopInstance`), isolated `%LOCALAPPDATA%\LARP\LARP AI Nexus` data root (`nexus.sqlite3` with 39 tables + FTS5, 11-folder `LARP-Nexus-Brain`), and isolated per-user installation (`%LOCALAPPDATA%\LARP AI Nexus\`).
   - Safe side-by-side coexistence with `LARP AI Corporation` (`%LOCALAPPDATA%\Programs\LARP AI Corporation\larp-ai-os.exe`) confirmed across silent install, duplicate-launch prevention (`exit 101`), clean window teardown, uninstall, and reinstall.

2. **Five Persistent Specialist Agents & Multi-Agent Council DAG**
   - `ATHENA` (Chief Intelligence Architect), `PROMETHEUS` (Chief AI Research Scientist), `HEPHAESTUS` (Principal Systems Improvement Engineer), `ARGUS` (Independent Intelligence Auditor), and `MNEMOS` (Chief Knowledge and Learning Engineer).
   - Persistent SQLite DAG task graph (`task_graph.py`) supporting dynamic dependencies, bounded revisions, ARGUS dissent/escalation, pause/resume/cancel, checkpoint recovery, and autonomous `MonitorScheduler` ticks.
   - Completed first end-to-end live mission (`MISSION NEXUS-001` / `mission_ee261e3238d3`) across all 6 DAG nodes (`9,100` tokens, `572.7s`, `hephaestus_experiment rev=2`, ARGUS `ESCALATED` dissent, producing `DEC-NEXUS-001` for Founder review).

3. **Hardware-Safe Shared Compute Governor & Dynamic Routing**
   - Dynamic discovery of 20 installed Ollama model weights without downloads or duplication.
   - Cooperative `.compute_lease.json` awareness, `idle_warm_cache` distinction, prefiltered `2.5s`-cached Windows PEB monitoring, and RAM headroom enforcement (safely blocking `qwen2.5-coder:14b` when system RAM headroom dropped to `3,006 < 3,800 MiB`).
   - `IntelligenceRouter` enforcing sub-`1.5B` penalties (`-25.0`) on primary reasoning/coding/auditing roles and rewarding benchmark-verified models (`+12.0`).

4. **Independent Model Arena (`nexus_arena_v1`)**
   - Frozen 13-task uncontaminated benchmark across 8 models (`104` total evaluations), demonstrating genuine generalization gaps (`qwen3.5:4b` `46.15%` vs `larp-engineer:v1` `23.08%`, contrasting `93.83%` on Corp's own `v1.2-heldout` benchmark).

5. **Read-Only Corporation Bridge, Failure Intelligence, Research Lab, Skill Factory, Proposals & Training Lab**
   - Read-only SQLite bridge (`?mode=ro`) & read-only Obsidian Brain importer (`111` of `112` notes indexed).
   - 14-class `FailureIntelligenceEngine` (live sandbox reproduction `inv_f4c163c0549c` -> `APPLICATION_DEFECTS`).
   - Controlled experiment validation (`exp_7cf621676781` `VERIFIED` + negative control `exp_da61486a2f66` `FAILED`).
   - 16-category `SkillFactory` (`16/16` ARGUS-verified skills).
   - 12-stage isolated `ProposalEngine` (`prop_90d95681298f` verified in restricted sandbox `2 passed in 0.16s`).
   - Gap-first `TrainingLaboratory` (`ds_88ec0215172b` dataset + `job_ba01049129ad` QLoRA plan staged `PENDING_APPROVAL`).
   - Cryptographic SHA-256 hash-chained audit trail (`39` verified entries) & one-time nonce `ApprovalEngine`.

6. **14-View Mission-Control Desktop UI**
   - `CommandCentrePage`, `IntelligenceCouncilPage`, `LiveOperationsPage`, `CorporationBridgePage`, `ResearchLabPage`, `ModelArenaPage`, `FailureIntelligencePage`, `SkillFactoryPage`, `BrainPage`, `TrainingLabPage`, `ProposalsPage`, `SecurityApprovalsPage`, `HardwarePage`, and `SettingsPage`.

---

## Release Artifacts (`release/`)

| Artifact | Size (Bytes) | SHA-256 Checksum |
| :--- | :--- | :--- |
| `release/LARP AI Nexus.exe` | `11,931,648` | `d0e64a63b5fb743395663c88f3bcf01979bb4c398a7a214af871b231349b780f` |
| `release/LARP AI Nexus Setup.exe` | `333,391,410` (`317.95 MiB`) | `76886ff3a696e2161bbb087208a23654bd8625e7ac22acf3e219e8ce499a8cd2` |
| `release/larp-nexus-backend.exe` | `32,442,102` | `c8aba208bb403d2f6ab100328004af832baf4019271a2738e19cb146a0469d19` |
| `release/SHA256SUMS.txt` | `266` | Source checksum manifest |

---

## Installation & Upgrade Notes

- **Fresh Install:** Run `release/LARP AI Nexus Setup.exe`. Installs per-user under `%LOCALAPPDATA%\LARP AI Nexus\` with zero modifications to `LARP AI Corporation`.
- **Single-Instance Safety:** Launching a second desktop instance returns exit code `101` cleanly without spawning orphan sidecar processes.
- **Data Persistence:** Runtime database, Vault notes, datasets, and isolated proposals live under `%LOCALAPPDATA%\LARP\LARP AI Nexus\`. Uninstalling the Nexus binary package preserves user research data unless removed manually.

---

## Integration Cycle Addendum — 2026-12-01 (Not a Product Release)

This checkpoint did **not** produce a LARP AI Corporation v1.5.0 release. The three proposal payloads and Founder authorization records were not available for verification, the Corporation checkout/runtime was absent, and the release gates did not pass. No Corporation executable or installer was built; no live JSON Validator repair, matched evaluation, or ARGUS release audit was performed.

Only integration-status documentation was added to this Nexus checkout. No application source, model weights, training artifacts, or Corporation files were changed. `SHA256SUMS.txt` at the repository root records checksums for this checkpoint's documentation reports only. The historical `release/SHA256SUMS.txt` for Nexus v1.0.0 was left unchanged; its referenced binaries are not present in this checkout and it is not evidence of a Corporation v1.5.0 build.
