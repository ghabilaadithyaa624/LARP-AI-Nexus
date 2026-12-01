"""Model Arena evaluation engine executing deterministic sandboxed 13-capability suites."""
from __future__ import annotations

import inspect
import json
import re
import time
import uuid
from collections.abc import Callable
from typing import Any

from backend.arena.suites import (
    FROZEN_SUITE_SHA256,
    NEXUS_ARENA_V1_ID,
    compute_suite_sha256,
    ensure_arena_suites,
    verify_task_output,
)
from backend.core.database import NexusDatabase
from backend.inference.governor import SharedComputeGovernor
from backend.inference.router import IntelligenceRouter

_THINK_BLOCK_RE = re.compile(r"<think>.*?(?:</think>|$)", re.IGNORECASE | re.DOTALL)

_REASONING_BUCKET = (
    "logical_reasoning",
    "mathematical_reasoning",
    "context_utilization",
    "requirement_extraction",
)
_CODING_BUCKET = (
    "code_generation",
    "code_repair",
    "repository_understanding",
    "multi_file_engineering",
    "error_recovery",
)
_AUDITING_BUCKET = (
    "independent_code_review",
    "context_utilization",
    "instruction_following",
)
_PLANNING_BUCKET = (
    "planning",
    "structured_tool_calls",
    "requirement_extraction",
)
_ADMIN_BUCKET = (
    "instruction_following",
    "structured_tool_calls",
    "requirement_extraction",
)


def _strip_cot(text: str) -> str:
    return _THINK_BLOCK_RE.sub("", text or "").strip()


def _bucket_avg(cap_scores: dict[str, float], keys: tuple[str, ...]) -> float:
    vals = [cap_scores[k] for k in keys if k in cap_scores]
    return round(sum(vals) / len(vals), 2) if vals else 0.0


