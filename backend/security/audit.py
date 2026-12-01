"""Tamper-evident SHA-256 hash-chained audit logging and structured Nexus event stream."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from typing import Any

from backend.core.database import NexusDatabase


def _canonical_entry(
    seq: int,
    event_id: str,
    actor: str,
    category: str,
    action: str,
    target_ref: str,
    detail_json: str,
    prev_hash: str,
    created_at: str,
) -> str:
    return "|".join(
        [
            str(seq),
            event_id,
            actor,
            category,
            action,
            target_ref,
            detail_json,
            prev_hash,
            created_at,
        ]
    )


def append_audit(
    conn: sqlite3.Connection,
    *,
    actor: str,
    category: str,
    action: str,
    target_ref: str = "",
    detail: dict[str, Any] | None = None,
) -> str:
    """Append a SHA-256 hash-chained row to ``audit_log`` inside the active transaction."""
    event_id = f"aud_{uuid.uuid4().hex[:16]}"
    detail_json = json.dumps(detail or {}, ensure_ascii=False, sort_keys=True)
    prev = conn.execute("SELECT seq, entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
    next_seq = (int(prev["seq"]) + 1) if prev else 1
    prev_hash = str(prev["entry_hash"]) if prev else "GENESIS"
    created_at = str(conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0])
    canonical = _canonical_entry(
        next_seq,
        event_id,
        actor,
        category,
        action,
        target_ref,
        detail_json,
        prev_hash,
        created_at,
    )
    entry_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    conn.execute(
        """INSERT INTO audit_log(
            seq, event_id, actor, category, action, target_ref, detail_json, prev_hash, entry_hash, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            next_seq,
            event_id,
            actor,
            category,
            action,
            target_ref,
            detail_json,
            prev_hash,
            entry_hash,
            created_at,
        ),
    )
    return event_id


def verify_audit_chain(db: NexusDatabase) -> dict[str, Any]:
    """Verify the entire SHA-256 hash chain over ``audit_log``."""
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM audit_log ORDER BY seq ASC").fetchall()
    expected_prev = "GENESIS"
    for row in rows:
        if str(row["prev_hash"]) != expected_prev:
            return {
                "valid": False,
                "entries": len(rows),
                "broken_seq": int(row["seq"]),
                "reason": "prev_hash mismatch",
            }
        canonical = _canonical_entry(
            int(row["seq"]),
            str(row["event_id"]),
            str(row["actor"]),
            str(row["category"]),
            str(row["action"]),
            str(row["target_ref"]),
            str(row["detail_json"]),
            str(row["prev_hash"]),
            str(row["created_at"]),
        )
        recomputed = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if recomputed != str(row["entry_hash"]):
            return {
                "valid": False,
                "entries": len(rows),
                "broken_seq": int(row["seq"]),
                "reason": "entry_hash mismatch",
            }
        expected_prev = str(row["entry_hash"])
    return {"valid": True, "entries": len(rows), "head_hash": expected_prev}


def emit_event(
    db: NexusDatabase | sqlite3.Connection,
    *,
    event_type: str,
    actor: str,
    summary: str,
    mission_id: str | None = None,
    node_id: str | None = None,
    detail: dict[str, Any] | None = None,
) -> int:
    """Emit a structured event into ``nexus_events`` and return its integer id."""
    detail_json = json.dumps(detail or {}, ensure_ascii=False, sort_keys=True)
    if isinstance(db, sqlite3.Connection):
        cur = db.execute(
            """INSERT INTO nexus_events(mission_id, node_id, event_type, actor, summary, detail_json)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (mission_id, node_id, event_type, actor, summary[:1000], detail_json),
        )
        return int(cur.lastrowid or 0)
    with db.connect() as conn:
        cur = conn.execute(
            """INSERT INTO nexus_events(mission_id, node_id, event_type, actor, summary, detail_json)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (mission_id, node_id, event_type, actor, summary[:1000], detail_json),
        )
        return int(cur.lastrowid or 0)


def list_audit_entries(
    db: NexusDatabase, *, limit: int = 100, category: str | None = None
) -> list[dict[str, Any]]:
    """Return recent audit log entries ordered newest-first."""
    safe_limit = max(1, min(int(limit), 500))
    with db.connect() as conn:
        if category:
            rows = conn.execute(
                "SELECT * FROM audit_log WHERE category=? ORDER BY seq DESC LIMIT ?",
                (category, safe_limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM audit_log ORDER BY seq DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        try:
            item["detail"] = json.loads(item.get("detail_json") or "{}")
        except json.JSONDecodeError:
            item["detail"] = {}
        out.append(item)
    return out


def list_events(
    db: NexusDatabase, *, limit: int = 100, mission_id: str | None = None
) -> list[dict[str, Any]]:
    """Return recent Nexus events ordered newest-first."""
    safe_limit = max(1, min(int(limit), 500))
    with db.connect() as conn:
        if mission_id:
            rows = conn.execute(
                "SELECT * FROM nexus_events WHERE mission_id=? ORDER BY id DESC LIMIT ?",
                (mission_id, safe_limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM nexus_events ORDER BY id DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        try:
            item["detail"] = json.loads(item.get("detail_json") or "{}")
        except json.JSONDecodeError:
            item["detail"] = {}
        out.append(item)
    return out
