"""14-class Failure Intelligence Engine and isolated defect reproduction for Corporation projects."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
from typing import Any
import uuid

from backend.core.config import NexusConfig
from backend.core.database import NexusDatabase
from backend.security.audit import append_audit, emit_event
from backend.security.policy import validate_corp_target_protection
from backend.security.sandbox import ensure_isolated_workspace, run_sandboxed_python

FAILURE_CLASSES: tuple[str, ...] = (
    "MODEL_CAPABILITY_FAILURE",
    "CONTEXT_EXHAUSTION",
    "TRUNCATED_GENERATION",
    "INVALID_STRUCTURED_OUTPUT",
    "INCORRECT_ROUTING",
    "INCORRECT_TASK_DELEGATION",
    "MISSING_ARTIFACTS",
    "INADEQUATE_TESTS",
    "APPLICATION_DEFECTS",
    "INFRASTRUCTURE_FAILURE",
    "PERMISSION_FAILURE",
    "RESOURCE_EXHAUSTION",
    "VERIFICATION_DEFECTS",
    "KNOWLEDGE_RETRIEVAL_FAILURE",
)

_CLASS_STRATEGIES: dict[str, tuple[str, str]] = {
    "MODEL_CAPABILITY_FAILURE": (
        "escalate_or_decompose_model_tier",
        "Escalate to a verified higher-capability tier or supply an ARGUS-verified skill procedure.",
    ),
    "CONTEXT_EXHAUSTION": (
        "narrow_single_module_context",
        "Scope edits to one module/symbol slice and prune stale history before retrying.",
    ),
    "TRUNCATED_GENERATION": (
        "restore_output_budget_and_ast_repair",
        "Restore full output token budget and reject incomplete fences/unclosed expressions before commit.",
    ),
    "INVALID_STRUCTURED_OUTPUT": (
        "enforce_schema_repair_pass",
        "Run deterministic JSON/protocol parser checks and trigger structured output repair.",
    ),
    "INCORRECT_ROUTING": (
        "restrict_model_role_routing",
        "Restrict specialist model routing to verified roles and enforce policy routing ceilings.",
    ),
    "INCORRECT_TASK_DELEGATION": (
        "fix_delegation_scope_and_hops",
        "Re-decompose overloaded task scope, align allowed_files, and enforce circular delegation guards.",
    ),
    "MISSING_ARTIFACTS": (
        "verify_manifest_and_package_markers",
        "Enforce creation of required __init__.py, README.md, and test artifacts before QA review.",
    ),
    "INADEQUATE_TESTS": (
        "generate_requirement_mapped_tests",
        "Expand tests to cover edge cases, CLI exit codes, stderr contracts, and requirement traceability.",
    ),
    "APPLICATION_DEFECTS": (
        "diagnostic_contract_and_logic_repair",
        "Feed failing pytest assertions, exit code mismatches, and API contract diffs into targeted repair.",
    ),
    "INFRASTRUCTURE_FAILURE": (
        "repair_runtime_env_and_locks",
        "Resolve PYTHONPATH, cwd, temp-file locks, or missing Python runtime dependencies.",
    ),
    "PERMISSION_FAILURE": (
        "check_policy_and_sandbox_jail",
        "Audit least-privilege agent permissions and jailed workspace paths before retrying.",
    ),
    "RESOURCE_EXHAUSTION": (
        "rebalance_vram_and_cpu_lease",
        "Unload idle models and fall back to a 4B full-GPU model within VRAM/RAM safety thresholds.",
    ),
    "VERIFICATION_DEFECTS": (
        "enforce_independent_qa_evidence",
        "Block truncated QA rubber-stamps, clear stale quality metrics on failure, and enforce independent audit.",
    ),
    "KNOWLEDGE_RETRIEVAL_FAILURE": (
        "query_verified_brain_and_skills",
        "Exclude disputed notes, retrieve verified Nexus Brain lessons, and inject matching verified skills.",
    ),
}

_RULE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "TRUNCATED_GENERATION": (
        "truncat",
        "unclosed",
        "unexpected eof",
        "token_limit_truncation",
        "incomplete",
        "<think>",
        "1024",
    ),
    "INVALID_STRUCTURED_OUTPUT": (
        "jsondecodeerror",
        "invalid json",
        "structured_valid",
        "malformed json",
        "schema validation",
        "=== file:",
    ),
    "INCORRECT_ROUTING": (
        "unrestricted experimental",
        "routing",
        "wrong model",
        "non-engineering role",
        "larp-engineer:v1",
        "model leakage",
    ),
    "INCORRECT_TASK_DELEGATION": (
        "delegation",
        "escalation",
        "hop ceiling",
        "allowed_files",
        "circular",
    ),
    "MISSING_ARTIFACTS": (
        "missing artifact",
        "no module named",
        "missing __init__",
        "missing readme",
        "file not found",
        "omitted tests",
    ),
    "INADEQUATE_TESTS": (
        "0 /",
        "false pass",
        "unit_tests_passed=0",
        "core-only unit tests",
        "json.dump({'a': 1",
        "missing edge",
    ),
    "APPLICATION_DEFECTS": (
        "assertionerror",
        "application_defect",
        "pytest failed",
        "returncode",
        "duplicate key",
        "exit=1",
        "argparse",
        "stderr",
        "typeerror",
        "attributeerror",
    ),
    "INFRASTRUCTURE_FAILURE": (
        "winerror",
        "pythonpath",
        "oserror",
        "timeout",
        "broken pipe",
        "ollama offline",
        "connection refused",
    ),
    "PERMISSION_FAILURE": (
        "permission",
        "policydenied",
        "access is denied",
        "unauthorized",
        "forbidden",
    ),
    "RESOURCE_EXHAUSTION": (
        "out of memory",
        "vram",
        "cuda oom",
        "memoryerror",
        "resource_limitation",
        "hybrid_offload",
        "budget exhausted",
    ),
    "VERIFICATION_DEFECTS": (
        "rubber-stamp",
        "disputed",
        "stale quality",
        "verification_incomplete",
        "false-positive pass",
        "qa_verification",
    ),
    "KNOWLEDGE_RETRIEVAL_FAILURE": (
        "missing_knowledge",
        "stale positive",
        "retrieval",
        "no verified lesson",
        "disputed lesson",
    ),
    "CONTEXT_EXHAUSTION": (
        "context length",
        "context_exhaustion",
        "max_seq_len",
        "prompt too long",
        "context window",
    ),
    "MODEL_CAPABILITY_FAILURE": (
        "model_capability",
        "overfitting",
        "echo",
        "exhausted",
        "attempts",
        "0 / 3",
    ),
}


class FailureIntelligenceEngine:
    """Classifies failures across 14 classes and reproduces Corporation project defects in isolation."""

    MAX_REPRO_ATTEMPTS = 2

    def __init__(self, db: NexusDatabase, config: NexusConfig) -> None:
        self.db = db
        self.config = config

    @staticmethod
    def classify_failure(
        evidence_text: str,
        raw_category: str = "",
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Classify failure evidence into primary + secondary classes from the 14-class taxonomy."""
        ctx = context or {}
        combined = f"{raw_category}\n{evidence_text}".casefold()
        scores: dict[str, float] = {cls: 0.0 for cls in FAILURE_CLASSES}

        raw_upper = (raw_category or "").strip().upper()
        for cls in FAILURE_CLASSES:
            if cls == raw_upper or cls.rstrip("S") == raw_upper.rstrip("S"):
                scores[cls] += 3.0

        for cls, keywords in _RULE_KEYWORDS.items():
            for kw in keywords:
                if kw in combined:
                    scores[cls] += 1.0

        attempts = int(ctx.get("attempt_count") or 0)
        tokens_used = int(ctx.get("tokens_used") or 0)
        vram_pct = float(ctx.get("vram_percent") or 0.0)
        repeated = int(ctx.get("repeated_failures") or 0)
        if attempts >= 10:
            scores["MODEL_CAPABILITY_FAILURE"] += 1.2
        if repeated >= 2:
            scores["APPLICATION_DEFECTS"] += 0.8
            scores["MODEL_CAPABILITY_FAILURE"] += 0.8
        if tokens_used >= 150000:
            scores["CONTEXT_EXHAUSTION"] += 0.8
        if vram_pct >= 92.0:
            scores["RESOURCE_EXHAUSTION"] += 1.5

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        matched = [cls for cls, sc in ranked if sc > 0.0]
        if not matched:
            primary = "APPLICATION_DEFECTS"
            matched = [primary]
            confidence = 0.4
        else:
            primary = matched[0]
            top_score = ranked[0][1]
            confidence = round(min(0.98, 0.45 + 0.12 * top_score), 3)

        secondary = [cls for cls in matched[1:6]]
        strategy, recovery_action = _CLASS_STRATEGIES[primary]
        return {
            "primary_class": primary,
            "secondary_classes": secondary,
            "all_matching_classes": matched,
            "confidence": confidence,
            "strategy": strategy,
            "recovery_action": recovery_action,
            "repeated_failure_detected": repeated >= 2 or attempts >= 5,
            "scores": {k: round(v, 2) for k, v in ranked if v > 0.0},
        }

    def _load_project_record(self, project_id: str) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM corp_imported_projects WHERE corp_project_id=? OR slug=?",
                (project_id, project_id),
            ).fetchone()
        if row:
            rec = dict(row)
            rec["failure_evidence"] = json.loads(rec.get("failure_evidence_json") or "[]")
            rec["raw_metadata"] = json.loads(rec.get("raw_metadata_json") or "{}")
            return rec

        corp_db = self.config.corp_db_path
        if corp_db.is_file():
            conn_ro = sqlite3.connect(corp_db.resolve().as_uri() + "?mode=ro", uri=True, timeout=5.0)
            conn_ro.row_factory = sqlite3.Row
            try:
                prow = conn_ro.execute(
                    "SELECT * FROM projects WHERE id=? OR slug=?",
                    (project_id, project_id),
                ).fetchone()
                if prow:
                    p = dict(prow)
                    tasks = [
                        dict(r)
                        for r in conn_ro.execute(
                            "SELECT id, title, state, attempt_count, max_attempts, error_detail, failure_category "
                            "FROM tasks WHERE project_id=?",
                            (p["id"],),
                        ).fetchall()
                    ]
                    reviews = [
                        dict(r)
                        for r in conn_ro.execute(
                            "SELECT id, verdict, audit_status, dispute_reason FROM verification_reviews WHERE project_id=?",
                            (p["id"],),
                        ).fetchall()
                    ]
                    qrow = conn_ro.execute(
                        "SELECT * FROM project_quality_reports WHERE project_id=?", (p["id"],)
                    ).fetchone()
                    return {
                        "corp_project_id": str(p["id"]),
                        "slug": str(p.get("slug") or ""),
                        "name": str(p.get("name") or project_id),
                        "objective": str(p.get("objective") or ""),
                        "status": str(p.get("status") or ""),
                        "tokens_used": int(p.get("tokens_used") or 0),
                        "error_detail": str(p.get("error_detail") or ""),
                        "failure_evidence": [],
                        "raw_metadata": {
                            "workspace_root": str(p.get("workspace_root") or ""),
                            "tasks": tasks,
                            "reviews": reviews,
                            "quality_report": dict(qrow) if qrow else {},
                        },
                    }
            finally:
                conn_ro.close()

        raise ValueError(f"Unknown Corporation project '{project_id}'. Import Corporation evidence first.")

    def _inspect_source_readonly(self, workspace_root: Path) -> dict[str, Any]:
        """Inspect Corporation project files strictly read-only."""
        findings: list[str] = []
        files: list[str] = []
        if not workspace_root.is_dir():
            return {"workspace_exists": False, "files": [], "static_findings": ["Workspace directory missing"]}

        for p in sorted(workspace_root.rglob("*")):
            if any(skip in p.parts for skip in (".git", ".venv", "__pycache__", ".pytest_cache", ".larp_tmp", ".larp_backups")):
                continue
            if p.is_file():
                rel = p.relative_to(workspace_root).as_posix()
                files.append(rel)

        src_main = workspace_root / "src" / "main.py"
        if not (workspace_root / "src" / "__init__.py").is_file() and (workspace_root / "src").is_dir():
            findings.append("Missing src/__init__.py package marker")
        if src_main.is_file():
            code = src_main.read_text(encoding="utf-8", errors="replace")
            if "def check_duplicate_keys" in code and "object_pairs_hook" not in code:
                findings.append(
                    "check_duplicate_keys() uses json.load() which collapses duplicate JSON object keys before checking instead of json.loads(..., object_pairs_hook=...)"
                )
            if "argparse.ArgumentParser" in code and "exit_on_error=False" not in code:
                findings.append(
                    "argparse.ArgumentParser defaults to SystemExit(2) on missing arguments whereas tests expect exit code 1 with 'Usage:' on stderr"
                )
            if 'print("Valid JSON file")' in code or "print('Valid JSON file')" in code:
                findings.append(
                    "main() prints 'Valid JSON file' instead of formatted JSON output expected by test_main_valid_json_file"
                )
            if "print(f\"Error:" in code and "file=sys.stderr" not in code:
                findings.append("Error diagnostics printed to stdout instead of sys.stderr")

        test_main = workspace_root / "tests" / "test_main.py"
        if test_main.is_file():
            tcode = test_main.read_text(encoding="utf-8", errors="replace")
            if "json.dump({'a': 1, 'b': 2, 'a': 3}" in tcode:
                findings.append(
                    "Test test_main_duplicate_keys serializes a Python dict literal {'a': 1, 'b': 2, 'a': 3} which drops duplicate key 'a' before writing JSON"
                )
        return {"workspace_exists": True, "files": files, "static_findings": findings}

    def _inspect_v120_backup_readonly(self) -> dict[str, Any]:
        """Inspect %LOCALAPPDATA%\\LARP\\LARP AI OS\\backups\\v120_json_validator_failure strictly read-only."""
        if not self.config.corp_data_dir:
            return {"present": False}
        backup_dir = self.config.corp_data_dir / "backups" / "v120_json_validator_failure"
        if not backup_dir.is_dir():
            return {"present": False}
        info: dict[str, Any] = {"present": True, "path": str(backup_dir), "files": []}
        for p in sorted(backup_dir.rglob("*")):
            if any(skip in p.parts for skip in (".git", "__pycache__", ".pytest_cache")):
                continue
            if p.is_file():
                info["files"].append(p.relative_to(backup_dir).as_posix())
        report_md = backup_dir / "Project_Report.md"
        if report_md.is_file():
            info["report_excerpt"] = report_md.read_text(encoding="utf-8", errors="replace")[:600]
        return info

    def _inspect_v121_fixed_vs_remaining(self) -> dict[str, Any]:
        fixed_in_v121: list[str] = []
        remaining_root_causes: list[str] = []
        repo = self.config.corp_repo_dir
        if repo and (repo / "SPECIALIST_FAILURE_ANALYSIS.md").is_file():
            text = (repo / "SPECIALIST_FAILURE_ANALYSIS.md").read_text(encoding="utf-8", errors="replace")
            if "False-Positive `PASS` on Truncated QA Output (Fixed in `v1.2.1`)" in text:
                fixed_in_v121.append("False-positive PASS on truncated QA JSON output replaced with FAIL_REWORK")
            if "Cross-Resume `ESCALATION` Hop-Ceiling Bug (Fixed in `v1.2.1`)" in text:
                fixed_in_v121.append("Cross-resume escalation hop-ceiling scoped per resume epoch")
            if "Stale Quality Columns After Failed Resume (Fixed in `v1.2.1`)" in text:
                fixed_in_v121.append("Stale requirement_completed/unit_tests_passed columns zeroed on failure")
            if "Slow-Tier `8B` Output Budget" in text:
                remaining_root_causes.append("Slow-tier 8B turn_max_tokens=1024 ceiling causes TOKEN_LIMIT_TRUNCATION on full-module repairs")
            if "Conflicting Spec/Test Expectations" in text:
                remaining_root_causes.append("CLI vs test contract mismatch (argparse exit 2 vs expected exit 1, stdout vs stderr, duplicate-key object_pairs_hook)")
        return {
            "fixed_in_v121": fixed_in_v121,
            "remaining_root_causes": remaining_root_causes,
        }

    def _reproduce_in_isolated_sandbox(
        self, project_id: str, slug: str, source_ws: Path
    ) -> tuple[bool, str, dict[str, Any]]:
        safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "-", slug or project_id).strip("-")
        repro_dir = ensure_isolated_workspace(
            self.config.data_dir, f"repro-{safe_name}", initialize_git=False
        )
        validate_corp_target_protection(repro_dir)

        if source_ws.is_dir():
            for item in source_ws.iterdir():
                if item.name in (".git", ".venv", "__pycache__", ".pytest_cache", ".larp_tmp", ".larp_backups"):
                    continue
                dest = repro_dir / item.name
                if item.is_dir():
                    shutil.copytree(
                        item,
                        dest,
                        dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
                    )
                elif item.is_file():
                    shutil.copy2(item, dest)

        runs: list[dict[str, Any]] = []
        reproduced = False
        seen_error_hashes: set[str] = set()
        repeated_detected = False

        if (repro_dir / "tests").is_dir():
            for attempt in range(1, self.MAX_REPRO_ATTEMPTS + 1):
                res = run_sandboxed_python(repro_dir, ["-m", "pytest", "-q", "--tb=short"], timeout=25.0)
                err_sig = hashlib.sha256((res.stdout + res.stderr).encode("utf-8")).hexdigest()[:12]
                if err_sig in seen_error_hashes:
                    repeated_detected = True
                seen_error_hashes.add(err_sig)
                runs.append(
                    {
                        "attempt": attempt,
                        "command": "pytest -q --tb=short",
                        "exit_code": res.exit_code,
                        "isolation_mode": res.isolation_mode,
                        "error_sig": err_sig,
                        "output_excerpt": (res.stdout + "\n" + res.stderr).strip()[:1200],
                    }
                )
                if res.exit_code != 0:
                    reproduced = True
                if repeated_detected:
                    break

        if (repro_dir / "src" / "main.py").is_file():
            cli_res = run_sandboxed_python(repro_dir, ["-m", "src.main"], timeout=10.0)
            runs.append(
                {
                    "attempt": 1,
                    "command": "python -m src.main",
                    "exit_code": cli_res.exit_code,
                    "isolation_mode": cli_res.isolation_mode,
                    "output_excerpt": (cli_res.stdout + "\n" + cli_res.stderr).strip()[:600],
                }
            )
            if cli_res.exit_code != 0:
                reproduced = True

        summary = (
            f"Sandbox repro in {repro_dir.name}: reproduced={reproduced}, "
            f"runs={len(runs)}, repeated_identical_failure={repeated_detected}"
        )
        return reproduced, summary, {
            "repro_workspace": str(repro_dir),
            "runs": runs,
            "repeated_identical_failure": repeated_detected,
        }

    def investigate_project(
        self,
        project_id: str,
        *,
        use_live_llm: bool = False,
        runtime: Any = None,
    ) -> dict[str, Any]:
        """Investigate a Corporation project failure, reproduce in Nexus sandbox, and store root causes."""
        proj = self._load_project_record(project_id)
        corp_pid = str(proj["corp_project_id"])
        meta = proj.get("raw_metadata") or {}
        tasks = meta.get("tasks") or []
        reviews = meta.get("reviews") or []

        ws_str = str(meta.get("workspace_root") or "")
        ws_path = Path(ws_str) if ws_str else (
            (self.config.corp_data_dir / "workspaces" / str(proj.get("slug") or corp_pid))
            if self.config.corp_data_dir
            else Path("")
        )
        source_inspection = self._inspect_source_readonly(ws_path) if ws_str or proj.get("slug") else {"workspace_exists": False, "files": [], "static_findings": []}
        v120_backup = (
            self._inspect_v120_backup_readonly()
            if (corp_pid == "proj_b9cd9918bf" or proj.get("slug") == "larp-json-validator")
            else {"present": False}
        )
        v121_diff = self._inspect_v121_fixed_vs_remaining()

        reproduced = False
        repro_summary = "No isolated workspace files available to reproduce."
        repro_detail: dict[str, Any] = {}
        if source_inspection.get("workspace_exists"):
            reproduced, repro_summary, repro_detail = self._reproduce_in_isolated_sandbox(
                corp_pid, str(proj.get("slug") or corp_pid), ws_path
            )

        evidence_chunks = [
            str(proj.get("error_detail") or ""),
            str(proj.get("final_summary") or ""),
            *[str(t.get("error_detail") or "") for t in tasks],
            *[str(r.get("dispute_reason") or "") for r in reviews],
            *source_inspection.get("static_findings", []),
            *(run.get("output_excerpt", "") for run in repro_detail.get("runs", [])),
        ]
        max_attempts = max([int(t.get("attempt_count") or 0) for t in tasks] + [0])
        raw_cat = next((str(t.get("failure_category") or "") for t in tasks if t.get("failure_category")), "")
        classification = self.classify_failure(
            "\n".join(evidence_chunks),
            raw_category=raw_cat,
            context={
                "attempt_count": max_attempts,
                "tokens_used": int(proj.get("tokens_used") or 0),
                "repeated_failures": 2 if repro_detail.get("repeated_identical_failure") or max_attempts >= 5 else 0,
            },
        )

        root_cause_parts = list(source_inspection.get("static_findings", []))
        for rc in v121_diff.get("remaining_root_causes", []):
            if rc not in root_cause_parts:
                root_cause_parts.append(rc)
        if not root_cause_parts and proj.get("error_detail"):
            root_cause_parts.append(str(proj["error_detail"])[:400])
        root_cause = "; ".join(root_cause_parts) or "No unresolved defects detected."

        llm_note = ""
        if use_live_llm and runtime is not None:
            try:
                turn_fn = getattr(runtime, "run_agent_turn", None)
                if callable(turn_fn):
                    llm_note = "Live LLM runtime hook available; deterministic sandbox evidence prioritized."
            except Exception:
                llm_note = ""

        inv_id = f"inv_{uuid.uuid4().hex[:12]}"
        verification_status = "REPRODUCED" if reproduced else "ANALYZED"
        evidence_payload = {
            "classification": classification,
            "source_inspection": source_inspection,
            "v120_backup": v120_backup,
            "v121_comparison": v121_diff,
            "reproduction": repro_detail,
            "llm_note": llm_note,
        }

        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO failure_investigations(
                    id, source_project_id, source_project_name, failure_classes_json,
                    primary_class, strategy, reproduced_in_sandbox, repro_summary,
                    root_cause, verification_status, evidence_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    inv_id,
                    corp_pid,
                    str(proj.get("name") or corp_pid),
                    json.dumps(classification["all_matching_classes"], ensure_ascii=False),
                    classification["primary_class"],
                    classification["strategy"],
                    1 if reproduced else 0,
                    repro_summary[:1500],
                    root_cause[:2000],
                    verification_status,
                    json.dumps(evidence_payload, ensure_ascii=False),
                ),
            )
            append_audit(
                conn,
                actor="agent_prometheus",
                category="failure_intelligence",
                action="investigate_project",
                target_ref=inv_id,
                detail={
                    "source_project_id": corp_pid,
                    "primary_class": classification["primary_class"],
                    "reproduced": reproduced,
                },
            )
        emit_event(
            self.db,
            event_type="failure_investigated",
            actor="agent_prometheus",
            summary=f"Investigated {corp_pid}: {classification['primary_class']} (reproduced={reproduced})",
            detail={"investigation_id": inv_id, "project_id": corp_pid},
        )
        return self.get_investigation(inv_id)

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["failure_classes"] = json.loads(item.pop("failure_classes_json") or "[]")
        item["reproduced_in_sandbox"] = bool(item.get("reproduced_in_sandbox"))
        item["evidence"] = json.loads(item.pop("evidence_json") or "{}")
        return item

    def get_investigation(self, investigation_id: str) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM failure_investigations WHERE id=?", (investigation_id,)
            ).fetchone()
        if not row:
            raise ValueError(f"Unknown failure investigation: {investigation_id}")
        return self._row_to_dict(row)

    def list_investigations(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM failure_investigations ORDER BY created_at DESC LIMIT 200"
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]
