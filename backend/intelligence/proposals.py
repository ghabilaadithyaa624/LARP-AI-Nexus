"""12-Stage Controlled Improvement Proposal Engine (isolated worktree -> ARGUS audit -> Founder approval -> stage/rollback)."""
from __future__ import annotations

from datetime import datetime, timezone
import difflib
import hashlib
import json
from pathlib import Path
import re
import shutil
from typing import Any
import uuid

from backend.core.config import NexusConfig
from backend.core.database import NexusDatabase
from backend.security.audit import append_audit, emit_event
from backend.security.policy import (
    ApprovalEngine,
    LeastPrivilegePolicy,
    scan_sensitive_content,
    validate_corp_target_protection,
)
from backend.security.sandbox import (
    PolicyDeniedError,
    ensure_isolated_workspace,
    resolve_jailed_path,
    run_sandboxed_python,
)

PROTECTED_COMPONENT_MARKERS: tuple[str, ...] = (
    "backend/security/",
    "backend/lcie/governance.py",
    "backend/lcie/sandbox.py",
    "backend/lcie/acceptance.py",
    "backend/lcie/verification.py",
    "backend/lcie/tools.py",
    "apps/desktop/src-tauri/",
    "larp-backend",
    "larp-nexus-backend",
    ".exe",
)

_UNSAFE_PRIMITIVE_RE = re.compile(
    r"(?:subprocess\.\w+\([^)]*shell\s*=\s*True|\beval\s*\(|\bexec\s*\(|\bos\.system\s*\()"
)


def _scan_proposal_payload(
    affected_files: list[str],
    proposed_diff: str,
    candidate_edits: dict[str, Any],
) -> dict[str, Any]:
    violations: list[str] = []
    all_paths = list(dict.fromkeys([*affected_files, *list(candidate_edits.keys())]))
    for rel in all_paths:
        raw = str(rel or "").strip()
        if not raw or raw.startswith(("/", "\\", "//", "\\\\")) or ":" in raw or ".." in raw.replace("\\", "/").split("/"):
            violations.append(f"Unsafe or non-relative affected path: {rel}")
            continue
        norm = raw.replace("\\", "/").casefold()
        if norm.startswith(".git") or "/.git" in norm or norm.startswith(".env") or "/.env" in norm:
            violations.append(f"Protected repository/env path: {rel}")
        if any(marker.casefold() in norm for marker in PROTECTED_COMPONENT_MARKERS):
            violations.append(f"Protected governance/sandbox/acceptance path touched: {rel}")

    corpus_parts = [proposed_diff or ""]
    for val in candidate_edits.values():
        if isinstance(val, str):
            corpus_parts.append(val)
        elif isinstance(val, dict):
            corpus_parts.append(str(val.get("content") or val.get("replace") or ""))
    corpus = "\n".join(corpus_parts)

    if _UNSAFE_PRIMITIVE_RE.search(corpus):
        violations.append("Unsafe command/code primitive (shell=True / eval / exec / os.system) detected")

    sensitive = scan_sensitive_content(corpus)
    secret_findings = [
        f
        for f in sensitive["findings"]
        if f not in ("corp_private_path", "host_user_path")
    ]
    if secret_findings:
        violations.append(f"Sensitive credentials detected in proposal payload: {secret_findings}")

    return {"security_passed": len(violations) == 0, "violations": violations}


