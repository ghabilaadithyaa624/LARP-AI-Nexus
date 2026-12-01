# Combined Regression Report — Nexus-to-Corporation Cycle

**Date:** 2026-12-01
**Scope:** Current Nexus checkout and available offline tests only
**Integration result:** **NO PROPOSAL INTEGRATION TESTED**

## Test environment

- Linux sandbox, Python 3.11.2.
- Locked dependencies from `requirements-dev.txt` installed into the ignored local `.venv`; no dependency or source changes were added to Git.
- `NEXUS_LIVE_OLLAMA` was unset. No `ollama`, `nvidia-smi`, or `rocm-smi` executable was available.
- No live Corporation repository, database, project workspace, proposal payload, or Founder authorization database was available.

## Combined offline Nexus suite

Command:

```text
env -u NEXUS_LIVE_OLLAMA .venv/bin/python -m pytest -q
```

Result: **16 passed, 1 failed, 1 skipped; exit code 1; 3.54 seconds.** This is not a green regression gate.

### Failure

`tests/test_foundation_security.py::test_path_traversal_corp_protection_sanitization_and_sandbox` expected a Windows isolation label (`win32_restricted_token` or `job_object_scrubbed`). On this Linux sandbox the actual mode was `subprocess_group_scrubbed_env`. The sandbox did exit successfully and confirmed the Nexus token was scrubbed, but the Windows-specific assertion was not met. No test or product code was weakened to hide this platform mismatch.

### Skipped test

The opt-in live Ollama / Corporation test was skipped because `NEXUS_LIVE_OLLAMA` was unset. It was intentionally not enabled: there is no Ollama runtime or Corporation checkout here, and no inference should be started without the requested host-specific resource and model checks.

## Relevant baseline checks that passed

The following existing tests were among the passing tests in the combined run; they exercise Nexus baseline behavior with isolated fixtures/mocks, **not** the three requested proposal payloads:

- `test_approval_nonce_single_use_and_payload_binding` — wrong-payload rejection, matching payload consumption, and replay rejection.
- `test_proposals_and_training_lab_safety_gates` — synthetic proposal verification/staging/rollback flow and training safety gates.
- `test_router_experimental_guard_failed_strategy_avoidance_and_arena` — mock-model routing, experimental-model guard, failure avoidance, and frozen Nexus Arena integrity.
- `test_governor_cooperative_lease_corp_detection_and_emergency_stop` — mocked resource placement, cooperative lease, and emergency-stop behavior.
- `test_corporation_readonly_bridge_and_controlled_export` — synthetic Corporation SQLite fixture opened read-only and nonce-gated export flow.

These tests provide baseline evidence for existing Nexus mechanisms. They do not prove that Proposal 1, 2, or 3 is authorized, correctly implemented, safe against the real frozen Corporation acceptance requirements, or compatible with Corporation commit `63b3c4b`.

## Requested individual and combined integration regressions

| Test level | Result | Reason |
|---|---|---|
| Proposal 1 individual regression | **NOT RUN** | No verified payload/package or Corporation source tree |
| Proposal 2 individual regression | **NOT RUN** | No verified payload/package or frozen QA import contract |
| Proposal 3 individual regression | **NOT RUN** | No verified payload/package, live QA contract, or PM planning contract |
| Combined P1 → P2 → P3 regression | **NOT RUN** | Integration order cannot be exercised without authorized staged packages and the baseline Corporation checkout |
| Current Nexus offline baseline | **PARTIAL / RED** | 16 passed, 1 Linux-vs-Windows sandbox assertion failed, 1 live test skipped |

No Corporation installer, Windows executable, frontend build, Rust build, live benchmark, or target acceptance test was run. No claim of a successful combined integration is made.