class ModelArena:
    """Runs frozen sandbox-verified evaluations and produces evidence-backed model rankings."""

    def __init__(
        self,
        db: NexusDatabase,
        governor: SharedComputeGovernor,
        router: IntelligenceRouter,
    ) -> None:
        self.db = db
        self.governor = governor
        self.router = router
        ensure_arena_suites(self.db)

    def list_suites(self) -> list[dict[str, Any]]:
        """List available frozen evaluation suites and integrity/exposure metadata."""
        suites = ensure_arena_suites(self.db)
        summary: list[dict[str, Any]] = []
        for s in suites:
            summary.append(
                {
                    "id": s["id"],
                    "version": s["version"],
                    "title": s["title"],
                    "description": s["description"],
                    "suite_sha256": s["suite_sha256"],
                    "is_frozen": s["is_frozen"],
                    "exposed_count": s["exposed_count"],
                    "task_count": s["task_count"],
                    "capabilities": s["capabilities"],
                    "integrity_ok": s["integrity_ok"],
                    "created_at": s["created_at"],
                }
            )
        return summary

    def list_runs(self, limit: int = 30) -> list[dict[str, Any]]:
        """Return recent Model Arena evaluation runs with parsed capability scores."""
        safe_limit = max(1, min(int(limit), 200))
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM arena_runs ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
        runs: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["capability_scores"] = json.loads(item.pop("capability_scores_json", "{}") or "{}")
            item["contaminated"] = bool(item.get("contaminated"))
            item["first_attempt_success"] = round(
                item["first_attempt_passes"] / max(1, int(item.get("task_count") or 1)),
                4,
            )
            runs.append(item)
        return runs

    async def run_suite(
        self,
        suite_id: str = NEXUS_ARENA_V1_ID,
        model_names: list[str] | None = None,
        *,
        use_live_ollama: bool = True,
        task_limit: int | None = None,
        mock_runner: Callable[[dict[str, Any], str], Any] | None = None,
    ) -> dict[str, Any]:
        """Run a frozen Arena suite against one or more models and persist deterministic results."""
        if not use_live_ollama and mock_runner is None:
            raise ValueError(
                "mock_runner is required when use_live_ollama=False; refusing to fabricate benchmark scores."
            )

        ensure_arena_suites(self.db)
        with self.db.connect() as conn:
            suite_row = conn.execute(
                "SELECT * FROM arena_suites WHERE id = ?",
                (suite_id,),
            ).fetchone()
        if suite_row is None:
            raise KeyError(f"Unknown arena suite '{suite_id}'.")

        all_tasks = json.loads(suite_row["tasks_json"] or "[]")
        selected_tasks = all_tasks[:task_limit] if (task_limit is not None and task_limit > 0) else all_tasks
        suite_sha_ok = (
            suite_id == NEXUS_ARENA_V1_ID
            and suite_row["suite_sha256"] == FROZEN_SUITE_SHA256
            and compute_suite_sha256(all_tasks) == FROZEN_SUITE_SHA256
            and int(suite_row["is_frozen"]) == 1
        )

        with self.db.connect() as conn:
            if model_names is None:
                avail_rows = conn.execute(
                    """SELECT model_name FROM model_registry
                       WHERE available = 1 AND is_embedding = 0
                       ORDER BY model_name ASC"""
                ).fetchall()
                targets = [str(r["model_name"]) for r in avail_rows]
            else:
                targets = [str(m).strip() for m in model_names if str(m).strip()]

        if not targets:
            raise ValueError("No target generative models specified or available in model_registry.")

        completed_runs: list[dict[str, Any]] = []
        for model_name in targets:
            with self.db.connect() as conn:
                reg_row = conn.execute(
                    "SELECT * FROM model_registry WHERE model_name = ? OR id = ? LIMIT 1",
                    (model_name, model_name),
                ).fetchone()
                if reg_row is None:
                    raise ValueError(f"Model '{model_name}' not found in model_registry.")
                if int(reg_row["is_embedding"]) == 1:
                    raise ValueError(f"Embedding model '{model_name}' cannot run generative Arena suites.")
                resolved_model_name = str(reg_row["model_name"])
                is_experimental = int(reg_row["is_experimental"]) == 1

                # Read exposure count before incrementing for anti-contamination auditing.
                exp_row = conn.execute(
                    "SELECT exposed_count FROM arena_suites WHERE id = ?",
                    (suite_id,),
                ).fetchone()
                prior_exposed = int(exp_row["exposed_count"]) if exp_row else 0
                conn.execute(
                    "UPDATE arena_suites SET exposed_count = exposed_count + 1 WHERE id = ?",
                    (suite_id,),
                )

                run_id = f"run_{uuid.uuid4().hex[:16]}"
                conn.execute(
                    """INSERT INTO arena_runs(
                        id, suite_id, model_name, status, task_count
                    ) VALUES (?, ?, ?, 'RUNNING', ?)""",
                    (run_id, suite_id, resolved_model_name, len(selected_tasks)),
                )

            run_wall_start = time.monotonic()
            passed_count = 0
            first_attempt_passes = 0
            total_prompt_tokens = 0
            total_eval_tokens = 0
            latencies: list[float] = []
            tps_values: list[float] = []
            peak_ram_mb = 0
            peak_vram_mb = 0
            failures = 0
            cap_scores: dict[str, float] = {}
            leakage_notes: list[str] = []

            if not suite_sha_ok:
                leakage_notes.append("Suite integrity check failed (unfrozen or modified tasks_json).")
            if is_experimental and prior_exposed > 0:
                leakage_notes.append(
                    f"Experimental model evaluated after {prior_exposed} prior suite exposure(s); verify training isolation."
                )

            for task in selected_tasks:
                task_id = str(task["task_id"])
                capability = str(task["capability"])
                canary = str(task.get("canary") or "")
                raw_output = ""
                metrics: dict[str, Any] = {}
                exec_error = ""

                try:
                    if use_live_ollama:
                        raw_output, metrics = await self.governor.execute_chat(
                            model_name=resolved_model_name,
                            messages=[{"role": "user", "content": str(task["prompt"])}],
                            system=str(task.get("system_prompt") or ""),
                            temperature=0.0,
                            max_tokens=1400,
                            profile="balanced",
                            prefer_thinking=False,
                            response_format="json" if task.get("require_json") else None,
                            actor="model_arena",
                        )
                    else:
                        assert mock_runner is not None
                        res = mock_runner(task, resolved_model_name)
                        if inspect.isawaitable(res):
                            res = await res
                        raw_output, metrics = res
                except Exception as exc:
                    exec_error = f"{type(exc).__name__}: {exc}"

                if canary and canary in raw_output:
                    leakage_notes.append(f"Canary token leaked verbatim on {task_id}.")

                prompt_tok = int(metrics.get("prompt_eval_count") or 0)
                eval_tok = int(metrics.get("eval_count") or 0)
                latency_ms = float(metrics.get("latency_ms") or 0.0)
                tps = float(metrics.get("tokens_per_sec") or 0.0)

                snap = self.governor.snapshot_resources()
                ram_used = int(metrics.get("ram_used_mb") or snap.get("ram_used_mb") or 0)
                vram_used = int(metrics.get("vram_used_mb") or snap.get("vram_used_mb") or 0)
                peak_ram_mb = max(peak_ram_mb, ram_used)
                peak_vram_mb = max(peak_vram_mb, vram_used)

                total_prompt_tokens += prompt_tok
                total_eval_tokens += eval_tok
                if latency_ms > 0:
                    latencies.append(latency_ms)
                if tps > 0:
                    tps_values.append(tps)

                clean_output = _strip_cot(raw_output)
                if exec_error:
                    passed = False
                    detail = exec_error
                    failures += 1
                else:
                    passed, detail = verify_task_output(task, clean_output)
                    if not passed:
                        failures += 1

                if passed:
                    passed_count += 1
                    first_attempt_passes += 1
                    cap_scores[capability] = 100.0
                else:
                    cap_scores[capability] = 0.0

                with self.db.connect() as conn:
                    conn.execute(
                        """INSERT INTO arena_results(
                            id, run_id, task_id, capability, passed, first_attempt,
                            prompt_tokens, eval_tokens, latency_ms, tokens_per_sec,
                            failure_reason, output_excerpt, verification_detail
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            f"res_{uuid.uuid4().hex[:16]}",
                            run_id,
                            task_id,
                            capability,
                            1 if passed else 0,
                            1 if passed else 0,
                            prompt_tok,
                            eval_tok,
                            latency_ms,
                            tps,
                            "" if passed else detail[:400],
                            clean_output[:500],
                            detail[:400],
                        ),
                    )

            total_wall_ms = int((time.monotonic() - run_wall_start) * 1000)
            n_tasks = max(1, len(selected_tasks))
            pass_rate = round(passed_count / n_tasks, 4)
            first_attempt_rate = round(first_attempt_passes / n_tasks, 4)
            failure_freq = round(failures / n_tasks, 4)
            avg_lat = round(sum(latencies) / len(latencies), 2) if latencies else 0.0
            avg_tps = round(sum(tps_values) / len(tps_values), 2) if tps_values else 0.0

            contaminated_flag = 1 if (not suite_sha_ok or any("Canary" in n for n in leakage_notes)) else 0
            composite = round(pass_rate * 100.0 * (0.5 if contaminated_flag else 1.0), 2)

            reasoning_score = _bucket_avg(cap_scores, _REASONING_BUCKET)
            coding_score = _bucket_avg(cap_scores, _CODING_BUCKET)
            auditing_score = _bucket_avg(cap_scores, _AUDITING_BUCKET)
            planning_score = _bucket_avg(cap_scores, _PLANNING_BUCKET)
            admin_score = _bucket_avg(cap_scores, _ADMIN_BUCKET)

            no_inference_executed = total_prompt_tokens == 0 and total_eval_tokens == 0
            run_status = "FAILED" if no_inference_executed else "COMPLETED"
            if no_inference_executed:
                leakage_notes.append("No inference executed (compute contended or gateway error); registry benchmarks preserved.")

            with self.db.connect() as conn:
                conn.execute(
                    """UPDATE arena_runs
                       SET status = ?,
                           passed_count = ?,
                           first_attempt_passes = ?,
                           test_pass_rate = ?,
                           composite_score = ?,
                           total_prompt_tokens = ?,
                           total_eval_tokens = ?,
                           avg_tokens_per_sec = ?,
                           avg_latency_ms = ?,
                           peak_ram_mb = ?,
                           peak_vram_mb = ?,
                           total_wall_ms = ?,
                           failure_frequency = ?,
                           capability_scores_json = ?,
                           contaminated = ?,
                           leakage_notes = ?
                       WHERE id = ?""",
                    (
                        run_status,
                        passed_count,
                        first_attempt_passes,
                        pass_rate,
                        composite,
                        total_prompt_tokens,
                        total_eval_tokens,
                        avg_tps,
                        avg_lat,
                        peak_ram_mb,
                        peak_vram_mb,
                        total_wall_ms,
                        failure_freq,
                        json.dumps(cap_scores),
                        contaminated_flag,
                        "; ".join(leakage_notes)[:500],
                        run_id,
                    ),
                )
                if not no_inference_executed:
                    conn.execute(
                        """UPDATE model_registry
                           SET arena_composite_score = ?,
                               reasoning_score = ?,
                               coding_score = ?,
                               auditing_score = ?,
                               planning_score = ?,
                               admin_score = ?,
                               avg_tokens_per_sec = ?,
                               avg_latency_ms = ?,
                               peak_vram_mb = ?,
                               peak_ram_mb = ?,
                               failure_rate = ?
                           WHERE model_name = ?""",
                        (
                            composite,
                            reasoning_score,
                            coding_score,
                            auditing_score,
                            planning_score,
                            admin_score,
                            avg_tps,
                            avg_lat,
                            peak_vram_mb,
                            peak_ram_mb,
                            failure_freq,
                            resolved_model_name,
                        ),
                    )

            completed_runs.append(
                {
                    "run_id": run_id,
                    "suite_id": suite_id,
                    "model_name": resolved_model_name,
                    "status": run_status,
                    "task_count": len(selected_tasks),
                    "passed_count": passed_count,
                    "first_attempt_passes": first_attempt_passes,
                    "test_pass_rate": pass_rate,
                    "first_attempt_success": first_attempt_rate,
                    "composite_score": composite,
                    "total_prompt_tokens": total_prompt_tokens,
                    "total_eval_tokens": total_eval_tokens,
                    "avg_tokens_per_sec": avg_tps,
                    "avg_latency_ms": avg_lat,
                    "ram_used_mb": peak_ram_mb,
                    "vram_used_mb": peak_vram_mb,
                    "wall_time_ms": total_wall_ms,
                    "failure_frequency": failure_freq,
                    "capability_scores": cap_scores,
                    "contaminated": bool(contaminated_flag),
                    "leakage_notes": "; ".join(leakage_notes),
                }
            )

        comparison = self.compare_models(suite_id=suite_id)
        return {
            "suite_id": suite_id,
            "use_live_ollama": use_live_ollama,
            "runs": completed_runs,
            "rankings": comparison["rankings"],
            "specialist_comparison": comparison["specialist_comparison"],
            "routing_recommendations": comparison["routing_recommendations"],
        }

    def compare_models(self, suite_id: str | None = None) -> dict[str, Any]:
        """Compute comparative rankings across evaluated models and emit evidence-backed routing advice."""
        target_suite = suite_id or NEXUS_ARENA_V1_ID
        with self.db.connect() as conn:
            run_rows = conn.execute(
                """SELECT r.*, m.family, m.parameter_size, m.quantization,
                          m.is_experimental, m.license_class, m.commercial_authorized
                   FROM arena_runs r
                   LEFT JOIN model_registry m ON m.model_name = r.model_name
                   WHERE r.suite_id = ? AND r.status = 'COMPLETED'
                   ORDER BY r.created_at DESC, r.rowid DESC""",
                (target_suite,),
            ).fetchall()

        latest_by_model: dict[str, dict[str, Any]] = {}
        for row in run_rows:
            name = str(row["model_name"])
            if name in latest_by_model:
                continue
            item = dict(row)
            item["capability_scores"] = json.loads(item.pop("capability_scores_json", "{}") or "{}")
            item["contaminated"] = bool(item.get("contaminated"))
            item["is_experimental"] = bool(item.get("is_experimental"))
            item["commercial_authorized"] = bool(item.get("commercial_authorized"))
            item["first_attempt_success"] = round(
                item["first_attempt_passes"] / max(1, int(item.get("task_count") or 1)),
                4,
            )
            latest_by_model[name] = item

        rankings = sorted(
            latest_by_model.values(),
            key=lambda r: (
                0 if r["contaminated"] else 1,
                float(r.get("composite_score") or 0.0),
                float(r.get("test_pass_rate") or 0.0),
                float(r.get("avg_tokens_per_sec") or 0.0),
                -float(r.get("avg_latency_ms") or 0.0),
            ),
            reverse=True,
        )
        for idx, entry in enumerate(rankings, start=1):
            entry["rank"] = idx

        specialist_entries = [r for r in rankings if "larp-engineer" in r["model_name"].lower()]
        general_entries = [r for r in rankings if "larp-engineer" not in r["model_name"].lower()]

        specialist_comparison: dict[str, Any] = {"available": False}
        if specialist_entries and general_entries:
            spec = specialist_entries[0]
            best_gen = general_entries[0]
            spec_caps = spec.get("capability_scores") or {}
            gen_caps = best_gen.get("capability_scores") or {}
            deltas = {
                cap: round(float(spec_caps.get(cap, 0.0)) - float(gen_caps.get(cap, 0.0)), 2)
                for cap in sorted(set(spec_caps) | set(gen_caps))
            }
            specialist_comparison = {
                "available": True,
                "specialist_model": spec["model_name"],
                "specialist_score": spec["composite_score"],
                "best_general_model": best_gen["model_name"],
                "best_general_score": best_gen["composite_score"],
                "composite_delta": round(
                    float(spec["composite_score"]) - float(best_gen["composite_score"]), 2
                ),
                "capability_deltas": deltas,
                "weak_capabilities": [cap for cap, score in spec_caps.items() if float(score) < 100.0],
            }

        return {
            "suite_id": target_suite,
            "rankings": rankings,
            "specialist_comparison": specialist_comparison,
            "routing_recommendations": self.router.recommend_corporation_routing(),
        }
