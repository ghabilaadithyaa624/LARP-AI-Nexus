# Live Project Comparison

**Date:** 2026-12-01
**Requested evaluation:** Fresh, independent, matched Corporation project-level comparison
**Result:** **NOT RUN — NO LIVE PROJECT, CONTRACT, OR INFERENCE RUNTIME AVAILABLE**

## Comparison result

| Measure | Baseline Corporation project | Integrated Corporation project | Contractual denominator |
|---|---:|---:|---:|
| Live project runs | 0 | 0 | Not available |
| Frozen requirements evaluated | 0 | 0 | Not available |
| Acceptance tests passed | Not measured | Not measured | Not available |
| Independent QA verdicts | 0 | 0 | Not available |
| Model-level matched trials | 0 | 0 | Not available |

No scores, pass rates, latency figures, or readiness percentage are reported. Without the live source, frozen requirements, and matched test procedure, a numerical comparison would be fabricated.

## Why historical results are not reused

The existing `MODEL_ARENA_REPORT.md` and v1.0.0 release documents contain historical Nexus Arena figures and Corporation benchmark summaries from earlier work. They are not fresh matched evaluations of the requested integration, do not cover the unavailable current project contract, and cannot be presented as current before/after results. The `tests/conftest.py` JSON Validator data is explicitly synthetic and is not a contract denominator.

## Model candidates and safety status

| Candidate | Requested role | This-session evidence |
|---|---|---|
| `qwen3.5:4b` | Initial general-purpose candidate, subject to task evaluation and resource admission | Not discovered or evaluated live; no Ollama service available |
| `granite3.3:2b` / Granite 3.3 2B | Lightweight candidate for suitable tasks, subject to task evaluation and resource admission | Not discovered or evaluated live; no Ollama service available |
| LARP Engineer v1 | Experimental only | Not loaded or promoted |
| LARP Engineer v2 | Preserve rejection status | No status mutation; live Corporation record unavailable |
| LARP Engineer v3 | Do not train | No training run or job created |

The existing Nexus routing and governor tests use mocked model inventories and mocked hardware. Those tests passed in the offline suite, but do not confirm the requested candidates, current hardware fit, or live hardware-aware escalation on the target Windows host.

## Required method when live evidence is available

A valid follow-up comparison must use the same Corporation project, immutable baseline commit, frozen requirement set, test environment, task prompts, output constraints, and measurement rules before and after integration. Report per-requirement outcomes against the original denominator; keep QA criteria independent from product acceptance; use fresh trials; disclose model/version and resource telemetry; and have ARGUS review the raw results independently. No such evaluation was possible in this workspace.