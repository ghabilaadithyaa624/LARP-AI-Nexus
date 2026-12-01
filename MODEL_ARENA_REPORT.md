# LARP AI NEXUS v1.0.0 — Model Arena Evaluation Report

## 1. Evaluation Methodology (`nexus_arena_v1`)

To establish an objective, leakage-resistant capability baseline free from synthetic training templates, `ModelArena` evaluated **8 local Ollama models** on the frozen **13-capability `nexus_arena_v1`** suite (`FROZEN_SUITE_SHA256` verified cleanly before every run; zero external downloads).

Each task is deterministically graded in an isolated sandbox or strict structural validator across 13 distinct capabilities:
`logical_reasoning`, `mathematical_reasoning`, `planning`, `code_generation`, `code_repair`, `repository_understanding`, `multi_file_engineering`, `structured_tool_calls`, `requirement_extraction`, `independent_code_review`, `error_recovery`, `context_utilization`, and `instruction_following`.

---

## 2. Full 13-Capability Comparative Rankings (`nexus_arena_v1`, Uncontended Live Runs)

| Rank | Model | Params / Quant | Type | Passed | Composite Score | Avg Speed | Peak VRAM | Key Observations |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **1** | `qwen3.5:4b` | `4.2B Q4_K_M` | General (`Apache-2.0`) | **6 / 13** | **46.15%** | `34.41 tok/s` | `4,228 MiB` | Passed `planning`, `code_repair`, `structured_tool_calls`, `requirement_extraction`, `context_utilization`, `instruction_following` |
| **2** | `qwen3:1.7b` | `2.0B Q4_K_M` | General (`Apache-2.0`) | **3 / 13** | **23.08%** | `70.14 tok/s` | `4,232 MiB` | Passed `planning`, `structured_tool_calls`, `requirement_extraction`; fastest non-experimental supervisor candidate |
| **3** | `larp-engineer:v1` | `1.5B Q8_0` | **Specialist** (Experimental) | **3 / 13** | **23.08%** | `61.62 tok/s` | `2,649 MiB` | Passed `planning`, `structured_tool_calls`, `requirement_extraction`; failed all coding (`code_generation`, `code_repair`, `multi_file_engineering`, `repository_understanding`, `error_recovery`) & reasoning tasks |
| **4** | `larp-engineer:v2` | `1.5B Q8_0` | **Specialist** (Experimental) | **2 / 13** | **15.38%** | `63.35 tok/s` | `2,681 MiB` | Passed `planning`, `structured_tool_calls`; regressed on `requirement_extraction` vs `v1`; leakage note recorded after prior exposure |
| **5** | `qwen2.5:3b` | `3.1B Q4_K_M` | General (`Qwen Research`) | **2 / 13** | **15.38%** | `52.27 tok/s` | `2,974 MiB` | Passed `planning`, `structured_tool_calls`; struggled on multi-constraint JSON & strict formatting |
| **6** | `qwen3:0.6b` | `751.63M Q4_K_M` | Nano General (`Apache-2.0`) | **1 / 13** | **7.69%** | `138.55 tok/s` | `1,393 MiB` | High throughput but only passed `planning`; rightly barred from reasoning leadership |
| **7** | `llama3.2:3b` | `3.2B Q4_K_M` | General (`Llama 3.2`) | **1 / 13** | **7.69%** | `48.74 tok/s` | `2,958 MiB` | Only passed `planning`; failed strict JSON tool call schema & code checks |
| **8** | `deepseek-r1:1.5b` | `1.8B Q4_K_M` | Reasoning Distill (`MIT`) | **0 / 13** | **0.00%** | `87.21 tok/s` | `1,708 MiB` | Consumed large eval counts (`12,591` tok across 13 tasks) with verbose unformatted prose violating strict JSON schemas |

---

## 3. Specialist (`larp-engineer:v1` / `v2`) vs General-Purpose Baseline Findings

Comparing Corporation's historical `v1.2-heldout` benchmark against independent Nexus `nexus_arena_v1` evidence reveals the core generalization gap:
1. **Benchmark-vs-Production Divergence:** In Corporation's imported `v1.2-heldout` run (`eval_dfffe66dd1ca`), `larp-engineer:v1` scored **`0.9383` (`93.83%`)**, and in `eval_a94ec7cdcefd` scored **`0.9438` (`94.38%`)**, while `larp-engineer:v2` scored `0.566` (`56.6%`). Yet on Nexus's independent held-out multi-capability suite (`nexus_arena_v1`), **`larp-engineer:v1` scored `23.08%` (`3/13`) and `v2` scored `15.38%` (`2/13`)** — half or less of **`qwen3.5:4b` (`46.15%`, `6/13`)**.
2. **Capabilities Where `larp-engineer:v1` Lags `qwen3.5:4b` (`-100.0` Delta Each):**
   - `code_repair`: `v1 = 0.0` vs `qwen3.5:4b = 100.0`
   - `context_utilization`: `v1 = 0.0` vs `qwen3.5:4b = 100.0`
   - `instruction_following`: `v1 = 0.0` vs `qwen3.5:4b = 100.0`
3. **Failure Modes Observed Directly in `arena_results` (`larp-engineer:v1`):**
   - **`t11_error_recovery` / `t13_instruction_following`:** Emitted single-line flattened text or malformed hex widths (`HASH_HINT: 12345678` on single line vs 4 required lines) and unparseable JSON wrappers.
   - **`t04_code_generation` / `t05_code_repair` / `t07_multi_file_engineering`:** Syntax errors (`import dataclasses\\n\\nd @dataclass...` typo!) and Python assertion failures in sandboxed tests.
   - **`t06_repository_understanding` / `t10_independent_code_review`:** Missed multi-file causal defects (`unit=False, key=False`) and produced fewer than 3 valid actionable audit findings (`Expected at least 3 audit findings`).

---

## 4. Advisory Corporation Routing Recommendations (`advisory_only: true`)

Based strictly on measured `nexus_arena_v1` scores and hardware constraints (`ExperimentalBlocked` for reasoning/auditing roles, `<1.5B` blocked from primary leadership):

| Corporation Role | Nexus Profile | Recommended Primary Model | Recommended Supervisor | Score | Basis |
| --- | --- | --- | --- | --- | --- |
| `emp_ceo` (CEO) | `advanced_reasoning` | **`qwen3.5:4b`** | `qwen3:1.7b` | `81.549` | `arena_measured` |
| `emp_cto` (CTO) | `advanced_reasoning` | **`qwen3.5:4b`** | `qwen3:1.7b` | `81.549` | `arena_measured` |
| `emp_rd_director` | `research_analysis` | **`qwen3.5:4b`** | `qwen3:1.7b` | `83.409` | `arena_measured` |
| `emp_pm` | `research_analysis` | **`qwen3.5:4b`** | `qwen3:1.7b` | `68.409` | `arena_measured` |
| `emp_qa` | `independent_auditing` | **`qwen3.5:4b`** | `qwen3:1.7b` | `71.884` | `arena_measured` |
| `emp_swe` | `coding_specialist` | **`qwen3.5:4b`** | `qwen3:1.7b` | `41.191` | `arena_measured` |
| `emp_km` | `admin_lightweight` | **`qwen3.5:4b`** | `qwen3:1.7b` | `68.985` | `arena_measured` |

All recommendations remain strictly non-mutating advisories requiring explicit Founder sign-off before any configuration change in `LARP-AI-OS`.
