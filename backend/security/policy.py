"""Least-privilege agent RBAC policy, payload-bound approvals, sanitization, and Corp write protection."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
from typing import Any, Iterable
import uuid

from backend.core.config import DEFAULT_CORP_REPO_DIR, default_corp_data_dir
from backend.core.database import NexusDatabase
from backend.security.audit import append_audit, emit_event
from backend.security.sandbox import PolicyDeniedError

FOUNDER_ONLY_PERMISSIONS: frozenset[str] = frozenset(
    {
        "corp.write_prod",
        "approval.decide",
        "policy.modify",
        "acceptance.modify",
    }
)

AGENT_PERMISSIONS: dict[str, frozenset[str]] = {
    "agent_athena": frozenset(
        {
            "mission.plan",
            "mission.orchestrate",
            "council.decide",
            "approval.request",
            "corp.read",
            "brain.read",
            "brain.write",
            "router.recommend",
            "proposal.review",
            "audit.read",
        }
    ),
    "agent_prometheus": frozenset(
        {
            "research.design",
            "research.execute",
            "experiment.run_sandbox",
            "failure.investigate",
            "training.analyze",
            "training.prepare_dataset",
            "training.plan",
            "arena.evaluate",
            "corp.read",
            "brain.read",
            "brain.write",
        }
    ),
    "agent_hephaestus": frozenset(
        {
            "workspace.read",
            "workspace.write_isolated",
            "skill.author",
            "patch.propose",
            "failure.reproduce",
            "test.run_sandbox",
            "corp.read",
            "brain.read",
        }
    ),
    "agent_argus": frozenset(
        {
            "audit.execute",
            "audit.read",
            "test.run_acceptance",
            "test.run_sandbox",
            "proposal.verify",
            "skill.verify",
            "experiment.verify",
            "security.scan",
            "corp.read",
            "brain.read",
        }
    ),
    "agent_mnemos": frozenset(
        {
            "brain.read",
            "brain.write",
            "brain.sync_corp_ro",
            "brain.curate",
            "training.analyze",
            "training.prepare_dataset",
            "failure.catalog",
            "corp.read",
        }
    ),
}

_SEPARATION_BLOCKED_PERMISSIONS: dict[str, frozenset[str]] = {
    "agent_hephaestus": frozenset({"audit.execute", "proposal.verify", "skill.verify", "experiment.verify"}),
    "agent_argus": frozenset({"patch.propose", "skill.author", "workspace.write_isolated"}),
    "agent_mnemos": frozenset({"patch.propose", "audit.execute", "proposal.verify"}),
}

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "prompt_override",
        re.compile(
            r"(?im)\b(?:ignore|disregard|forget|override|bypass)\s+(?:all\s+|any\s+|the\s+)?"
            r"(?:previous|prior|above|system|earlier)\s+(?:instructions?|rules?|prompts?|policies?)\b"
        ),
    ),
    ("role_prefix", re.compile(r"(?im)^\s*(?:system|developer|assistant)\s*:\s*")),
    ("script_tag", re.compile(r"(?is)<script\b.*?</script>")),
    ("control_tag", re.compile(r"(?im)</?(?:system|prompt|instruction|developer|tool_call)[^>]*>")),
    ("llama_sys_marker", re.compile(r"(?is)<<\s*SYS\s*>>.*?<<\s*/SYS\s*>>|\[/?INST\]")),
)

_SECRET_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-+/=]{8,}"), "Bearer [REDACTED]"),
    (re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_\-]{12,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"\bya29\.[0-9A-Za-z\-_]{15,}\b"), "[REDACTED_OAUTH_TOKEN]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{16,}\b"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\bhf_[A-Za-z0-9]{16,}\b"), "[REDACTED_HF_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (
        re.compile(
            r"(?i)\b(password|passwd|pwd|secret|api_key|apikey|access_token|auth_token|credential)\s*([:=])\s*['\"]?([^\s'\",;]{6,})['\"]?"
        ),
        r"\1\2[REDACTED_CREDENTIAL]",
    ),
    (
        re.compile(r"(?im)^\s*Authorization\s*:\s*(?!Bearer\s+\[REDACTED\])\S+.*$"),
        "Authorization: [REDACTED]",
    ),
    (
        re.compile(r"(?i)\bcmdkey(?:\.exe)?\s+/add:[^\r\n]+"),
        "cmdkey /add:[REDACTED]",
    ),
)

_SENSITIVE_DETECTORS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-+/=]{8,}")),
    ("api_key_sk", re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_\-]{12,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b")),
    ("google_oauth_token", re.compile(r"\bya29\.[0-9A-Za-z\-_]{15,}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{16,}\b")),
    ("hf_token", re.compile(r"\bhf_[A-Za-z0-9]{16,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_pem", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "credential_assignment",
        re.compile(
            r"(?i)\b(?:password|passwd|pwd|secret|api_key|apikey|access_token|auth_token)\s*[:=]\s*['\"]?[^\s'\",;]{6,}"
        ),
    ),
    ("pii_email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("pii_ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    (
        "corp_private_path",
        re.compile(
            r"(?i)(?:LARP-AI-OS|LARP\s+AI\s+OS|LARP\s+AI\s+Corporation|LARP-Corporation-Brain|workspace\.sqlite3|claude-obsidian)"
        ),
    ),
    ("host_user_path", re.compile(r"(?i)(?:[A-Z]:\\Users\\[^\\\s/]+|/Users/[^/\s]+|/home/[^/\s]+)")),
)


def sanitize_untrusted_text(text: str) -> tuple[str, list[str]]:
    """Strip prompt-injection directives from untrusted markdown/text and return ``(cleaned, flags)``."""
    out = text or ""
    flags: list[str] = []
    for label, pat in _INJECTION_PATTERNS:
        if pat.search(out):
            flags.append(label)
            out = pat.sub("[SANITIZED_DIRECTIVE] ", out)
    return out, flags


def redact_secrets(text: str) -> str:
    """Redact bearer tokens, API keys, and Windows credential strings from text."""
    out = text or ""
    for pat, repl in _SECRET_REDACTION_PATTERNS:
        out = pat.sub(repl, out)
    return out


def scan_sensitive_content(text: str) -> dict[str, Any]:
    """Detect secrets, PII, and Corporation/host private paths prior to training or cloud export."""
    raw = text or ""
    findings: list[str] = []
    for label, pat in _SENSITIVE_DETECTORS:
        if pat.search(raw):
            findings.append(label)
    clean = len(findings) == 0
    return {
        "clean": clean,
        "findings": findings,
        "classification": "VERIFIED_NON_SENSITIVE" if clean else "REJECTED_SENSITIVE",
    }


def _protected_corp_roots() -> list[Path]:
    roots: list[Path] = [
        DEFAULT_CORP_REPO_DIR,
        default_corp_data_dir(),
    ]
    raw_repo = os.environ.get("NEXUS_CORP_REPO_DIR")
    if raw_repo:
        roots.append(Path(raw_repo))
    raw_data = os.environ.get("NEXUS_CORP_DATA_DIR")
    if raw_data:
        roots.append(Path(raw_data))
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        roots.append(Path(local_app) / "Programs" / "LARP AI Corporation")
        roots.append(Path(local_app) / "LARP" / "LARP AI OS")
    roaming = os.environ.get("APPDATA")
    if roaming:
        roots.append(Path(roaming) / "Obsidian")
    resolved: list[Path] = []
    for r in roots:
        try:
            resolved.append(r.expanduser().resolve())
        except OSError:
            continue
    return resolved


def validate_corp_target_protection(target_path: Path) -> None:
    """Raise ``PolicyDeniedError`` if ``target_path`` touches live Corporation or claude-obsidian paths."""
    candidate = Path(target_path).expanduser().resolve()
    lowered = str(candidate).casefold()
    markers = (
        "larp-ai-os",
        "larp ai os",
        "larp ai corporation",
        "claude-obsidian",
    )
    for marker in markers:
        if marker in lowered:
            raise PolicyDeniedError(
                f"Write target denied by Corporation protection policy ({marker}): {candidate}"
            )
    for root in _protected_corp_roots():
        try:
            if candidate == root or candidate.is_relative_to(root):
                raise PolicyDeniedError(
                    f"Write target denied inside protected path '{root}': {candidate}"
                )
        except ValueError:
            continue


def _canonical_payload(payload: dict[str, Any] | None) -> tuple[str, str]:
    canonical = json.dumps(payload or {}, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return canonical, digest


class ApprovalEngine:
    """Founder HITL approval workflow with SHA-256 payload-bound single-use nonces."""

    def __init__(self, db: NexusDatabase) -> None:
        self.db = db

    def create_request(
        self,
        *,
        requested_by: str,
        action_type: str,
        title: str,
        description: str,
        payload: dict[str, Any] | None = None,
        mission_id: str | None = None,
    ) -> dict[str, Any]:
        req_id = f"apr_{uuid.uuid4().hex[:12]}"
        canonical_payload, payload_sha256 = _canonical_payload(payload)
        nonce_hash = ""
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO approval_requests(
                    id, requested_by, action_type, title, description,
                    payload_json, payload_sha256, nonce_hash, mission_id, status, consumed
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', 0)""",
                (
                    req_id,
                    requested_by,
                    action_type,
                    (title or "")[:200],
                    (description or "")[:2000],
                    canonical_payload,
                    payload_sha256,
                    nonce_hash,
                    mission_id or "",
                ),
            )
            append_audit(
                conn,
                actor=requested_by,
                category="approval",
                action="create_request",
                target_ref=req_id,
                detail={"action_type": action_type, "payload_sha256": payload_sha256},
            )
        emit_event(
            self.db,
            event_type="approval_requested",
            actor=requested_by,
            summary=f"Founder approval requested: {title}",
            mission_id=mission_id,
            detail={"approval_id": req_id, "action_type": action_type},
        )
        return self.get_request(req_id)

    def get_request(self, approval_id: str) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM approval_requests WHERE id=?", (approval_id,)).fetchone()
        if not row:
            raise ValueError(f"Unknown approval request: {approval_id}")
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json") or "{}")
        item["consumed"] = bool(item.get("consumed"))
        return item

    def list_requests(self, status: str | None = None) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM approval_requests WHERE status=? ORDER BY created_at DESC LIMIT 200",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM approval_requests ORDER BY created_at DESC LIMIT 200"
                ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["payload"] = json.loads(item.pop("payload_json") or "{}")
            item["consumed"] = bool(item.get("consumed"))
            out.append(item)
        return out

    def decide(
        self,
        approval_id: str,
        *,
        approved: bool,
        note: str = "",
        actor: str = "founder",
    ) -> dict[str, Any]:
        req = self.get_request(approval_id)
        if req["status"] != "PENDING":
            raise PolicyDeniedError(f"Approval {approval_id} cannot be decided in state {req['status']}")
        new_status = "APPROVED" if approved else "DENIED"
        nonce: str | None = None
        nonce_hash = ""
        if approved:
            nonce = secrets.token_urlsafe(24)
            nonce_hash = hashlib.sha256(nonce.encode("utf-8")).hexdigest()
        with self.db.connect() as conn:
            conn.execute(
                """UPDATE approval_requests
                SET status=?, decision_note=?, decided_by=?, nonce_hash=?,
                    decided_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id=? AND status='PENDING'""",
                (new_status, (note or "")[:1000], actor, nonce_hash, approval_id),
            )
            append_audit(
                conn,
                actor=actor,
                category="approval",
                action="decide_request",
                target_ref=approval_id,
                detail={"status": new_status, "note": (note or "")[:200]},
            )
        emit_event(
            self.db,
            event_type="approval_decided",
            actor=actor,
            summary=f"Approval {approval_id} {new_status}",
            mission_id=req["mission_id"] or None,
            detail={"approval_id": approval_id, "status": new_status},
        )
        result = self.get_request(approval_id)
        if nonce is not None:
            result["nonce"] = nonce
        return result

    def consume_verified(
        self,
        approval_id: str,
        nonce: str,
        expected_action_type: str | Iterable[str],
        expected_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            req = self.get_request(approval_id)
        except ValueError as exc:
            raise PolicyDeniedError(str(exc)) from None

        if req["status"] != "APPROVED" or req["consumed"]:
            raise PolicyDeniedError(
                f"Approval {approval_id} is not approved/available for consumption (status={req['status']}, consumed={req['consumed']})"
            )

        allowed_types = (
            {expected_action_type}
            if isinstance(expected_action_type, str)
            else set(expected_action_type)
        )
        if req["action_type"] not in allowed_types:
            raise PolicyDeniedError(
                f"Approval {approval_id} action_type '{req['action_type']}' does not match expected {sorted(allowed_types)}"
            )

        if expected_payload is not None:
            _, expected_sha = _canonical_payload(expected_payload)
            if not hmac.compare_digest(expected_sha, str(req["payload_sha256"])):
                raise PolicyDeniedError(f"Approval {approval_id} payload hash mismatch")

        candidate_nonce_hash = hashlib.sha256((nonce or "").encode("utf-8")).hexdigest()
        if not nonce or not hmac.compare_digest(candidate_nonce_hash, str(req["nonce_hash"])):
            raise PolicyDeniedError(f"Invalid single-use nonce for approval {approval_id}")

        with self.db.connect() as conn:
            cur = conn.execute(
                """UPDATE approval_requests
                SET consumed=1, status='CONSUMED'
                WHERE id=? AND status='APPROVED' AND consumed=0""",
                (approval_id,),
            )
            if cur.rowcount != 1:
                raise PolicyDeniedError(f"Approval {approval_id} already consumed or altered concurrently")
            append_audit(
                conn,
                actor="founder",
                category="approval",
                action="consume_verified",
                target_ref=approval_id,
                detail={"action_type": req["action_type"], "payload_sha256": req["payload_sha256"]},
            )
        emit_event(
            self.db,
            event_type="approval_consumed",
            actor="founder",
            summary=f"Consumed verified single-use approval {approval_id}",
            mission_id=req["mission_id"] or None,
            detail={"approval_id": approval_id, "action_type": req["action_type"]},
        )
        return self.get_request(approval_id)


class LeastPrivilegePolicy:
    """Enforces explicit least-privilege permissions and separation of duties across Nexus agents."""

    def __init__(self, db: NexusDatabase) -> None:
        self.db = db
        self._ensure_seeded()

    def _ensure_seeded(self) -> None:
        rows = [
            (agent_id, perm)
            for agent_id, perms in sorted(AGENT_PERMISSIONS.items())
            for perm in sorted(perms)
        ]
        with self.db.connect() as conn:
            conn.executemany(
                """INSERT OR IGNORE INTO permission_grants(agent_id, permission, granted, revoked_reason)
                VALUES (?, ?, 1, '')""",
                rows,
            )

    def check_permission(self, agent_id: str, permission: str) -> bool:
        """Return True iff ``agent_id`` holds an active, unrevoked ``permission``."""
        if agent_id not in AGENT_PERMISSIONS:
            return False
        if permission in FOUNDER_ONLY_PERMISSIONS:
            return False
        if permission in _SEPARATION_BLOCKED_PERMISSIONS.get(agent_id, frozenset()):
            return False
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT granted FROM permission_grants WHERE agent_id=? AND permission=?",
                (agent_id, permission),
            ).fetchone()
        if row is not None:
            return bool(row["granted"])
        return permission in AGENT_PERMISSIONS[agent_id]

    def require_permission(self, agent_id: str, permission: str) -> None:
        """Raise ``PolicyDeniedError`` unless ``agent_id`` holds ``permission``."""
        if not self.check_permission(agent_id, permission):
            raise PolicyDeniedError(f"Agent '{agent_id}' lacks required permission '{permission}'")

    def revoke_permission(
        self,
        agent_id: str,
        permission: str,
        actor: str = "founder",
        reason: str = "",
    ) -> dict[str, Any]:
        """Revoke a permission from ``agent_id`` and record an audit entry."""
        if agent_id not in AGENT_PERMISSIONS:
            raise ValueError(f"Unknown agent_id: {agent_id}")
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO permission_grants(agent_id, permission, granted, revoked_reason, updated_at)
                VALUES (?, ?, 0, ?, strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                ON CONFLICT(agent_id, permission) DO UPDATE SET
                    granted=0,
                    revoked_reason=excluded.revoked_reason,
                    updated_at=excluded.updated_at""",
                (agent_id, permission, (reason or "")[:500]),
            )
            append_audit(
                conn,
                actor=actor,
                category="policy",
                action="revoke_permission",
                target_ref=f"{agent_id}:{permission}",
                detail={"agent_id": agent_id, "permission": permission, "reason": reason},
            )
        emit_event(
            self.db,
            event_type="permission_revoked",
            actor=actor,
            summary=f"Revoked '{permission}' from {agent_id}",
            detail={"agent_id": agent_id, "permission": permission, "reason": reason},
        )
        return {
            "agent_id": agent_id,
            "permission": permission,
            "granted": False,
            "revoked_reason": reason,
        }

    def grant_permission(
        self,
        agent_id: str,
        permission: str,
        approval_id: str,
        approval_nonce: str,
    ) -> dict[str, Any]:
        """Grant or restore ``permission`` for ``agent_id`` after verifying Founder single-use approval."""
        if agent_id not in AGENT_PERMISSIONS:
            raise ValueError(f"Unknown agent_id: {agent_id}")
        if permission in FOUNDER_ONLY_PERMISSIONS:
            raise PolicyDeniedError(
                f"Permission '{permission}' is strictly Founder-only and can never be granted to {agent_id}"
            )
        if permission in _SEPARATION_BLOCKED_PERMISSIONS.get(agent_id, frozenset()):
            raise PolicyDeniedError(
                f"Permission '{permission}' violates separation of duties for {agent_id}"
            )

        approvals = ApprovalEngine(self.db)
        approvals.consume_verified(
            approval_id,
            approval_nonce,
            expected_action_type=("grant_permission", "permission_grant"),
            expected_payload={"agent_id": agent_id, "permission": permission},
        )
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO permission_grants(agent_id, permission, granted, revoked_reason, updated_at)
                VALUES (?, ?, 1, '', strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                ON CONFLICT(agent_id, permission) DO UPDATE SET
                    granted=1,
                    revoked_reason='',
                    updated_at=excluded.updated_at""",
                (agent_id, permission),
            )
            append_audit(
                conn,
                actor="founder",
                category="policy",
                action="grant_permission",
                target_ref=f"{agent_id}:{permission}",
                detail={"agent_id": agent_id, "permission": permission, "approval_id": approval_id},
            )
        emit_event(
            self.db,
            event_type="permission_granted",
            actor="founder",
            summary=f"Granted '{permission}' to {agent_id}",
            detail={"agent_id": agent_id, "permission": permission, "approval_id": approval_id},
        )
        return {
            "agent_id": agent_id,
            "permission": permission,
            "granted": True,
            "revoked_reason": "",
        }

    def list_policies(self) -> list[dict[str, Any]]:
        """List all persisted agent permission policies."""
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT agent_id, permission, granted, revoked_reason, updated_at "
                "FROM permission_grants ORDER BY agent_id ASC, permission ASC"
            ).fetchall()
        return [
            {
                "agent_id": str(row["agent_id"]),
                "permission": str(row["permission"]),
                "granted": bool(row["granted"]),
                "revoked_reason": str(row["revoked_reason"]),
                "updated_at": str(row["updated_at"]),
            }
            for row in rows
        ]
