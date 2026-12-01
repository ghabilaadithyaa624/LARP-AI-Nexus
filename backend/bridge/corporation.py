"""Strictly read-only LARP AI Corporation bridge and approval-gated export packager."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from typing import Any
import uuid

from backend.core.config import NexusConfig
from backend.core.database import NexusDatabase
from backend.security.audit import append_audit, emit_event
from backend.security.policy import ApprovalEngine, redact_secrets, validate_corp_target_protection

_TEMP_ARTIFACT_FILES = (
    "v121_project_benchmark.json",
    "v130_v2_experiment.json",
    "v130_generalization_benchmark.json",
)


def _git_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI_", "_MEI"))}
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GCM_INTERACTIVE": "never",
            "GIT_OPTIONAL_LOCKS": "0",
            "LC_ALL": "C",
        }
    )
    return env


def _run_git_readonly(repo_dir: Path, args: list[str], timeout: float = 6.0) -> tuple[bool, str]:
    git_exe = shutil.which("git")
    if not git_exe or not repo_dir.exists():
        return False, ""
    try:
        res = subprocess.run(
            [git_exe, "-C", str(repo_dir), *args],
            env=_git_env(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return res.returncode == 0, (res.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return False, ""


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (json.JSONDecodeError, TypeError):
        return default


class CorporationBridge:
    """Discovers and imports read-only evidence from LARP AI Corporation into LARP AI Nexus."""

    def __init__(self, db: NexusDatabase, config: NexusConfig) -> None:
        self.db = db
        self.config = config

    def _open_corp_db_ro(self) -> sqlite3.Connection | None:
        corp_db = self.config.corp_db_path
        if not corp_db.is_file():
            return None
        uri = corp_db.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _installed_exe_info() -> dict[str, Any]:
        local_app = os.environ.get("LOCALAPPDATA", "")
        exe_path = (
            Path(local_app) / "Programs" / "LARP AI Corporation" / "larp-ai-os.exe"
            if local_app
            else Path("larp-ai-os.exe")
        )
        if local_app and exe_path.is_file():
            st = exe_path.stat()
            mtime = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            return {
                "exists": True,
                "path": str(exe_path),
                "size_bytes": int(st.st_size),
                "mtime_utc": mtime,
            }
        return {"exists": False, "path": str(exe_path), "size_bytes": 0, "mtime_utc": ""}

    def _read_readme_version(self) -> str:
        repo_dir = self.config.corp_repo_dir
        if not repo_dir:
            return ""
        readme = repo_dir / "README.md"
        if not readme.is_file():
            return ""
        text = readme.read_text(encoding="utf-8", errors="replace")[:1500]
        m = re.search(r"\bv(\d+\.\d+\.\d+(?:[-.\w]*)?)\b", text)
        return m.group(1) if m else ""

    def discover_corporation(self) -> dict[str, Any]:
        """Inspect Corporation repo, installed binary, brain, and SQLite DB strictly read-only."""
        repo_dir = self.config.corp_repo_dir
        repo_exists = bool(repo_dir and repo_dir.is_dir())
        git_head = ""
        git_branch = ""
        git_dirty = False
        git_changed_files = 0
        if repo_exists and repo_dir is not None:
            ok_head, out_head = _run_git_readonly(repo_dir, ["rev-parse", "HEAD"])
            if ok_head:
                git_head = out_head
            ok_br, out_br = _run_git_readonly(repo_dir, ["rev-parse", "--abbrev-ref", "HEAD"])
            if ok_br:
                git_branch = out_br
            ok_st, out_st = _run_git_readonly(repo_dir, ["status", "--short"])
            if ok_st and out_st:
                lines = [ln for ln in out_st.splitlines() if ln.strip()]
                git_changed_files = len(lines)
                git_dirty = git_changed_files > 0

        readme_version = self._read_readme_version()
        exe_info = self._installed_exe_info()
        installed_version = readme_version if (exe_info["exists"] and readme_version) else ""

        temp_artifacts: list[str] = []
        if repo_dir and (repo_dir / "temp_artifacts").is_dir():
            temp_artifacts = sorted(
                p.name for p in (repo_dir / "temp_artifacts").iterdir() if p.is_file() and p.suffix == ".json"
            )

        brain_dir = self.config.corp_brain_dir
        brain_note_count = 0
        if brain_dir.is_dir():
            brain_note_count = sum(
                1
                for p in brain_dir.rglob("*.md")
                if ".obsidian" not in p.parts
            )

        corp_db_user_version = 0
        counts = {
            "projects": 0,
            "model_versions": 0,
            "model_eval_runs": 0,
            "adaptive_failure_events": 0,
            "engineering_skills": 0,
            "training_datasets": 0,
            "training_jobs": 0,
        }
        corp_db_exists = self.config.corp_db_path.is_file()
        conn = self._open_corp_db_ro()
        if conn is not None:
            try:
                corp_db_user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
                for tbl in list(counts):
                    try:
                        counts[tbl] = int(conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0])
                    except sqlite3.OperationalError:
                        counts[tbl] = 0
            finally:
                conn.close()

        return {
            "repo_path": str(repo_dir) if repo_dir else "",
            "repo_exists": repo_exists,
            "data_dir": str(self.config.corp_data_dir) if self.config.corp_data_dir else "",
            "corp_db_path": str(self.config.corp_db_path),
            "corp_db_exists": corp_db_exists,
            "corp_db_user_version": corp_db_user_version,
            "git_head": git_head,
            "git_branch": git_branch,
            "git_dirty": git_dirty,
            "git_changed_files": git_changed_files,
            "readme_version": readme_version,
            "installed_exe": exe_info,
            "installed_version": installed_version,
            "brain_dir": str(brain_dir),
            "brain_note_count": brain_note_count,
            "training_env_python_exists": (
                self.config.corp_training_env_dir / "Scripts" / "python.exe"
            ).is_file(),
            "temp_artifacts": temp_artifacts,
            "counts": counts,
        }

    def _create_source_snapshot(self, snapshot_id: str) -> str:
        repo_dir = self.config.corp_repo_dir
        if not repo_dir or not repo_dir.is_dir():
            return ""
        dest = (self.config.data_dir / "snapshots" / snapshot_id).resolve()
        validate_corp_target_protection(dest)
        dest.mkdir(parents=True, exist_ok=True)
        for rel_name in ("README.md", "INTERFACE_REGISTRY.md", "SPECIALIST_FAILURE_ANALYSIS.md"):
            src_f = repo_dir / rel_name
            if src_f.is_file():
                shutil.copy2(src_f, dest / rel_name)
        for sub_name in ("backend", "temp_artifacts"):
            src_sub = repo_dir / sub_name
            if src_sub.is_dir():
                shutil.copytree(
                    src_sub,
                    dest / sub_name,
                    dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", "screenshots"),
                )
        return str(dest)

    @staticmethod
    def _summarize_temp_artifact(filename: str, data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            return {"file": filename, "type": type(data).__name__}
        if filename == "v121_project_benchmark.json":
            return {
                "file": filename,
                "summary": data.get("summary", {}),
                "trial_count": len(data.get("trials", [])) if isinstance(data.get("trials"), list) else 0,
            }
        if filename == "v130_v2_experiment.json":
            return {
                "file": filename,
                "v1_audit": data.get("v1_audit", {}),
                "dataset": {
                    k: data.get("dataset", {}).get(k)
                    for k in ("id", "name", "version", "example_count", "train_count", "val_count", "test_count")
                    if isinstance(data.get("dataset"), dict)
                },
                "comparison_v2_vs_base": data.get("comparison_v2_vs_base", {}),
                "comparison_v2_vs_v1": data.get("comparison_v2_vs_v1", {}),
            }
        if filename == "v130_generalization_benchmark.json":
            return {
                "file": filename,
                "summary": data.get("summary", {}),
                "trial_count": len(data.get("trials", [])) if isinstance(data.get("trials"), list) else 0,
            }
        return {"file": filename, "keys": sorted(list(data.keys()))[:20]}

    def import_evidence(self, *, include_source_snapshot: bool = False) -> dict[str, Any]:
        """Import Corporation projects, evals, failure events, and temp_artifacts into Nexus tables."""
        discovery = self.discover_corporation()
        snapshot_id = f"snap_{uuid.uuid4().hex[:12]}"
        source_snapshot_path = self._create_source_snapshot(snapshot_id) if include_source_snapshot else ""

        projects_to_upsert: list[dict[str, Any]] = []
        evals_to_upsert: list[dict[str, Any]] = []
        adaptive_failures: list[dict[str, Any]] = []

        conn_ro = self._open_corp_db_ro()
        if conn_ro is not None:
            try:
                try:
                    proj_rows = conn_ro.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()
                except sqlite3.OperationalError:
                    proj_rows = []
                for prow in proj_rows:
                    p = dict(prow)
                    pid = str(p["id"])
                    tasks: list[dict[str, Any]] = []
                    reviews: list[dict[str, Any]] = []
                    quality_report: dict[str, Any] = {}
                    try:
                        tasks = [
                            dict(r)
                            for r in conn_ro.execute(
                                "SELECT id, title, task_class, state, assigned_employee_id, verifier_employee_id, "
                                "attempt_count, max_attempts, tokens_used, assigned_model_id, escalated_from_model, "
                                "result_summary, error_detail, failure_category, artifact_paths_json "
                                "FROM tasks WHERE project_id=?",
                                (pid,),
                            ).fetchall()
                        ]
                    except sqlite3.OperationalError:
                        tasks = []
                    try:
                        reviews = [
                            dict(r)
                            for r in conn_ro.execute(
                                "SELECT id, task_id, author_employee_id, verifier_employee_id, verdict, "
                                "failure_category, audit_status, dispute_reason, findings_json "
                                "FROM verification_reviews WHERE project_id=?",
                                (pid,),
                            ).fetchall()
                        ]
                    except sqlite3.OperationalError:
                        reviews = []
                    try:
                        qrow = conn_ro.execute(
                            "SELECT * FROM project_quality_reports WHERE project_id=?",
                            (pid,),
                        ).fetchone()
                        if qrow:
                            quality_report = dict(qrow)
                    except sqlite3.OperationalError:
                        quality_report = {}

                    failed_tasks = [
                        t
                        for t in tasks
                        if str(t.get("state") or "") in ("FAILED", "ESCALATED", "CANCELLED", "BLOCKED")
                        or bool(t.get("error_detail"))
                    ]
                    failure_evidence = []
                    if p.get("error_detail"):
                        failure_evidence.append({"source": "project", "detail": str(p["error_detail"])[:1000]})
                    for ft in failed_tasks:
                        failure_evidence.append(
                            {
                                "source": "task",
                                "task_id": ft.get("id"),
                                "title": ft.get("title"),
                                "state": ft.get("state"),
                                "failure_category": ft.get("failure_category"),
                                "attempt_count": ft.get("attempt_count"),
                                "error_detail": str(ft.get("error_detail") or "")[:600],
                            }
                        )
                    for rev in reviews:
                        if str(rev.get("audit_status") or "") == "DISPUTED" or str(rev.get("verdict") or "") != "PASS":
                            failure_evidence.append(
                                {
                                    "source": "verification_review",
                                    "review_id": rev.get("id"),
                                    "verdict": rev.get("verdict"),
                                    "audit_status": rev.get("audit_status"),
                                    "dispute_reason": rev.get("dispute_reason"),
                                }
                            )

                    projects_to_upsert.append(
                        {
                            "id": f"cproj_{pid}",
                            "corp_project_id": pid,
                            "slug": str(p.get("slug") or ""),
                            "name": str(p.get("name") or pid),
                            "objective": str(p.get("objective") or ""),
                            "status": str(p.get("status") or ""),
                            "execution_profile": str(p.get("execution_profile") or ""),
                            "tokens_used": int(p.get("tokens_used") or 0),
                            "task_count": len(tasks),
                            "failed_task_count": len(failed_tasks),
                            "final_summary": str(p.get("final_summary") or ""),
                            "error_detail": str(p.get("error_detail") or ""),
                            "failure_evidence": failure_evidence,
                            "raw_metadata": {
                                "workspace_root": str(p.get("workspace_root") or ""),
                                "tasks": tasks,
                                "reviews": reviews,
                                "quality_report": quality_report,
                            },
                            "corp_created_at": str(p.get("created_at") or ""),
                            "corp_updated_at": str(p.get("updated_at") or ""),
                        }
                    )

                try:
                    mv_rows = conn_ro.execute("SELECT * FROM model_versions ORDER BY created_at DESC").fetchall()
                except sqlite3.OperationalError:
                    mv_rows = []
                for mv in mv_rows:
                    m = dict(mv)
                    ft_metrics = _safe_json_loads(m.get("finetuned_metrics_json"), {})
                    base_metrics = _safe_json_loads(m.get("baseline_metrics_json"), {})
                    prov = _safe_json_loads(m.get("provenance_json"), {})
                    evals_to_upsert.append(
                        {
                            "id": f"ceval_mv_{m['id']}",
                            "corp_eval_id": f"mv:{m['id']}",
                            "source_table": "model_versions",
                            "model_ref": str(m.get("ollama_model_name") or m.get("base_model_id") or ""),
                            "model_role": str(m.get("status") or ""),
                            "suite_version": str(m.get("version_tag") or ""),
                            "composite_score": float(ft_metrics.get("composite_score") or 0.0),
                            "code_pass_rate": float(ft_metrics.get("code_pass_rate") or 0.0),
                            "test_pass_rate": float(ft_metrics.get("test_pass_rate") or 0.0),
                            "avg_latency_ms": float(ft_metrics.get("avg_latency_ms") or 0.0),
                            "tokens_per_sec": ft_metrics.get("tokens_per_sec"),
                            "details": {
                                "version_id": m.get("id"),
                                "base_model_id": m.get("base_model_id"),
                                "adapter_type": m.get("adapter_type"),
                                "dataset_id": m.get("dataset_id"),
                                "eval_passed": bool(m.get("eval_passed")),
                                "status": m.get("status"),
                                "baseline_metrics": base_metrics,
                                "finetuned_metrics": ft_metrics,
                                "provenance": prov,
                            },
                            "corp_created_at": str(m.get("created_at") or ""),
                        }
                    )

                try:
                    ev_rows = conn_ro.execute("SELECT * FROM model_eval_runs ORDER BY created_at DESC").fetchall()
                except sqlite3.OperationalError:
                    ev_rows = []
                for ev in ev_rows:
                    e = dict(ev)
                    det = _safe_json_loads(e.get("details_json"), {})
                    det["model_label"] = e.get("model_label", "")
                    det["dataset_id"] = e.get("dataset_id", "")
                    det["version_id"] = e.get("version_id", "")
                    det["job_id"] = e.get("job_id", "")
                    det["structured_valid_rate"] = e.get("structured_valid_rate", 0.0)
                    det["tool_call_valid_rate"] = e.get("tool_call_valid_rate", 0.0)
                    det["requirement_compliance"] = e.get("requirement_compliance", 0.0)
                    det["security_regressions"] = e.get("security_regressions", 0)
                    evals_to_upsert.append(
                        {
                            "id": f"ceval_{e['id']}",
                            "corp_eval_id": str(e["id"]),
                            "source_table": "model_eval_runs",
                            "model_ref": str(e.get("model_ref") or ""),
                            "model_role": str(e.get("model_role") or ""),
                            "suite_version": str(e.get("benchmark_suite_version") or ""),
                            "composite_score": float(e.get("composite_score") or 0.0),
                            "code_pass_rate": float(e.get("code_pass_rate") or 0.0),
                            "test_pass_rate": float(e.get("test_pass_rate") or 0.0),
                            "avg_latency_ms": float(e.get("avg_latency_ms") or 0.0),
                            "tokens_per_sec": e.get("tokens_per_sec"),
                            "details": det,
                            "corp_created_at": str(e.get("created_at") or ""),
                        }
                    )

                try:
                    af_rows = conn_ro.execute(
                        "SELECT * FROM adaptive_failure_events ORDER BY created_at DESC LIMIT 200"
                    ).fetchall()
                    adaptive_failures = [dict(r) for r in af_rows]
                except sqlite3.OperationalError:
                    adaptive_failures = []
            finally:
                conn_ro.close()

        artifact_summaries: dict[str, Any] = {}
        repo_dir = self.config.corp_repo_dir
        if repo_dir and (repo_dir / "temp_artifacts").is_dir():
            for fname in _TEMP_ARTIFACT_FILES:
                fpath = repo_dir / "temp_artifacts" / fname
                if fpath.is_file():
                    raw = _safe_json_loads(fpath.read_text(encoding="utf-8", errors="replace"), {})
                    summary = self._summarize_temp_artifact(fname, raw)
                    artifact_summaries[fname] = summary
                    comp_score = 0.0
                    model_ref = fname
                    if fname == "v130_v2_experiment.json" and isinstance(raw, dict):
                        v2_eval = raw.get("evaluations", {}).get("v2_ollama", {})
                        if isinstance(v2_eval, dict):
                            comp_score = float(v2_eval.get("composite_score") or 0.0)
                        model_ref = "larp-engineer:v2"
                    evals_to_upsert.append(
                        {
                            "id": f"ceval_art_{hashlib.sha256(fname.encode('utf-8')).hexdigest()[:10]}",
                            "corp_eval_id": f"artifact:{fname}",
                            "source_table": "temp_artifact",
                            "model_ref": model_ref,
                            "model_role": "benchmark_artifact",
                            "suite_version": fname,
                            "composite_score": comp_score,
                            "code_pass_rate": 0.0,
                            "test_pass_rate": 0.0,
                            "avg_latency_ms": 0.0,
                            "tokens_per_sec": None,
                            "details": summary,
                            "corp_created_at": "",
                        }
                    )

        snap_summary = {
            "counts": discovery["counts"],
            "adaptive_failure_events": adaptive_failures,
            "temp_artifacts": artifact_summaries,
            "readme_version": discovery["readme_version"],
            "installed_exe": discovery["installed_exe"],
        }

        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO corp_snapshots(
                    id, repo_path, data_dir, git_head, git_branch, git_dirty,
                    installed_exe_path, installed_version, corp_db_user_version,
                    project_count, model_count, eval_count, brain_note_count,
                    source_snapshot_path, summary_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    snapshot_id,
                    discovery["repo_path"],
                    discovery["data_dir"],
                    discovery["git_head"],
                    discovery["git_branch"],
                    1 if discovery["git_dirty"] else 0,
                    discovery["installed_exe"]["path"],
                    discovery["installed_version"],
                    discovery["corp_db_user_version"],
                    len(projects_to_upsert),
                    discovery["counts"]["model_versions"],
                    len(evals_to_upsert),
                    discovery["brain_note_count"],
                    source_snapshot_path,
                    json.dumps(snap_summary, ensure_ascii=False),
                ),
            )
            for item in projects_to_upsert:
                conn.execute(
                    """INSERT INTO corp_imported_projects(
                        id, snapshot_id, corp_project_id, slug, name, objective, status,
                        execution_profile, tokens_used, task_count, failed_task_count,
                        final_summary, error_detail, failure_evidence_json, raw_metadata_json,
                        corp_created_at, corp_updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(corp_project_id) DO UPDATE SET
                        snapshot_id=excluded.snapshot_id,
                        slug=excluded.slug,
                        name=excluded.name,
                        objective=excluded.objective,
                        status=excluded.status,
                        execution_profile=excluded.execution_profile,
                        tokens_used=excluded.tokens_used,
                        task_count=excluded.task_count,
                        failed_task_count=excluded.failed_task_count,
                        final_summary=excluded.final_summary,
                        error_detail=excluded.error_detail,
                        failure_evidence_json=excluded.failure_evidence_json,
                        raw_metadata_json=excluded.raw_metadata_json,
                        corp_updated_at=excluded.corp_updated_at,
                        imported_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')""",
                    (
                        item["id"],
                        snapshot_id,
                        item["corp_project_id"],
                        item["slug"],
                        item["name"],
                        item["objective"],
                        item["status"],
                        item["execution_profile"],
                        item["tokens_used"],
                        item["task_count"],
                        item["failed_task_count"],
                        item["final_summary"],
                        item["error_detail"],
                        json.dumps(item["failure_evidence"], ensure_ascii=False),
                        json.dumps(item["raw_metadata"], ensure_ascii=False),
                        item["corp_created_at"],
                        item["corp_updated_at"],
                    ),
                )
            for ev in evals_to_upsert:
                conn.execute(
                    """INSERT INTO corp_imported_evals(
                        id, snapshot_id, corp_eval_id, source_table, model_ref, model_role,
                        suite_version, composite_score, code_pass_rate, test_pass_rate,
                        avg_latency_ms, tokens_per_sec, details_json, corp_created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(corp_eval_id) DO UPDATE SET
                        snapshot_id=excluded.snapshot_id,
                        source_table=excluded.source_table,
                        model_ref=excluded.model_ref,
                        model_role=excluded.model_role,
                        suite_version=excluded.suite_version,
                        composite_score=excluded.composite_score,
                        code_pass_rate=excluded.code_pass_rate,
                        test_pass_rate=excluded.test_pass_rate,
                        avg_latency_ms=excluded.avg_latency_ms,
                        tokens_per_sec=excluded.tokens_per_sec,
                        details_json=excluded.details_json,
                        imported_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')""",
                    (
                        ev["id"],
                        snapshot_id,
                        ev["corp_eval_id"],
                        ev["source_table"],
                        ev["model_ref"],
                        ev["model_role"],
                        ev["suite_version"],
                        ev["composite_score"],
                        ev["code_pass_rate"],
                        ev["test_pass_rate"],
                        ev["avg_latency_ms"],
                        ev["tokens_per_sec"],
                        json.dumps(ev["details"], ensure_ascii=False),
                        ev["corp_created_at"],
                    ),
                )
            append_audit(
                conn,
                actor="agent_mnemos",
                category="bridge",
                action="import_evidence",
                target_ref=snapshot_id,
                detail={
                    "projects": len(projects_to_upsert),
                    "evals": len(evals_to_upsert),
                    "include_source_snapshot": include_source_snapshot,
                },
            )

        emit_event(
            self.db,
            event_type="corp_evidence_imported",
            actor="agent_mnemos",
            summary=f"Imported {len(projects_to_upsert)} Corp projects and {len(evals_to_upsert)} evals (read-only)",
            detail={"snapshot_id": snapshot_id},
        )
        return {
            "snapshot_id": snapshot_id,
            "source_snapshot_path": source_snapshot_path,
            "projects_imported": len(projects_to_upsert),
            "evals_imported": len(evals_to_upsert),
            "adaptive_failures_count": len(adaptive_failures),
            "temp_artifacts_imported": sorted(artifact_summaries.keys()),
            "discovery": discovery,
        }

    def export_package(
        self,
        package_kind: str,
        payload: dict[str, Any],
        approval_id: str,
        approval_nonce: str,
    ) -> dict[str, Any]:
        """Write a Founder-approved JSON + Markdown export bundle strictly inside ``data_dir / 'exports'``."""
        clean_kind = re.sub(r"[^a-zA-Z0-9_-]+", "_", (package_kind or "").strip().lower()).strip("_")
        if not clean_kind:
            raise ValueError("package_kind must be non-empty")

        ApprovalEngine(self.db).consume_verified(
            approval_id,
            approval_nonce,
            expected_action_type=("corp_export", "export_package", f"export_{clean_kind}"),
            expected_payload=payload,
        )

        export_id = f"exp_{clean_kind}_{uuid.uuid4().hex[:10]}"
        export_dir = (self.config.data_dir / "exports" / export_id).resolve()
        validate_corp_target_protection(export_dir)
        export_dir.mkdir(parents=True, exist_ok=True)

        bundle = {
            "export_id": export_id,
            "package_kind": clean_kind,
            "approval_id": approval_id,
            "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "payload": payload,
        }
        bundle_json_str = redact_secrets(json.dumps(bundle, indent=2, ensure_ascii=False, sort_keys=True))
        json_path = export_dir / "bundle.json"
        json_path.write_text(bundle_json_str, encoding="utf-8")

        md_body = redact_secrets(
            "\n".join(
                [
                    f"# LARP AI Nexus Controlled Export — `{export_id}`",
                    "",
                    f"- **Package Kind:** `{clean_kind}`",
                    f"- **Approval ID:** `{approval_id}`",
                    f"- **Exported At:** `{bundle['exported_at']}`",
                    "",
                    "## Import Safety Notice",
                    "This bundle was produced inside LARP AI Nexus isolated storage and requires Founder review before applying to `LARP-AI-OS`.",
                    "",
                    "## Payload Summary",
                    "```json",
                    bundle_json_str,
                    "```",
                ]
            )
        )
        md_path = export_dir / "EXPORT_BUNDLE.md"
        md_path.write_text(md_body, encoding="utf-8")

        bundle_sha = hashlib.sha256(bundle_json_str.encode("utf-8")).hexdigest()
        (export_dir / "manifest.sha256").write_text(f"{bundle_sha}  bundle.json\n", encoding="utf-8")

        with self.db.connect() as conn:
            append_audit(
                conn,
                actor="founder",
                category="bridge",
                action="export_package",
                target_ref=export_id,
                detail={"package_kind": clean_kind, "approval_id": approval_id, "sha256": bundle_sha},
            )
        emit_event(
            self.db,
            event_type="corp_package_exported",
            actor="founder",
            summary=f"Staged approved export bundle {export_id} ({clean_kind})",
            detail={"export_id": export_id, "export_dir": str(export_dir)},
        )
        return {
            "export_id": export_id,
            "package_kind": clean_kind,
            "approval_id": approval_id,
            "export_dir": str(export_dir),
            "json_path": str(json_path),
            "markdown_path": str(md_path),
            "sha256": bundle_sha,
        }
