"""Evidence-backed Research Laboratory executing baseline vs candidate experiments in Win32 sandbox."""
from __future__ import annotations

import json
import re
from typing import Any
import uuid

from backend.core.config import NexusConfig
from backend.core.database import NexusDatabase
from backend.security.audit import append_audit, emit_event
from backend.security.sandbox import ensure_isolated_workspace, resolve_jailed_path, run_sandboxed_python

_METRIC_RE = re.compile(r"(?im)^METRIC\s*:\s*([-+]?\d+(?:\.\d+)?)\s*$")


def _extract_metric(stdout: str) -> float | None:
    m = _METRIC_RE.search(stdout or "")
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


class ResearchLaboratory:
    """Designs and runs falsifiable baseline-vs-candidate research experiments in isolated sandboxes."""

    def __init__(self, db: NexusDatabase, config: NexusConfig) -> None:
        self.db = db
        self.config = config

    def create_experiment(
        self,
        *,
        title: str,
        hypothesis: str,
        sources: list[str],
        assumptions: list[str],
        limitations: list[str],
        baseline_code: str,
        candidate_code: str,
        agent_id: str = "agent_prometheus",
    ) -> dict[str, Any]:
        if not (title or "").strip():
            raise ValueError("Research experiment requires a non-empty title.")
        if not (hypothesis or "").strip():
            raise ValueError("Research experiment requires a non-empty hypothesis.")
        if not sources:
            raise ValueError("Research experiment requires at least one provenance source.")
        if not assumptions:
            raise ValueError("Research experiment requires explicit assumptions.")
        if not limitations:
            raise ValueError("Research experiment requires explicit limitations.")
        if not (baseline_code or "").strip() or not (candidate_code or "").strip():
            raise ValueError("Research experiment requires both baseline_code and candidate_code.")

        exp_id = f"exp_{uuid.uuid4().hex[:12]}"
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO research_experiments(
                    id, title, hypothesis, sources_json, assumptions_json, limitations_json,
                    baseline_code, candidate_code, status, created_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'DRAFT', ?)""",
                (
                    exp_id,
                    title.strip()[:240],
                    hypothesis.strip()[:2000],
                    json.dumps(list(sources), ensure_ascii=False),
                    json.dumps(list(assumptions), ensure_ascii=False),
                    json.dumps(list(limitations), ensure_ascii=False),
                    baseline_code,
                    candidate_code,
                    agent_id,
                ),
            )
            append_audit(
                conn,
                actor=agent_id,
                category="research",
                action="create_experiment",
                target_ref=exp_id,
                detail={"title": title.strip()[:120]},
            )
        emit_event(
            self.db,
            event_type="research_experiment_created",
            actor=agent_id,
            summary=f"Created research experiment {exp_id}: {title.strip()[:100]}",
            detail={"experiment_id": exp_id},
        )
        return self.get_experiment(exp_id)

    def run_experiment(self, experiment_id: str, *, verifier_agent_id: str = "agent_argus") -> dict[str, Any]:
        """Run baseline and candidate in Win32 sandbox; verify only if candidate improves over baseline."""
        exp = self.get_experiment(experiment_id)
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE research_experiments SET status='RUNNING' WHERE id=?",
                (experiment_id,),
            )

        ws = ensure_isolated_workspace(self.config.data_dir, f"exp-{experiment_id}", initialize_git=False)
        base_path = resolve_jailed_path(ws, "baseline_exp.py")
        cand_path = resolve_jailed_path(ws, "candidate_exp.py")
        base_path.write_text(exp["baseline_code"], encoding="utf-8")
        cand_path.write_text(exp["candidate_code"], encoding="utf-8")

        base_res = run_sandboxed_python(ws, ["baseline_exp.py"], timeout=20.0)
        cand_res = run_sandboxed_python(ws, ["candidate_exp.py"], timeout=20.0)

        baseline_passed = base_res.exit_code == 0 and not base_res.timed_out
        candidate_passed = cand_res.exit_code == 0 and not cand_res.timed_out
        base_out = f"[{base_res.isolation_mode}] exit={base_res.exit_code}\n{base_res.stdout}\n{base_res.stderr}".strip()
        cand_out = f"[{cand_res.isolation_mode}] exit={cand_res.exit_code}\n{cand_res.stdout}\n{cand_res.stderr}".strip()

        base_metric = _extract_metric(base_res.stdout)
        cand_metric = _extract_metric(cand_res.stdout)
        metric_improved = (
            base_metric is not None
            and cand_metric is not None
            and cand_metric > base_metric
        )

        argus_verified = False
        if not candidate_passed:
            final_status = "FAILED"
            verdict = "FAILED_CANDIDATE_EXECUTION"
        elif verifier_agent_id == "agent_argus" and ((candidate_passed and not baseline_passed) or metric_improved):
            final_status = "VERIFIED"
            argus_verified = True
            verdict = "VERIFIED_IMPROVEMENT"
        else:
            final_status = "REJECTED"
            verdict = "DISPUTED_NO_IMPROVEMENT_OVER_BASELINE"

        with self.db.connect() as conn:
            conn.execute(
                """UPDATE research_experiments
                SET baseline_passed=?, candidate_passed=?, baseline_output=?, candidate_output=?,
                    verified_by_argus=?, status=?
                WHERE id=?""",
                (
                    1 if baseline_passed else 0,
                    1 if candidate_passed else 0,
                    base_out[:4000],
                    cand_out[:4000],
                    1 if argus_verified else 0,
                    final_status,
                    experiment_id,
                ),
            )
            append_audit(
                conn,
                actor=verifier_agent_id,
                category="research",
                action="run_experiment",
                target_ref=experiment_id,
                detail={
                    "status": final_status,
                    "baseline_passed": baseline_passed,
                    "candidate_passed": candidate_passed,
                    "verified_by_argus": argus_verified,
                    "isolation_mode": cand_res.isolation_mode,
                    "verdict": verdict,
                },
            )
        emit_event(
            self.db,
            event_type="research_experiment_completed",
            actor=verifier_agent_id,
            summary=f"Experiment {experiment_id} -> {final_status} ({verdict})",
            detail={"experiment_id": experiment_id, "status": final_status, "verdict": verdict},
        )
        result = self.get_experiment(experiment_id)
        result["isolation_mode"] = cand_res.isolation_mode
        result["audit_verdict"] = verdict
        return result

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["sources"] = json.loads(item.pop("sources_json") or "[]")
        item["assumptions"] = json.loads(item.pop("assumptions_json") or "[]")
        item["limitations"] = json.loads(item.pop("limitations_json") or "[]")
        item["baseline_passed"] = bool(item.get("baseline_passed"))
        item["candidate_passed"] = bool(item.get("candidate_passed"))
        item["verified_by_argus"] = bool(item.get("verified_by_argus"))
        return item

    def get_experiment(self, experiment_id: str) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM research_experiments WHERE id=?", (experiment_id,)
            ).fetchone()
        if not row:
            raise ValueError(f"Unknown research experiment: {experiment_id}")
        return self._row_to_dict(row)

    def list_experiments(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM research_experiments ORDER BY created_at DESC LIMIT 200"
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]