class ProposalEngine:
    """Manages isolated proposal authoring, ARGUS verification, Founder approval, staging, and rollback."""

    def __init__(
        self,
        db: NexusDatabase,
        config: NexusConfig,
        policy: LeastPrivilegePolicy,
        approvals: ApprovalEngine,
    ) -> None:
        self.db = db
        self.config = config
        self.policy = policy
        self.approvals = approvals

    def create_proposal(
        self,
        *,
        proposer_agent_id: str,
        title: str,
        source_version: str,
        source_commit: str,
        problem_statement: str,
        evidence: list[str],
        affected_files: list[str],
        proposed_diff: str,
        candidate_edits: dict[str, Any],
        expected_benefits: str,
        regression_risks: str,
        rollback_instructions: str,
        test_targets: list[str] | None = None,
    ) -> dict[str, Any]:
        """Stage 1-4: Validate proposer permission, Corp target protection, and security scan; store proposal."""
        self.policy.require_permission(proposer_agent_id, "patch.propose")
        if not (title or "").strip() or not (problem_statement or "").strip():
            raise ValueError("Proposal requires non-empty title and problem_statement")
        if not affected_files:
            raise ValueError("Proposal requires non-empty affected_files")
        if not (rollback_instructions or "").strip():
            raise ValueError("Proposal requires explicit rollback_instructions")
        if not (proposed_diff or "").strip() and not candidate_edits:
            raise ValueError("Proposal requires proposed_diff or candidate_edits")

        for path_str in [*affected_files, *list(candidate_edits.keys())]:
            p = Path(path_str)
            if p.is_absolute():
                validate_corp_target_protection(p)

        sec = _scan_proposal_payload(affected_files, proposed_diff, candidate_edits)
        if not sec["security_passed"]:
            raise PolicyDeniedError("; ".join(sec["violations"]))

        pid = f"prop_{uuid.uuid4().hex[:12]}"
        install_instructions = (
            f"1. Review patch.diff and candidate_files/ in staged export.\n"
            f"2. Apply exclusively to target commit {source_commit or 'HEAD'} after Founder sign-off.\n"
            f"3. Run verification tests: {', '.join(test_targets or ['pytest -q'])}."
        )
        perf_meta = {"test_targets": list(test_targets or []), "workflow_stage": "PROPOSED"}

        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO improvement_proposals(
                    id, proposer_agent_id, title, source_version, source_commit,
                    problem_statement, evidence_json, affected_files_json,
                    proposed_diff, candidate_edits_json, expected_benefits,
                    regression_risks, security_implications, security_review_json,
                    perf_comparison_json, installation_instructions, rollback_instructions, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'DRAFT')""",
                (
                    pid,
                    proposer_agent_id,
                    title.strip()[:240],
                    (source_version or "")[:64],
                    (source_commit or "")[:64],
                    problem_statement.strip()[:2000],
                    json.dumps(list(evidence or []), ensure_ascii=False),
                    json.dumps(list(affected_files), ensure_ascii=False),
                    (proposed_diff or "")[:60000],
                    json.dumps(candidate_edits or {}, ensure_ascii=False),
                    (expected_benefits or "")[:1000],
                    (regression_risks or "")[:1000],
                    "Security scan passed at authoring stage; pending isolated ARGUS verification.",
                    json.dumps(sec, ensure_ascii=False),
                    json.dumps(perf_meta, ensure_ascii=False),
                    install_instructions,
                    rollback_instructions.strip()[:2000],
                ),
            )
            append_audit(
                conn,
                actor=proposer_agent_id,
                category="proposals",
                action="create_proposal",
                target_ref=pid,
                detail={"title": title.strip()[:120], "affected_files": affected_files},
            )
        emit_event(
            self.db,
            event_type="proposal_created",
            actor=proposer_agent_id,
            summary=f"Created improvement proposal {pid}: {title.strip()[:100]}",
            detail={"proposal_id": pid},
        )
        return self.get_proposal(pid)

    def _prepare_isolated_worktree(self, proposal: dict[str, Any]) -> Path:
        pid = proposal["id"]
        wt_dir = ensure_isolated_workspace(self.config.data_dir, f"wt-{pid}", initialize_git=True)
        validate_corp_target_protection(wt_dir)

        corp_repo = self.config.corp_repo_dir
        if corp_repo and corp_repo.is_dir():
            for sub in ("backend", "tests", "scripts"):
                src_sub = corp_repo / sub
                if src_sub.is_dir():
                    shutil.copytree(
                        src_sub,
                        wt_dir / sub,
                        dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", ".git"),
                    )
            for rel_f in proposal["affected_files"]:
                src_file = corp_repo / rel_f
                if src_file.is_file():
                    dest_file = resolve_jailed_path(wt_dir, rel_f)
                    dest_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_file, dest_file)
        return wt_dir

    @staticmethod
    def _apply_candidate_edits(wt_dir: Path, candidate_edits: dict[str, Any]) -> list[str]:
        generated_diffs: list[str] = []
        for rel_path, spec in (candidate_edits or {}).items():
            target = resolve_jailed_path(wt_dir, rel_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            before = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
            if isinstance(spec, str):
                after = spec
            elif isinstance(spec, dict):
                if "content" in spec:
                    after = str(spec["content"])
                elif "search" in spec and "replace" in spec:
                    search = str(spec["search"])
                    if search not in before:
                        raise ValueError(f"Search block not found in isolated worktree file: {rel_path}")
                    after = before.replace(search, str(spec["replace"]), 1)
                else:
                    raise ValueError(f"Unsupported candidate edit dict spec for {rel_path}")
            else:
                raise ValueError(f"Unsupported candidate edit type for {rel_path}")
            target.write_text(after, encoding="utf-8")
            diff = "".join(
                difflib.unified_diff(
                    before.splitlines(keepends=True),
                    after.splitlines(keepends=True),
                    fromfile=f"a/{rel_path}",
                    tofile=f"b/{rel_path}",
                )
            )
            if diff:
                generated_diffs.append(diff)
        return generated_diffs

    def verify_proposal_isolated(
        self,
        proposal_id: str,
        *,
        verifier_agent_id: str = "agent_argus",
    ) -> dict[str, Any]:
        """Stage 5-7: Apply proposal in isolated Nexus worktree, run security + pytest under ARGUS."""
        prop = self.get_proposal(proposal_id)
        if verifier_agent_id == prop["proposer_agent_id"]:
            raise PolicyDeniedError(
                f"Separation of duties violation: proposer '{verifier_agent_id}' cannot verify their own proposal."
            )
        self.policy.require_permission(verifier_agent_id, "proposal.verify")

        wt_dir = self._prepare_isolated_worktree(prop)
        diffs = self._apply_candidate_edits(wt_dir, prop["candidate_edits"])
        combined_diff = prop["proposed_diff"] or "\n".join(diffs)

        sec = _scan_proposal_payload(prop["affected_files"], combined_diff, prop["candidate_edits"])
        test_targets = list((prop.get("perf_comparison") or {}).get("test_targets") or [])

        if test_targets:
            safe_targets = [str(resolve_jailed_path(wt_dir, t).relative_to(wt_dir)) for t in test_targets]
            py_res = run_sandboxed_python(wt_dir, ["-m", "pytest", "-q", "--tb=short", *safe_targets], timeout=45.0)
            command_used = f"pytest -q --tb=short {' '.join(safe_targets)}"
        elif (wt_dir / "tests").is_dir() and any((wt_dir / "tests").rglob("test_*.py")):
            py_res = run_sandboxed_python(wt_dir, ["-m", "pytest", "-q", "--tb=short", "tests"], timeout=45.0)
            command_used = "pytest -q --tb=short tests"
        else:
            py_files = [
                p.relative_to(wt_dir).as_posix()
                for p in sorted(wt_dir.rglob("*.py"))
                if ".nexus_tmp" not in p.parts
            ]
            if py_files:
                py_res = run_sandboxed_python(wt_dir, ["-m", "py_compile", *py_files], timeout=25.0)
                command_used = f"py_compile {len(py_files)} files"
            else:
                py_res = run_sandboxed_python(wt_dir, ["-c", "print('NO_PY_FILES_OK')"], timeout=10.0)
                command_used = "python -c sanity"

        tests_passed = py_res.exit_code == 0 and not py_res.timed_out
        sec_passed = bool(sec["security_passed"])
        final_status = "VERIFIED_ISOLATED" if (tests_passed and sec_passed) else "VERIFICATION_FAILED"

        test_results = {
            "passed": tests_passed,
            "exit_code": py_res.exit_code,
            "timed_out": py_res.timed_out,
            "duration_ms": py_res.duration_ms,
            "isolation_mode": py_res.isolation_mode,
            "command": command_used,
            "output_excerpt": (py_res.stdout + "\n" + py_res.stderr).strip()[:2000],
        }
        perf = dict(prop.get("perf_comparison") or {})
        perf["workflow_stage"] = "VERIFIED" if final_status == "VERIFIED_ISOLATED" else "VERIFICATION_FAILED"
        perf["duration_ms"] = py_res.duration_ms

        with self.db.connect() as conn:
            conn.execute(
                """UPDATE improvement_proposals
                SET reviewer_agent_id=?, proposed_diff=?, security_review_json=?,
                    test_results_json=?, perf_comparison_json=?, worktree_path=?, status=?,
                    updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id=?""",
                (
                    verifier_agent_id,
                    combined_diff[:60000],
                    json.dumps(sec, ensure_ascii=False),
                    json.dumps(test_results, ensure_ascii=False),
                    json.dumps(perf, ensure_ascii=False),
                    str(wt_dir),
                    final_status,
                    proposal_id,
                ),
            )
            append_audit(
                conn,
                actor=verifier_agent_id,
                category="proposals",
                action="verify_proposal_isolated",
                target_ref=proposal_id,
                detail={
                    "status": final_status,
                    "tests_passed": tests_passed,
                    "security_passed": sec_passed,
                    "isolation_mode": py_res.isolation_mode,
                    "worktree_path": str(wt_dir),
                },
            )
        emit_event(
            self.db,
            event_type="proposal_verified" if final_status == "VERIFIED_ISOLATED" else "proposal_verification_failed",
            actor=verifier_agent_id,
            summary=f"Proposal {proposal_id} isolated verification -> {final_status}",
            detail={"proposal_id": proposal_id, "status": final_status},
        )
        return self.get_proposal(proposal_id)

    def request_founder_approval(
        self, proposal_id: str, requested_by: str = "agent_athena"
    ) -> dict[str, Any]:
        """Stage 8-9: Request Founder HITL approval for an independently verified proposal."""
        prop = self.get_proposal(proposal_id)
        if prop["status"] != "VERIFIED_ISOLATED":
            raise PolicyDeniedError(
                f"Proposal {proposal_id} must be VERIFIED_ISOLATED before requesting Founder approval (current={prop['status']})"
            )
        self.policy.require_permission(requested_by, "approval.request")

        payload = {
            "proposal_id": proposal_id,
            "affected_files": prop["affected_files"],
            "source_commit": prop["source_commit"],
        }
        apr = self.approvals.create_request(
            requested_by=requested_by,
            action_type="proposal_stage",
            title=f"Stage Proposal: {prop['title']}",
            description=prop["problem_statement"],
            payload=payload,
        )
        perf = dict(prop.get("perf_comparison") or {})
        perf["workflow_stage"] = "PENDING_APPROVAL"
        with self.db.connect() as conn:
            conn.execute(
                """UPDATE improvement_proposals
                SET approval_id=?, status='PENDING_APPROVAL', perf_comparison_json=?,
                    updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id=?""",
                (apr["id"], json.dumps(perf, ensure_ascii=False), proposal_id),
            )
        return {"proposal": self.get_proposal(proposal_id), "approval": apr}

    def approve_and_stage_package(
        self,
        proposal_id: str,
        approval_id: str,
        approval_nonce: str,
        actor: str = "founder",
    ) -> dict[str, Any]:
        """Stage 10-11: Consume verified single-use approval and write staged Corp export bundle."""
        prop = self.get_proposal(proposal_id)
        if prop["approval_id"] and prop["approval_id"] != approval_id:
            raise PolicyDeniedError(
                f"Approval id mismatch for proposal {proposal_id}: expected {prop['approval_id']}, got {approval_id}"
            )
        expected_payload = {
            "proposal_id": proposal_id,
            "affected_files": prop["affected_files"],
            "source_commit": prop["source_commit"],
        }
        self.approvals.consume_verified(
            approval_id,
            approval_nonce,
            expected_action_type="proposal_stage",
            expected_payload=expected_payload,
        )

        pkg_dir = (self.config.data_dir / "proposals" / proposal_id).resolve()
        validate_corp_target_protection(pkg_dir)
        pkg_dir.mkdir(parents=True, exist_ok=True)

        (pkg_dir / "patch.diff").write_text(prop["proposed_diff"] or "", encoding="utf-8")
        cand_dir = pkg_dir / "candidate_files"
        cand_dir.mkdir(exist_ok=True)
        wt_path = Path(prop["worktree_path"]) if prop.get("worktree_path") else None
        for rel_path in prop["affected_files"]:
            dst = resolve_jailed_path(cand_dir, rel_path)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if wt_path and (wt_path / rel_path).is_file():
                shutil.copy2(wt_path / rel_path, dst)
            elif rel_path in prop["candidate_edits"]:
                val = prop["candidate_edits"][rel_path]
                text = val if isinstance(val, str) else str(val.get("content") or "")
                dst.write_text(text, encoding="utf-8")

        (pkg_dir / "INSTALL.md").write_text(
            "\n".join(
                [
                    f"# Install Instructions — {prop['title']} ({proposal_id})",
                    "",
                    f"- **Target Version:** `{prop['source_version']}`",
                    f"- **Base Commit:** `{prop['source_commit']}`",
                    f"- **Verified By:** `{prop['reviewer_agent_id']}`",
                    "",
                    prop["installation_instructions"],
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (pkg_dir / "ROLLBACK.md").write_text(
            "\n".join(
                [
                    f"# Rollback Instructions — {proposal_id}",
                    "",
                    prop["rollback_instructions"],
                    "",
                    "```powershell",
                    f"git -C \"$env:USERPROFILE\\Downloads\\LARP-AI-OS\" checkout -- {' '.join(prop['affected_files'])}",
                    "```",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        meta_json = json.dumps(
            {
                "proposal_id": proposal_id,
                "title": prop["title"],
                "approval_id": approval_id,
                "approved_by": actor,
                "staged_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "affected_files": prop["affected_files"],
                "test_results": prop["test_results"],
                "security_review": prop["security_review"],
            },
            indent=2,
            ensure_ascii=False,
        )
        (pkg_dir / "proposal.json").write_text(meta_json, encoding="utf-8")
        pkg_sha = hashlib.sha256((meta_json + (prop["proposed_diff"] or "")).encode("utf-8")).hexdigest()
        (pkg_dir / "manifest.sha256").write_text(f"{pkg_sha}  proposal.json+patch.diff\n", encoding="utf-8")

        perf = dict(prop.get("perf_comparison") or {})
        perf["workflow_stage"] = "STAGED_FOR_CORP"
        with self.db.connect() as conn:
            conn.execute(
                """UPDATE improvement_proposals
                SET approval_id=?, export_package_path=?, status='APPROVED_STAGED',
                    perf_comparison_json=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id=?""",
                (approval_id, str(pkg_dir), json.dumps(perf, ensure_ascii=False), proposal_id),
            )
            append_audit(
                conn,
                actor=actor,
                category="proposals",
                action="approve_and_stage_package",
                target_ref=proposal_id,
                detail={"approval_id": approval_id, "export_package_path": str(pkg_dir), "sha256": pkg_sha},
            )
        emit_event(
            self.db,
            event_type="proposal_staged",
            actor=actor,
            summary=f"Approved and staged export package for {proposal_id}",
            detail={"proposal_id": proposal_id, "export_package_path": str(pkg_dir)},
        )
        return self.get_proposal(proposal_id)

    def rollback_package(self, proposal_id: str, actor: str = "founder") -> dict[str, Any]:
        """Stage 12: Record rollback instructions/state inside Nexus without touching live Corp repo."""
        prop = self.get_proposal(proposal_id)
        pkg_dir = (self.config.data_dir / "proposals" / proposal_id).resolve()
        validate_corp_target_protection(pkg_dir)
        pkg_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "proposal_id": proposal_id,
            "rolled_back_by": actor,
            "rolled_back_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "previous_status": prop["status"],
            "rollback_instructions": prop["rollback_instructions"],
            "git_restore_command": f"git checkout {prop['source_commit'] or 'HEAD'} -- {' '.join(prop['affected_files'])}",
        }
        (pkg_dir / "ROLLBACK_RECORD.json").write_text(
            json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        perf = dict(prop.get("perf_comparison") or {})
        perf["workflow_stage"] = "ROLLED_BACK"
        with self.db.connect() as conn:
            conn.execute(
                """UPDATE improvement_proposals
                SET status='ROLLED_BACK', perf_comparison_json=?,
                    updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id=?""",
                (json.dumps(perf, ensure_ascii=False), proposal_id),
            )
            append_audit(
                conn,
                actor=actor,
                category="proposals",
                action="rollback_package",
                target_ref=proposal_id,
                detail=record,
            )
        emit_event(
            self.db,
            event_type="proposal_rolled_back",
            actor=actor,
            summary=f"Rolled back proposal {proposal_id}",
            detail={"proposal_id": proposal_id},
        )
        return self.get_proposal(proposal_id)

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["evidence"] = json.loads(item.pop("evidence_json") or "[]")
        item["affected_files"] = json.loads(item.pop("affected_files_json") or "[]")
        item["candidate_edits"] = json.loads(item.pop("candidate_edits_json") or "{}")
        item["security_review"] = json.loads(item.pop("security_review_json") or "{}")
        item["test_results"] = json.loads(item.pop("test_results_json") or "{}")
        item["perf_comparison"] = json.loads(item.pop("perf_comparison_json") or "{}")
        item["workflow_stage"] = item["perf_comparison"].get("workflow_stage", item["status"])
        return item

    def get_proposal(self, proposal_id: str) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM improvement_proposals WHERE id=?", (proposal_id,)
            ).fetchone()
        if not row:
            raise ValueError(f"Unknown improvement proposal: {proposal_id}")
        return self._row_to_dict(row)

    def list_proposals(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM improvement_proposals ORDER BY created_at DESC LIMIT 200"
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]
