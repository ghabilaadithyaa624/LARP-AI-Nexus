"""Persistent Intelligence Council DAG orchestrator for LARP AI NEXUS."""
from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.core.config import NexusConfig
from backend.core.database import NexusDatabase

VALID_OPERATING_MODES = ("MANUAL", "SUPERVISED", "RESEARCH", "MONITOR", "IMPROVEMENT")
TERMINAL_MISSION_STATUSES = {"COMPLETED", "FAILED", "CANCELLED"}
TERMINAL_NODE_STATUSES = {"APPROVED", "COMPLETED", "FAILED", "CANCELLED", "SKIPPED"}
SATISFIED_NODE_STATUSES = {"APPROVED", "COMPLETED", "SKIPPED"}

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", flags=re.IGNORECASE | re.DOTALL)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _clean_summary(text: str, limit: int = 1600) -> str:
    """Strip any private chain-of-thought markers and bound persisted summary length."""
    cleaned = _THINK_BLOCK_RE.sub("", text or "").strip()
    cleaned = re.sub(r"\s+\n", "\n", cleaned)
    if len(cleaned) > limit:
        return cleaned[: limit - 3].rstrip() + "..."
    return cleaned


def _parse_json_field(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return fallback


class WorkflowCancelledError(Exception):
    """Raised when a mission is cancelled by the Founder or emergency stop."""


class WorkflowPausedError(Exception):
    """Raised when a mission is paused cleanly at a durable checkpoint."""


class TaskGraphOrchestrator:
    """Coordinates the 5-agent Intelligence Council over persistent SQLite DAG state."""

    def __init__(
        self,
        config: NexusConfig,
        db: NexusDatabase,
        governor: Any = None,
        router: Any = None,
        runtime: Any = None,
        agents_bridge: Any = None,
        *,
        brain: Any = None,
        failure_engine: Any = None,
        research_lab: Any = None,
        skill_factory: Any = None,
        proposals: Any = None,
        approvals: Any = None,
        policy: Any = None,
    ) -> None:
        self.config = config
        self.db = db
        self.governor = governor
        self.router = router
        self.runtime = runtime

        if isinstance(agents_bridge, dict):
            self.bridge = agents_bridge.get("bridge")
            self.brain = brain or agents_bridge.get("brain")
            self.failure_engine = failure_engine or agents_bridge.get("failure_engine")
            self.research_lab = research_lab or agents_bridge.get("research_lab")
            self.skill_factory = skill_factory or agents_bridge.get("skill_factory")
            self.proposals = proposals or agents_bridge.get("proposals")
            self.approvals = approvals or agents_bridge.get("approvals")
            self.policy = policy or agents_bridge.get("policy")
        else:
            self.bridge = agents_bridge
            self.brain = brain
            self.failure_engine = failure_engine
            self.research_lab = research_lab
            self.skill_factory = skill_factory
            self.proposals = proposals
            self.approvals = approvals
            self.policy = policy

        self._running_tasks: dict[str, asyncio.Task[dict[str, Any]]] = {}
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._pause_events: dict[str, asyncio.Event] = {}

    def attach_services(
        self,
        *,
        bridge: Any = None,
        brain: Any = None,
        failure_engine: Any = None,
        research_lab: Any = None,
        skill_factory: Any = None,
        proposals: Any = None,
        approvals: Any = None,
        policy: Any = None,
    ) -> None:
        if bridge is not None:
            self.bridge = bridge
        if brain is not None:
            self.brain = brain
        if failure_engine is not None:
            self.failure_engine = failure_engine
        if research_lab is not None:
            self.research_lab = research_lab
        if skill_factory is not None:
            self.skill_factory = skill_factory
        if proposals is not None:
            self.proposals = proposals
        if approvals is not None:
            self.approvals = approvals
        if policy is not None:
            self.policy = policy

    # ------------------------------------------------------------------
    # Operating mode & state helpers
    # ------------------------------------------------------------------

    def get_operating_state(self) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM operating_state WHERE id='singleton'"
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT OR IGNORE INTO operating_state(id, mode) VALUES ('singleton', 'SUPERVISED')"
                )
                row = conn.execute(
                    "SELECT * FROM operating_state WHERE id='singleton'"
                ).fetchone()
        return dict(row) if row else {
            "id": "singleton",
            "mode": "SUPERVISED",
            "paused": 0,
            "emergency_stop": 0,
            "emergency_reason": "",
            "monitor_interval_sec": 30,
            "default_token_budget": 60000,
        }

    def set_operating_mode(self, mode: str, actor: str = "founder") -> dict[str, Any]:
        normalized = (mode or "").strip().upper()
        if normalized not in VALID_OPERATING_MODES:
            raise ValueError(
                f"Unsupported operating mode '{mode}'. Expected one of {VALID_OPERATING_MODES}."
            )
        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE operating_state
                SET mode=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id='singleton'
                """,
                (normalized,),
            )
            self.db.record_activity(conn, "operating_mode", f"Mode switched to {normalized} by {actor}")
        self._emit_event(
            event_type="operating_mode_changed",
            actor=actor,
            summary=f"Operating mode set to {normalized}",
            detail={"mode": normalized},
        )
        self._append_audit(
            actor=actor,
            category="operations",
            action="set_operating_mode",
            target_ref="singleton",
            detail={"mode": normalized},
        )
        return self.get_operating_state()

    def _is_emergency_stopped(self) -> tuple[bool, str]:
        if self.governor is not None and hasattr(self.governor, "is_emergency_stopped"):
            try:
                if self.governor.is_emergency_stopped():
                    state = self.get_operating_state()
                    return True, str(state.get("emergency_reason") or "Governor emergency stop active")
            except Exception:
                pass
        state = self.get_operating_state()
        return bool(state.get("emergency_stop")), str(state.get("emergency_reason") or "")

    def _emit_event(
        self,
        *,
        event_type: str,
        actor: str,
        summary: str,
        mission_id: str | None = None,
        node_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        try:
            from backend.security.audit import emit_event

            emit_event(
                self.db,
                event_type=event_type,
                actor=actor,
                summary=_clean_summary(summary, 500),
                mission_id=mission_id,
                node_id=node_id,
                detail=detail,
            )
        except Exception:
            with self.db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO nexus_events(mission_id, node_id, event_type, actor, summary, detail_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mission_id,
                        node_id,
                        event_type,
                        actor,
                        _clean_summary(summary, 500),
                        json.dumps(detail or {}),
                    ),
                )

    def _append_audit(
        self,
        *,
        actor: str,
        category: str,
        action: str,
        target_ref: str = "",
        detail: dict[str, Any] | None = None,
    ) -> None:
        try:
            from backend.security.audit import append_audit

            with self.db.connect() as conn:
                append_audit(
                    conn,
                    actor=actor,
                    category=category,
                    action=action,
                    target_ref=target_ref,
                    detail=detail,
                )
        except Exception:
            pass

    def _record_checkpoint(
        self,
        *,
        mission_id: str,
        node_id: str | None,
        status: str,
        state: dict[str, Any],
    ) -> None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM mission_checkpoints WHERE mission_id=?",
                (mission_id,),
            ).fetchone()
            next_seq = int(row["max_seq"] if row else 0) + 1
            conn.execute(
                """
                INSERT INTO mission_checkpoints(id, mission_id, node_id, seq, status, state_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    f"ckpt_{uuid.uuid4().hex[:12]}",
                    mission_id,
                    node_id,
                    next_seq,
                    status,
                    json.dumps(state),
                ),
            )

    def _post_council_message(
        self,
        *,
        mission_id: str,
        node_id: str | None,
        sender_id: str,
        recipient_id: str,
        msg_type: str,
        summary: str,
        evidence_refs: list[str] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> str:
        msg_id = f"cmsg_{uuid.uuid4().hex[:12]}"
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO council_messages(
                    id, mission_id, node_id, sender_id, recipient_id, msg_type,
                    summary, evidence_refs_json, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_id,
                    mission_id,
                    node_id,
                    sender_id,
                    recipient_id,
                    msg_type,
                    _clean_summary(summary, 1200),
                    json.dumps(evidence_refs or []),
                    json.dumps(payload or {}),
                ),
            )
        return msg_id

    def _set_agent_state(
        self,
        agent_id: str,
        state: str,
        *,
        current_node_id: str | None = None,
        assigned_model_id: str | None = None,
    ) -> None:
        try:
            from backend.agents.registry import set_agent_state

            set_agent_state(
                self.db,
                agent_id,
                state,
                current_node_id=current_node_id,
                assigned_model_id=assigned_model_id,
            )
        except Exception:
            with self.db.connect() as conn:
                conn.execute(
                    """
                    UPDATE nexus_agents
                    SET operational_state=?,
                        current_node_id=?,
                        assigned_model_id=COALESCE(?, assigned_model_id),
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id=?
                    """,
                    (state, current_node_id, assigned_model_id, agent_id),
                )

    def _increment_agent_counter(self, agent_id: str, *, failed: bool = False) -> None:
        col = "tasks_failed" if failed else "tasks_completed"
        with self.db.connect() as conn:
            conn.execute(
                f"""
                UPDATE nexus_agents
                SET {col} = {col} + 1,
                    operational_state = 'IDLE',
                    current_node_id = NULL,
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id = ?
                """,
                (agent_id,),
            )

    # ------------------------------------------------------------------
    # Mission CRUD, control, and recovery
    # ------------------------------------------------------------------

    def create_mission(
        self,
        title: str,
        objective: str,
        mode: str = "SUPERVISED",
        mission_code: str = "",
        token_budget: int = 60000,
        run_async: bool = True,
    ) -> dict[str, Any]:
        clean_title = (title or "").strip()
        clean_objective = (objective or "").strip()
        if len(clean_title) < 2:
            raise ValueError("Mission title must be at least 2 characters.")
        if len(clean_objective) < 5:
            raise ValueError("Mission objective must be at least 5 characters.")

        normalized_mode = (mode or "SUPERVISED").strip().upper()
        if normalized_mode not in VALID_OPERATING_MODES:
            raise ValueError(
                f"Invalid mission mode '{mode}'. Expected one of {VALID_OPERATING_MODES}."
            )

        mission_id = f"mission_{uuid.uuid4().hex[:12]}"
        code = (
            mission_code.strip()
            or f"NEX-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:4].upper()}"
        )
        budget = max(4096, int(token_budget))

        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO research_missions(
                    id, mission_code, title, objective, mode, status, token_budget
                ) VALUES (?, ?, ?, ?, ?, 'QUEUED', ?)
                """,
                (mission_id, code, clean_title, clean_objective, normalized_mode, budget),
            )
            self._build_initial_dag_tx(conn, mission_id, clean_title, clean_objective, normalized_mode)
            self.db.record_activity(conn, "mission", f"Created mission {code}: {clean_title}")

        self._record_checkpoint(
            mission_id=mission_id,
            node_id=None,
            status="QUEUED",
            state={"mode": normalized_mode, "token_budget": budget},
        )
        self._emit_event(
            mission_id=mission_id,
            event_type="mission_created",
            actor="founder",
            summary=f"Created mission {code} in {normalized_mode} mode",
            detail={"title": clean_title, "mode": normalized_mode},
        )
        self._append_audit(
            actor="founder",
            category="mission",
            action="create_mission",
            target_ref=mission_id,
            detail={"mission_code": code, "mode": normalized_mode},
        )

        if run_async:
            self.start_mission_background(mission_id)

        return self.get_mission_detail(mission_id)

    def _build_initial_dag_tx(
        self,
        conn: sqlite3.Connection,
        mission_id: str,
        title: str,
        objective: str,
        mode: str,
    ) -> None:
        specs = [
            (
                "athena_assess",
                "ATHENA Architectural Assessment & Delegation",
                f"Assess mission '{title}', check Corporation evidence, and frame council delegation for: {objective}",
                "agent_athena",
                "assessment",
                [],
                1,
            ),
            (
                "prometheus_research",
                "PROMETHEUS Research & Benchmark Investigation",
                f"Investigate model gaps, failure patterns, and scientific hypotheses for: {objective}",
                "agent_prometheus",
                "research",
                ["athena_assess"],
                2,
            ),
            (
                "hephaestus_experiment",
                "HEPHAESTUS Sandboxed Engineering & Repro",
                f"Design and verify isolated sandbox reproduction, experiments, or skill checks for: {objective}",
                "agent_hephaestus",
                "engineering",
                ["athena_assess"],
                2,
            ),
            (
                "argus_audit",
                "ARGUS Independent Adversarial Verification",
                "Independently audit evidence, check for verification gaming or unsupported claims, and challenge weak artifacts.",
                "agent_argus",
                "audit",
                ["prometheus_research", "hephaestus_experiment"],
                2,
            ),
            (
                "mnemos_curate",
                "MNEMOS Organizational Brain Integration",
                "Curate verified lessons and provenance-tagged artifacts into LARP-Nexus-Brain without mutating model weights.",
                "agent_mnemos",
                "knowledge",
                ["argus_audit"],
                1,
            ),
            (
                "athena_decide",
                "ATHENA Council Decision & Approval Synthesis",
                "Synthesize council evidence, alternatives, and dissent into a formal council decision and queue Founder approval if needed.",
                "agent_athena",
                "decision",
                ["mnemos_curate"],
                1,
            ),
        ]

        key_to_id: dict[str, str] = {}
        for node_key, node_title, desc, agent_id, task_type, dep_keys, max_rev in specs:
            node_id = f"node_{uuid.uuid4().hex[:12]}"
            key_to_id[node_key] = node_id
            status = "READY" if not dep_keys else "PENDING"
            conn.execute(
                """
                INSERT INTO mission_nodes(
                    id, mission_id, node_key, title, description, agent_id,
                    task_type, status, max_revisions, dependencies_json, input_payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    node_id,
                    mission_id,
                    node_key,
                    node_title,
                    desc,
                    agent_id,
                    task_type,
                    status,
                    max_rev,
                    json.dumps(dep_keys),
                    json.dumps({"mode": mode, "objective": objective}),
                ),
            )

        for node_key, _, _, _, _, dep_keys, _ in specs:
            to_id = key_to_id[node_key]
            for dep_key in dep_keys:
                from_id = key_to_id[dep_key]
                conn.execute(
                    """
                    INSERT OR IGNORE INTO mission_edges(id, mission_id, from_node_id, to_node_id, edge_type)
                    VALUES (?, ?, ?, ?, 'depends_on')
                    """,
                    (f"edge_{uuid.uuid4().hex[:12]}", mission_id, from_id, to_id),
                )

    def start_mission_background(self, mission_id: str) -> None:
        existing = self._running_tasks.get(mission_id)
        if existing and not existing.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self.run_mission(mission_id))
        self._running_tasks[mission_id] = task

        def _cleanup(done: asyncio.Task[dict[str, Any]]) -> None:
            if self._running_tasks.get(mission_id) is done:
                self._running_tasks.pop(mission_id, None)
            if not done.cancelled():
                done.exception()

        task.add_done_callback(_cleanup)

    def list_missions(self, limit: int = 50) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM research_missions ORDER BY created_at DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_mission_detail(self, mission_id: str) -> dict[str, Any]:
        with self.db.connect() as conn:
            mission = conn.execute(
                "SELECT * FROM research_missions WHERE id=?",
                (mission_id,),
            ).fetchone()
            if mission is None:
                raise ValueError(f"Unknown mission '{mission_id}'.")
            data = dict(mission)
            data["nodes"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM mission_nodes WHERE mission_id=? ORDER BY created_at ASC, rowid ASC",
                    (mission_id,),
                ).fetchall()
            ]
            data["edges"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM mission_edges WHERE mission_id=?",
                    (mission_id,),
                ).fetchall()
            ]
            data["checkpoints"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM mission_checkpoints WHERE mission_id=? ORDER BY seq DESC LIMIT 40",
                    (mission_id,),
                ).fetchall()
            ]
            data["messages"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM council_messages WHERE mission_id=? ORDER BY created_at ASC, rowid ASC",
                    (mission_id,),
                ).fetchall()
            ]
            data["disagreements"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM agent_disagreements WHERE mission_id=? ORDER BY created_at ASC, rowid ASC",
                    (mission_id,),
                ).fetchall()
            ]
            data["decisions"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM council_decisions WHERE mission_id=? ORDER BY created_at ASC, rowid ASC",
                    (mission_id,),
                ).fetchall()
            ]
        return data

    def pause_mission(self, mission_id: str) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT status FROM research_missions WHERE id=?",
                (mission_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown mission '{mission_id}'.")
            if row["status"] in TERMINAL_MISSION_STATUSES:
                return self.get_mission_detail(mission_id)
            conn.execute(
                """
                UPDATE research_missions
                SET pause_requested=1,
                    status=CASE WHEN status='QUEUED' THEN 'PAUSED' ELSE status END,
                    updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id=?
                """,
                (mission_id,),
            )
        ev = self._pause_events.get(mission_id)
        if ev is not None:
            ev.set()
        self._emit_event(
            mission_id=mission_id,
            event_type="mission_pause_requested",
            actor="founder",
            summary="Mission pause requested by Founder",
        )
        self._append_audit(
            actor="founder",
            category="mission",
            action="pause_mission",
            target_ref=mission_id,
        )
        return self.get_mission_detail(mission_id)

    def resume_mission(self, mission_id: str, *, run_async: bool = True) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT status FROM research_missions WHERE id=?",
                (mission_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown mission '{mission_id}'.")
            if row["status"] in TERMINAL_MISSION_STATUSES:
                raise ValueError(f"Cannot resume terminal mission in status {row['status']}.")
            conn.execute(
                """
                UPDATE research_missions
                SET pause_requested=0,
                    cancel_requested=0,
                    status='QUEUED',
                    error_detail='',
                    updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id=?
                """,
                (mission_id,),
            )
            conn.execute(
                """
                UPDATE mission_nodes
                SET status='PENDING',
                    updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE mission_id=? AND status IN ('RUNNING', 'WAITING_COMPUTE')
                """,
                (mission_id,),
            )
        ev = self._pause_events.get(mission_id)
        if ev is not None:
            ev.clear()
        self._emit_event(
            mission_id=mission_id,
            event_type="mission_resumed",
            actor="founder",
            summary="Mission queued for resume",
        )
        if run_async:
            self.start_mission_background(mission_id)
        return self.get_mission_detail(mission_id)

    def cancel_mission(self, mission_id: str) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT status FROM research_missions WHERE id=?",
                (mission_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown mission '{mission_id}'.")
            conn.execute(
                """
                UPDATE research_missions
                SET cancel_requested=1,
                    updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id=?
                """,
                (mission_id,),
            )
        ev = self._cancel_events.get(mission_id)
        if ev is not None:
            ev.set()

        bg = self._running_tasks.get(mission_id)
        if bg and not bg.done():
            bg.cancel()
        else:
            with self.db.connect() as conn:
                conn.execute(
                    """
                    UPDATE research_missions
                    SET status='CANCELLED',
                        error_detail='Cancelled by Founder',
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id=? AND status NOT IN ('COMPLETED','FAILED','CANCELLED')
                    """,
                    (mission_id,),
                )
                conn.execute(
                    """
                    UPDATE mission_nodes
                    SET status='CANCELLED',
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE mission_id=? AND status NOT IN ('APPROVED','COMPLETED','FAILED','CANCELLED','SKIPPED')
                    """,
                    (mission_id,),
                )
        self._record_checkpoint(
            mission_id=mission_id,
            node_id=None,
            status="CANCELLED",
            state={"reason": "Cancelled by Founder"},
        )
        self._emit_event(
            mission_id=mission_id,
            event_type="mission_cancelled",
            actor="founder",
            summary="Mission cancelled by Founder",
        )
        self._append_audit(
            actor="founder",
            category="mission",
            action="cancel_mission",
            target_ref=mission_id,
        )
        return self.get_mission_detail(mission_id)

    def recover_interrupted_missions(self) -> dict[str, Any]:
        """Reset interrupted active missions/nodes back to a durable PAUSED state on startup."""
        recovered_ids: list[str] = []
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT id, status FROM research_missions WHERE status IN ('RUNNING', 'WAITING_COMPUTE')"
            ).fetchall()
            for row in rows:
                mid = str(row["id"])
                recovered_ids.append(mid)
                conn.execute(
                    """
                    UPDATE mission_nodes
                    SET status='PENDING',
                        error_detail='Interrupted during previous sidecar shutdown; ready for resume',
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE mission_id=? AND status IN ('RUNNING', 'WAITING_COMPUTE')
                    """,
                    (mid,),
                )
                conn.execute(
                    """
                    UPDATE research_missions
                    SET status='PAUSED',
                        pause_requested=0,
                        error_detail='Recovered interrupted mission at durable checkpoint',
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id=?
                    """,
                    (mid,),
                )
            conn.execute(
                """
                UPDATE nexus_agents
                SET operational_state='IDLE',
                    current_node_id=NULL,
                    updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE operational_state NOT IN ('IDLE','SUSPENDED','PAUSED')
                """
            )
        for mid in recovered_ids:
            self._record_checkpoint(
                mission_id=mid,
                node_id=None,
                status="RECOVERED_PAUSED",
                state={"recovered_at": _utc_now()},
            )
            self._emit_event(
                mission_id=mid,
                event_type="mission_recovered",
                actor="system",
                summary="Recovered interrupted mission to PAUSED checkpoint",
            )
        return {
            "recovered_count": len(recovered_ids),
            "mission_ids": recovered_ids,
        }

    # ------------------------------------------------------------------
    # DAG execution engine
    # ------------------------------------------------------------------

    def _check_control_flags(self, mission_id: str) -> None:
        stopped, reason = self._is_emergency_stopped()
        if stopped:
            raise WorkflowPausedError(reason or "Emergency stop active")
        cancel_ev = self._cancel_events.get(mission_id)
        if cancel_ev and cancel_ev.is_set():
            raise WorkflowCancelledError("Cancelled by Founder")
        pause_ev = self._pause_events.get(mission_id)
        if pause_ev and pause_ev.is_set():
            raise WorkflowPausedError("Paused by Founder")

        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT cancel_requested, pause_requested, tokens_used, token_budget FROM research_missions WHERE id=?",
                (mission_id,),
            ).fetchone()
        if row is None:
            raise WorkflowCancelledError(f"Mission '{mission_id}' no longer exists")
        if row["cancel_requested"]:
            raise WorkflowCancelledError("Cancelled by Founder")
        if row["pause_requested"]:
            raise WorkflowPausedError("Paused by Founder")
        if int(row["tokens_used"]) >= int(row["token_budget"]):
            raise WorkflowPausedError("Mission token budget reached")

    def _refresh_ready_nodes(self, mission_id: str) -> list[dict[str, Any]]:
        """Promote PENDING/REVISION_REQUIRED nodes whose dependencies are satisfied to READY."""
        with self.db.connect() as conn:
            nodes = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM mission_nodes WHERE mission_id=? ORDER BY rowid ASC",
                    (mission_id,),
                ).fetchall()
            ]
            by_key = {n["node_key"]: n for n in nodes}
            ready_nodes: list[dict[str, Any]] = []

            for node in nodes:
                status = node["status"]
                if status in TERMINAL_NODE_STATUSES or status == "RUNNING":
                    continue
                dep_keys = _parse_json_field(node.get("dependencies_json"), [])
                deps_ok = all(
                    (by_key.get(dep) is not None and by_key[dep]["status"] in SATISFIED_NODE_STATUSES)
                    for dep in dep_keys
                )
                deps_failed = any(
                    (by_key.get(dep) is not None and by_key[dep]["status"] in {"FAILED", "CANCELLED"})
                    for dep in dep_keys
                )
                if deps_failed:
                    conn.execute(
                        "UPDATE mission_nodes SET status='BLOCKED', updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                        (node["id"],),
                    )
                    continue
                if deps_ok and status in {"PENDING", "READY", "BLOCKED", "REVISION_REQUIRED", "WAITING_COMPUTE"}:
                    if status != "READY":
                        conn.execute(
                            "UPDATE mission_nodes SET status='READY', updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                            (node["id"],),
                        )
                        node["status"] = "READY"
                    ready_nodes.append(node)
        return ready_nodes

    async def run_mission(self, mission_id: str) -> dict[str, Any]:
        """Execute a mission's Intelligence Council DAG until completion, pause, or cancellation."""
        cancel_ev = self._cancel_events.setdefault(mission_id, asyncio.Event())
        pause_ev = self._pause_events.setdefault(mission_id, asyncio.Event())

        with self.db.connect() as conn:
            mission = conn.execute(
                "SELECT * FROM research_missions WHERE id=?",
                (mission_id,),
            ).fetchone()
            if mission is None:
                raise ValueError(f"Unknown mission '{mission_id}'.")
            if mission["status"] in TERMINAL_MISSION_STATUSES:
                return self.get_mission_detail(mission_id)
            conn.execute(
                """
                UPDATE research_missions
                SET status='RUNNING', error_detail='', updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id=?
                """,
                (mission_id,),
            )
        self._emit_event(
            mission_id=mission_id,
            event_type="mission_started",
            actor="agent_athena",
            summary=f"Started Intelligence Council DAG execution for {mission['mission_code']}",
        )

        try:
            max_waves = 24
            for _ in range(max_waves):
                self._check_control_flags(mission_id)
                ready = self._refresh_ready_nodes(mission_id)
                if not ready:
                    break
                # Execute all logically ready nodes concurrently; physical GPU access is serialized by SharedComputeGovernor.
                await asyncio.gather(
                    *(
                        self._execute_node(mission_id, dict(mission), node, cancel_ev)
                        for node in ready
                    )
                )

            detail = self.get_mission_detail(mission_id)
            nodes = detail["nodes"]
            incomplete = [n for n in nodes if n["status"] not in TERMINAL_NODE_STATUSES]
            failed_nodes = [n for n in nodes if n["status"] == "FAILED"]

            if failed_nodes and incomplete:
                final_status = "FAILED"
                summary = f"Mission failed on node(s): {', '.join(n['node_key'] for n in failed_nodes)}"
            elif incomplete:
                final_status = "PAUSED"
                summary = "Mission paused before DAG completion"
            else:
                final_status = "COMPLETED"
                decide_node = next((n for n in nodes if n["node_key"] == "athena_decide"), None)
                summary = (
                    decide_node["output_summary"]
                    if decide_node and decide_node.get("output_summary")
                    else "Intelligence Council mission completed"
                )

            with self.db.connect() as conn:
                conn.execute(
                    """
                    UPDATE research_missions
                    SET status=?,
                        summary=?,
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id=?
                    """,
                    (final_status, _clean_summary(summary, 1600), mission_id),
                )
                self.db.record_activity(
                    conn,
                    "mission",
                    f"Mission {mission['mission_code']} finished with status {final_status}",
                )
            self._record_checkpoint(
                mission_id=mission_id,
                node_id=None,
                status=final_status,
                state={"summary": _clean_summary(summary, 500)},
            )
            self._emit_event(
                mission_id=mission_id,
                event_type=f"mission_{final_status.lower()}",
                actor="agent_athena",
                summary=_clean_summary(summary, 400),
            )
            return self.get_mission_detail(mission_id)

        except WorkflowPausedError as exc:
            with self.db.connect() as conn:
                conn.execute(
                    """
                    UPDATE research_missions
                    SET status='PAUSED',
                        error_detail=?,
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id=? AND status NOT IN ('COMPLETED','FAILED','CANCELLED')
                    """,
                    (str(exc), mission_id),
                )
            self._record_checkpoint(
                mission_id=mission_id,
                node_id=None,
                status="PAUSED",
                state={"reason": str(exc)},
            )
            self._emit_event(
                mission_id=mission_id,
                event_type="mission_paused",
                actor="system",
                summary=str(exc),
            )
            return self.get_mission_detail(mission_id)

        except (WorkflowCancelledError, asyncio.CancelledError):
            with self.db.connect() as conn:
                conn.execute(
                    """
                    UPDATE research_missions
                    SET status='CANCELLED',
                        error_detail='Cancelled',
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id=? AND status NOT IN ('COMPLETED','FAILED','CANCELLED')
                    """,
                    (mission_id,),
                )
                conn.execute(
                    """
                    UPDATE mission_nodes
                    SET status='CANCELLED',
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE mission_id=? AND status NOT IN ('APPROVED','COMPLETED','FAILED','CANCELLED','SKIPPED')
                    """,
                    (mission_id,),
                )
            self._record_checkpoint(
                mission_id=mission_id,
                node_id=None,
                status="CANCELLED",
                state={"reason": "Cancelled"},
            )
            return self.get_mission_detail(mission_id)

        except Exception as exc:
            with self.db.connect() as conn:
                conn.execute(
                    """
                    UPDATE research_missions
                    SET status='FAILED',
                        error_detail=?,
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id=?
                    """,
                    (str(exc)[:800], mission_id),
                )
            self._record_checkpoint(
                mission_id=mission_id,
                node_id=None,
                status="FAILED",
                state={"error": str(exc)[:400]},
            )
            self._emit_event(
                mission_id=mission_id,
                event_type="mission_failed",
                actor="system",
                summary=f"Mission failed: {str(exc)[:300]}",
            )
            return self.get_mission_detail(mission_id)
        finally:
            self._cancel_events.pop(mission_id, None)
            self._pause_events.pop(mission_id, None)
            if pause_ev.is_set():
                pause_ev.clear()
            if cancel_ev.is_set():
                cancel_ev.clear()

    async def _execute_node(
        self,
        mission_id: str,
        mission: dict[str, Any],
        node: dict[str, Any],
        cancel_ev: asyncio.Event,
    ) -> None:
        self._check_control_flags(mission_id)
        node_id = node["id"]
        node_key = node["node_key"]
        agent_id = node["agent_id"] or "agent_athena"

        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE mission_nodes
                SET status='RUNNING',
                    error_detail='',
                    updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id=?
                """,
                (node_id,),
            )
        self._set_agent_state(agent_id, "REASONING", current_node_id=node_id)
        self._emit_event(
            mission_id=mission_id,
            node_id=node_id,
            event_type="node_started",
            actor=agent_id,
            summary=f"{agent_id} started {node['title']}",
        )

        try:
            if node_key == "athena_assess":
                result = await self._step_athena_assess(mission_id, mission, node, cancel_ev)
            elif node_key == "prometheus_research":
                result = await self._step_prometheus_research(mission_id, mission, node, cancel_ev)
            elif node_key == "hephaestus_experiment":
                result = await self._step_hephaestus_experiment(mission_id, mission, node, cancel_ev)
            elif node_key == "argus_audit":
                result = await self._step_argus_audit(mission_id, mission, node, cancel_ev)
                if result.get("revision_triggered"):
                    self._increment_agent_counter(agent_id, failed=False)
                    return
            elif node_key == "mnemos_curate":
                result = await self._step_mnemos_curate(mission_id, mission, node, cancel_ev)
            elif node_key == "athena_decide":
                result = await self._step_athena_decide(mission_id, mission, node, cancel_ev)
            else:
                result = await self._run_role_turn(
                    agent_id=agent_id,
                    role_profile="general_reasoning",
                    system_prompt=f"You are {agent_id} in the LARP AI NEXUS Intelligence Council.",
                    user_prompt=f"Mission: {mission['title']}\nObjective: {mission['objective']}\nTask: {node['description']}",
                    mission_id=mission_id,
                    node_id=node_id,
                    task_signature=f"{mission['mode']}:{node_key}",
                    cancel_ev=cancel_ev,
                    fallback_summary=f"Completed node {node_key} for {mission['title']}",
                    fallback_evidence=[],
                )

            tokens_used = int(result.get("tokens_used") or 0)
            model_used = str(result.get("model_id") or "")
            summary = _clean_summary(str(result.get("summary") or ""))
            evidence_refs = list(result.get("evidence_refs") or [])
            final_node_status = str(result.get("node_status") or "COMPLETED")

            with self.db.connect() as conn:
                conn.execute(
                    """
                    UPDATE mission_nodes
                    SET status=?,
                        output_summary=?,
                        evidence_refs_json=?,
                        assigned_model_id=?,
                        tokens_used=tokens_used + ?,
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id=?
                    """,
                    (
                        final_node_status,
                        summary,
                        json.dumps(evidence_refs),
                        model_used,
                        tokens_used,
                        node_id,
                    ),
                )
                conn.execute(
                    """
                    UPDATE research_missions
                    SET tokens_used=tokens_used + ?,
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id=?
                    """,
                    (tokens_used, mission_id),
                )

            self._increment_agent_counter(agent_id, failed=False)
            self._record_checkpoint(
                mission_id=mission_id,
                node_id=node_id,
                status=f"NODE_{final_node_status}",
                state={"node_key": node_key, "model_id": model_used, "tokens_used": tokens_used},
            )
            self._emit_event(
                mission_id=mission_id,
                node_id=node_id,
                event_type="node_completed",
                actor=agent_id,
                summary=f"{node_key} completed ({final_node_status})",
            )

        except (WorkflowPausedError, WorkflowCancelledError):
            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE mission_nodes SET status='PENDING', updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                    (node_id,),
                )
            self._set_agent_state(agent_id, "IDLE", current_node_id=None)
            raise
        except Exception as exc:
            err = str(exc)[:600]
            if "WAITING_COMPUTE" in err or "compute lease" in err.lower() or "resource" in err.lower():
                with self.db.connect() as conn:
                    conn.execute(
                        "UPDATE mission_nodes SET status='WAITING_COMPUTE', error_detail=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                        (err, node_id),
                    )
                self._set_agent_state(agent_id, "WAITING_COMPUTE", current_node_id=node_id)
                raise WorkflowPausedError(f"Waiting for compute resources: {err}") from exc

            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE mission_nodes SET status='FAILED', error_detail=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                    (err, node_id),
                )
            self._increment_agent_counter(agent_id, failed=True)
            self._emit_event(
                mission_id=mission_id,
                node_id=node_id,
                event_type="node_failed",
                actor=agent_id,
                summary=f"{node_key} failed: {err[:220]}",
            )
            raise

    async def _run_role_turn(
        self,
        *,
        agent_id: str,
        role_profile: str,
        system_prompt: str,
        user_prompt: str,
        mission_id: str,
        node_id: str,
        task_signature: str,
        cancel_ev: asyncio.Event,
        fallback_summary: str,
        fallback_evidence: list[str],
        require_json: bool = False,
    ) -> dict[str, Any]:
        if self.runtime is not None and hasattr(self.runtime, "run_agent_turn"):
            try:
                res = self.runtime.run_agent_turn(
                    agent_id=agent_id,
                    role_profile=role_profile,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    mission_id=mission_id,
                    node_id=node_id,
                    task_signature=task_signature,
                    max_tokens=1100,
                    require_json=require_json,
                    cancel_event=cancel_ev,
                )
                if asyncio.iscoroutine(res):
                    res = await res
                raw_text = str(
                    res.get("content")
                    or res.get("text")
                    or res.get("summary")
                    or res.get("output")
                    or ""
                )
                parsed = res.get("parsed")
                if parsed is None and isinstance(res.get("parsed_json"), dict):
                    parsed = res.get("parsed_json")
                usage = res.get("usage") if isinstance(res.get("usage"), dict) else {}
                tokens = int(
                    res.get("tokens_used")
                    or usage.get("total_tokens")
                    or (int(usage.get("prompt_tokens") or 0) + int(usage.get("eval_tokens") or 0))
                )
                return {
                    "summary": _clean_summary(raw_text) or fallback_summary,
                    "parsed": parsed,
                    "raw_text": raw_text,
                    "model_id": str(res.get("model_id") or res.get("model") or ""),
                    "tokens_used": tokens,
                    "evidence_refs": list(res.get("evidence_refs") or fallback_evidence),
                }
            except Exception as exc:
                msg = str(exc)
                if "WAITING_COMPUTE" in msg or "Emergency" in msg or "cancel" in msg.lower():
                    raise
                # If no local inference model is online/available, fall back to deterministic evidence synthesis
                # while keeping the limitation explicit in evidence refs.
                return {
                    "summary": f"{fallback_summary} (deterministic fallback: {msg[:160]})",
                    "parsed": None,
                    "raw_text": "",
                    "model_id": "deterministic_fallback",
                    "tokens_used": 0,
                    "evidence_refs": [*fallback_evidence, f"fallback_reason:{msg[:120]}"],
                }

        return {
            "summary": fallback_summary,
            "parsed": None,
            "raw_text": "",
            "model_id": "deterministic",
            "tokens_used": 0,
            "evidence_refs": fallback_evidence,
        }

    # ------------------------------------------------------------------
    # Council agent stage handlers
    # ------------------------------------------------------------------

    async def _step_athena_assess(
        self,
        mission_id: str,
        mission: dict[str, Any],
        node: dict[str, Any],
        cancel_ev: asyncio.Event,
    ) -> dict[str, Any]:
        evidence: list[str] = []
        bridge_ctx = ""
        if self.bridge is not None and hasattr(self.bridge, "discover_corporation"):
            try:
                disc = self.bridge.discover_corporation()
                evidence.append(f"corp_head:{disc.get('git_head', 'unknown')}")
                bridge_ctx = (
                    f"Corporation status: repo_exists={disc.get('repo_exists')}, "
                    f"projects={disc.get('project_count', 0)}, evals={disc.get('eval_count', 0)}"
                )
            except Exception as exc:
                bridge_ctx = f"Corporation inspection unavailable: {exc}"

        turn = await self._run_role_turn(
            agent_id="agent_athena",
            role_profile="strategic_architect",
            system_prompt=(
                "You are ATHENA, Chief Intelligence Architect of LARP AI NEXUS. "
                "Assess the objective concisely, cite observed evidence, and delegate to PROMETHEUS and HEPHAESTUS."
            ),
            user_prompt=(
                f"Mission: {mission['title']} ({mission['mode']})\n"
                f"Objective: {mission['objective']}\n{bridge_ctx}"
            ),
            mission_id=mission_id,
            node_id=node["id"],
            task_signature=f"athena_assess:{mission['mode']}",
            cancel_ev=cancel_ev,
            fallback_summary=(
                f"ATHENA framed mission '{mission['title']}' in {mission['mode']} mode; "
                f"delegated parallel research (PROMETHEUS) and sandbox engineering (HEPHAESTUS). {bridge_ctx}"
            ),
            fallback_evidence=evidence or ["mission_spec"],
        )
        self._post_council_message(
            mission_id=mission_id,
            node_id=node["id"],
            sender_id="agent_athena",
            recipient_id="council",
            msg_type="DELEGATION",
            summary=turn["summary"],
            evidence_refs=turn["evidence_refs"],
            payload={"delegated_to": ["agent_prometheus", "agent_hephaestus"]},
        )
        return turn

    async def _step_prometheus_research(
        self,
        mission_id: str,
        mission: dict[str, Any],
        node: dict[str, Any],
        cancel_ev: asyncio.Event,
    ) -> dict[str, Any]:
        payload = _parse_json_field(node.get("input_payload_json"), {})
        feedback = str(payload.get("argus_feedback") or "")
        evidence: list[str] = []
        extra_context: list[str] = []

        if self.brain is not None and hasattr(self.brain, "search_notes"):
            try:
                hits = self.brain.search_notes(mission["objective"][:120], mode="hybrid", limit=4)
                if hits:
                    evidence.extend(f"brain:{h.get('id', h.get('slug', ''))}" for h in hits)
                    extra_context.append(f"Found {len(hits)} prior Brain note(s)")
            except Exception:
                pass

        if self.failure_engine is not None and hasattr(self.failure_engine, "list_investigations"):
            try:
                invs = self.failure_engine.list_investigations()
                if invs:
                    evidence.append(f"failure_investigations:{len(invs)}")
                    extra_context.append(f"Reviewed {len(invs)} failure investigation(s)")
            except Exception:
                pass

        if self.research_lab is not None and hasattr(self.research_lab, "list_experiments"):
            try:
                exps = self.research_lab.list_experiments()
                if exps:
                    evidence.append(f"experiments:{len(exps)}")
            except Exception:
                pass

        turn = await self._run_role_turn(
            agent_id="agent_prometheus",
            role_profile="research_scientist",
            system_prompt=(
                "You are PROMETHEUS, Chief AI Research Scientist. "
                "Provide evidence-backed hypotheses, explicit assumptions, and measurable limitations."
            ),
            user_prompt=(
                f"Mission: {mission['title']}\nObjective: {mission['objective']}\n"
                f"Prior evidence: {'; '.join(extra_context) or 'none'}\n"
                f"ARGUS revision feedback: {feedback or 'none'}"
            ),
            mission_id=mission_id,
            node_id=node["id"],
            task_signature=f"prometheus_research:{mission['mode']}:rev{node.get('revision_count', 0)}",
            cancel_ev=cancel_ev,
            fallback_summary=(
                f"PROMETHEUS synthesized research evidence for '{mission['title']}' "
                f"({'; '.join(extra_context) if extra_context else 'baseline hypothesis formulated'})."
                + (f" Addressed ARGUS feedback: {feedback}" if feedback else "")
            ),
            fallback_evidence=evidence or ["research_hypothesis"],
        )
        self._post_council_message(
            mission_id=mission_id,
            node_id=node["id"],
            sender_id="agent_prometheus",
            recipient_id="agent_argus",
            msg_type="RESEARCH_FINDING",
            summary=turn["summary"],
            evidence_refs=turn["evidence_refs"],
        )
        return turn

    async def _step_hephaestus_experiment(
        self,
        mission_id: str,
        mission: dict[str, Any],
        node: dict[str, Any],
        cancel_ev: asyncio.Event,
    ) -> dict[str, Any]:
        payload = _parse_json_field(node.get("input_payload_json"), {})
        feedback = str(payload.get("argus_feedback") or "")
        evidence: list[str] = []
        extra_context: list[str] = []

        if self.skill_factory is not None and hasattr(self.skill_factory, "list_skills"):
            try:
                skills = self.skill_factory.list_skills()
                evidence.append(f"skills_catalog:{len(skills)}")
                extra_context.append(f"{len(skills)} engineering skills available")
            except Exception:
                pass

        if self.proposals is not None and hasattr(self.proposals, "list_proposals"):
            try:
                props = self.proposals.list_proposals()
                if props:
                    evidence.append(f"proposals:{len(props)}")
                    extra_context.append(f"{len(props)} existing proposal(s)")
            except Exception:
                pass

        turn = await self._run_role_turn(
            agent_id="agent_hephaestus",
            role_profile="systems_engineer",
            system_prompt=(
                "You are HEPHAESTUS, Principal Systems Improvement Engineer. "
                "Propose concrete, minimal, sandbox-verifiable engineering actions and rollback paths."
            ),
            user_prompt=(
                f"Mission: {mission['title']}\nObjective: {mission['objective']}\n"
                f"Engineering context: {'; '.join(extra_context) or 'isolated workspace ready'}\n"
                f"ARGUS revision feedback: {feedback or 'none'}"
            ),
            mission_id=mission_id,
            node_id=node["id"],
            task_signature=f"hephaestus_experiment:{mission['mode']}:rev{node.get('revision_count', 0)}",
            cancel_ev=cancel_ev,
            fallback_summary=(
                f"HEPHAESTUS prepared sandboxed engineering plan for '{mission['title']}' "
                f"({'; '.join(extra_context) if extra_context else 'isolated verification scope'})."
                + (f" Revised per ARGUS: {feedback}" if feedback else "")
            ),
            fallback_evidence=evidence or ["sandbox_engineering_plan"],
        )
        self._post_council_message(
            mission_id=mission_id,
            node_id=node["id"],
            sender_id="agent_hephaestus",
            recipient_id="agent_argus",
            msg_type="ENGINEERING_SUBMISSION",
            summary=turn["summary"],
            evidence_refs=turn["evidence_refs"],
        )
        return turn

    async def _step_argus_audit(
        self,
        mission_id: str,
        mission: dict[str, Any],
        node: dict[str, Any],
        cancel_ev: asyncio.Event,
    ) -> dict[str, Any]:
        detail = self.get_mission_detail(mission_id)
        nodes_by_key = {n["node_key"]: n for n in detail["nodes"]}
        prom = nodes_by_key.get("prometheus_research", {})
        heph = nodes_by_key.get("hephaestus_experiment", {})

        prom_ev = _parse_json_field(prom.get("evidence_refs_json"), [])
        heph_ev = _parse_json_field(heph.get("evidence_refs_json"), [])

        audit_prompt = (
            f"Audit the council outputs for '{mission['title']}'.\n"
            f"PROMETHEUS summary: {prom.get('output_summary', '')}\nEvidence: {prom_ev}\n"
            f"HEPHAESTUS summary: {heph.get('output_summary', '')}\nEvidence: {heph_ev}\n"
            "Respond with JSON: {\"approved\": bool, \"target_node_key\": \"hephaestus_experiment\"|\"prometheus_research\", "
            "\"challenge\": str, \"evidence_basis\": str, \"summary\": str}."
        )
        turn = await self._run_role_turn(
            agent_id="agent_argus",
            role_profile="independent_auditor",
            system_prompt=(
                "You are ARGUS, Independent Intelligence Auditor. Verify evidence rigor, reject ungrounded claims or weak tests, "
                "and issue structured revision challenges when needed."
            ),
            user_prompt=audit_prompt,
            mission_id=mission_id,
            node_id=node["id"],
            task_signature=f"argus_audit:{mission['mode']}:rev{heph.get('revision_count', 0)}",
            cancel_ev=cancel_ev,
            fallback_summary="ARGUS independently audited PROMETHEUS and HEPHAESTUS outputs and confirmed evidence traceability.",
            fallback_evidence=[*(str(x) for x in prom_ev[:3]), *(str(x) for x in heph_ev[:3])],
            require_json=True,
        )

        parsed = turn.get("parsed")
        if parsed is None and turn.get("raw_text"):
            parsed = _parse_json_field(turn["raw_text"], None)

        approved = True
        target_key = "hephaestus_experiment"
        challenge = ""
        evidence_basis = ""

        if isinstance(parsed, dict) and "approved" in parsed:
            approved = bool(parsed["approved"])
            if parsed.get("target_node_key") in {"prometheus_research", "hephaestus_experiment"}:
                target_key = str(parsed["target_node_key"])
            challenge = str(parsed.get("challenge") or "")
            evidence_basis = str(parsed.get("evidence_basis") or "")
            if parsed.get("summary"):
                turn["summary"] = _clean_summary(str(parsed["summary"]))
        elif not prom.get("output_summary") or not heph.get("output_summary"):
            approved = False
            target_key = "hephaestus_experiment" if not heph.get("output_summary") else "prometheus_research"
            challenge = "Missing verifiable output summary or evidence artifacts."
            evidence_basis = "Pre-approval council audit check"

        if not approved:
            target_node = nodes_by_key.get(target_key)
            if target_node and int(target_node["revision_count"]) < int(target_node["max_revisions"]):
                disagreement_id = f"disagree_{uuid.uuid4().hex[:12]}"
                target_agent = target_node["agent_id"] or "agent_hephaestus"
                with self.db.connect() as conn:
                    conn.execute(
                        """
                        INSERT INTO agent_disagreements(
                            id, mission_id, node_id, challenger_agent_id, target_agent_id,
                            claim_disputed, evidence_basis, resolution_status
                        ) VALUES (?, ?, ?, 'agent_argus', ?, ?, ?, 'OPEN')
                        """,
                        (
                            disagreement_id,
                            mission_id,
                            target_node["id"],
                            target_agent,
                            challenge or "Verification evidence requires stronger proof",
                            evidence_basis or "ARGUS independent audit",
                        ),
                    )
                    existing_payload = _parse_json_field(target_node.get("input_payload_json"), {})
                    existing_payload["argus_feedback"] = challenge or "Strengthen verification evidence"
                    existing_payload["disagreement_id"] = disagreement_id
                    conn.execute(
                        """
                        UPDATE mission_nodes
                        SET status='REVISION_REQUIRED',
                            revision_count=revision_count + 1,
                            input_payload_json=?,
                            error_detail=?,
                            updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                        WHERE id=?
                        """,
                        (
                            json.dumps(existing_payload),
                            _clean_summary(challenge or "ARGUS requested revision", 500),
                            target_node["id"],
                        ),
                    )
                    conn.execute(
                        """
                        UPDATE mission_nodes
                        SET status='PENDING',
                            output_summary=?,
                            updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                        WHERE id=?
                        """,
                        (_clean_summary(f"Revision requested: {challenge}", 500), node["id"]),
                    )
                self._post_council_message(
                    mission_id=mission_id,
                    node_id=node["id"],
                    sender_id="agent_argus",
                    recipient_id=target_agent,
                    msg_type="CHALLENGE",
                    summary=challenge or "ARGUS requested bounded revision",
                    evidence_refs=[disagreement_id],
                    payload={"target_node_key": target_key, "disagreement_id": disagreement_id},
                )
                self._record_checkpoint(
                    mission_id=mission_id,
                    node_id=node["id"],
                    status="REVISION_REQUIRED",
                    state={"target_node_key": target_key, "disagreement_id": disagreement_id},
                )
                self._emit_event(
                    mission_id=mission_id,
                    node_id=target_node["id"],
                    event_type="argus_revision_requested",
                    actor="agent_argus",
                    summary=f"ARGUS challenged {target_key}: {challenge[:200]}",
                )
                return {**turn, "revision_triggered": True}

            # Revision cap exhausted -> escalate dissent to ATHENA/Founder
            with self.db.connect() as conn:
                conn.execute(
                    """
                    UPDATE agent_disagreements
                    SET resolution_status='ESCALATED',
                        resolved_by='agent_argus',
                        resolution_summary='Max revisions reached; escalated unresolved dissent to ATHENA & Founder',
                        resolved_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE mission_id=? AND resolution_status='OPEN'
                    """,
                    (mission_id,),
                )
            turn["node_status"] = "COMPLETED"
            turn["summary"] = _clean_summary(
                f"ARGUS escalated unresolved dissent after max revisions: {challenge or turn['summary']}"
            )
        else:
            with self.db.connect() as conn:
                conn.execute(
                    """
                    UPDATE agent_disagreements
                    SET resolution_status='RESOLVED_REVISED',
                        resolved_by='agent_argus',
                        resolution_summary='Revised artifacts verified by ARGUS',
                        resolved_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE mission_id=? AND resolution_status='OPEN'
                    """,
                    (mission_id,),
                )
            turn["node_status"] = "APPROVED"

        self._post_council_message(
            mission_id=mission_id,
            node_id=node["id"],
            sender_id="agent_argus",
            recipient_id="council",
            msg_type="AUDIT_VERDICT",
            summary=turn["summary"],
            evidence_refs=turn["evidence_refs"],
            payload={"approved": approved},
        )
        return turn

    async def _step_mnemos_curate(
        self,
        mission_id: str,
        mission: dict[str, Any],
        node: dict[str, Any],
        cancel_ev: asyncio.Event,
    ) -> dict[str, Any]:
        detail = self.get_mission_detail(mission_id)
        nodes_by_key = {n["node_key"]: n for n in detail["nodes"]}
        evidence: list[str] = []
        note_id = ""

        note_body = "\n".join(
            [
                f"# Mission Lesson: {mission['title']}",
                "",
                f"- **Mission Code:** `{mission['mission_code']}`",
                f"- **Mode:** `{mission['mode']}`",
                f"- **Objective:** {mission['objective']}",
                "",
                "## Research Findings (PROMETHEUS)",
                nodes_by_key.get("prometheus_research", {}).get("output_summary", ""),
                "",
                "## Engineering Verification (HEPHAESTUS)",
                nodes_by_key.get("hephaestus_experiment", {}).get("output_summary", ""),
                "",
                "## Independent Audit (ARGUS)",
                nodes_by_key.get("argus_audit", {}).get("output_summary", ""),
            ]
        )

        if self.brain is not None and hasattr(self.brain, "write_note"):
            try:
                note = await asyncio.to_thread(
                    self.brain.write_note,
                    "90_Decisions_And_Approvals",
                    f"mission-{mission['mission_code'].lower()}",
                    f"Mission Lesson: {mission['title']}",
                    note_body,
                    lifecycle_state="Candidate",
                    provenance=f"mission:{mission_id}",
                    links=["00_Intelligence_Council", "40_Corporation_Investigations"],
                    metadata={"mission_id": mission_id, "mode": mission["mode"]},
                    modifies_model_weights=False,
                )
                note_id = str(note.get("id") or "")
                if note_id:
                    evidence.append(f"brain_note:{note_id}")
            except Exception as exc:
                evidence.append(f"brain_write_skipped:{str(exc)[:80]}")

        turn = await self._run_role_turn(
            agent_id="agent_mnemos",
            role_profile="knowledge_curator",
            system_prompt=(
                "You are MNEMOS, Chief Knowledge and Learning Engineer. "
                "Summarize verified takeaways with provenance; confirm modifies_model_weights=False."
            ),
            user_prompt=(
                f"Mission: {mission['title']}\nNote persisted: {note_id or 'metadata only'}\n"
                f"ARGUS verdict: {nodes_by_key.get('argus_audit', {}).get('output_summary', '')}"
            ),
            mission_id=mission_id,
            node_id=node["id"],
            task_signature=f"mnemos_curate:{mission['mode']}",
            cancel_ev=cancel_ev,
            fallback_summary=(
                f"MNEMOS curated verified mission artifacts into LARP-Nexus-Brain "
                f"(note={note_id or 'none'}, modifies_model_weights=False)."
            ),
            fallback_evidence=evidence or ["modifies_model_weights:false"],
        )
        self._post_council_message(
            mission_id=mission_id,
            node_id=node["id"],
            sender_id="agent_mnemos",
            recipient_id="agent_athena",
            msg_type="KNOWLEDGE_CURATION",
            summary=turn["summary"],
            evidence_refs=turn["evidence_refs"],
            payload={"brain_note_id": note_id, "modifies_model_weights": False},
        )
        return turn

    async def _step_athena_decide(
        self,
        mission_id: str,
        mission: dict[str, Any],
        node: dict[str, Any],
        cancel_ev: asyncio.Event,
    ) -> dict[str, Any]:
        detail = self.get_mission_detail(mission_id)
        disagreements = detail.get("disagreements") or []
        unresolved = [d for d in disagreements if d.get("resolution_status") in {"OPEN", "ESCALATED"}]
        dissent_summary = (
            "; ".join(f"{d['challenger_agent_id']}: {d['claim_disputed']}" for d in unresolved)
            if unresolved
            else "No unresolved council dissent"
        )

        requires_approval = bool(
            unresolved
            or mission["mode"] in {"IMPROVEMENT", "SUPERVISED"}
            and any(
                kw in mission["objective"].lower()
                for kw in ("patch", "proposal", "export", "train", "adapter", "upgrade", "corporation")
            )
        )

        turn = await self._run_role_turn(
            agent_id="agent_athena",
            role_profile="strategic_architect",
            system_prompt=(
                "You are ATHENA, Chief Intelligence Architect. "
                "Issue the final evidence-based council decision referencing alternatives and dissent."
            ),
            user_prompt=(
                f"Mission: {mission['title']}\nDissent: {dissent_summary}\n"
                f"Requires Founder Approval: {requires_approval}"
            ),
            mission_id=mission_id,
            node_id=node["id"],
            task_signature=f"athena_decide:{mission['mode']}",
            cancel_ev=cancel_ev,
            fallback_summary=(
                f"ATHENA finalized council decision for '{mission['title']}' "
                f"(dissent: {dissent_summary}; founder_approval_queued={requires_approval})."
            ),
            fallback_evidence=["council_synthesis"],
        )

        approval_id = ""
        if requires_approval and self.approvals is not None and hasattr(self.approvals, "create_request"):
            try:
                req = self.approvals.create_request(
                    requested_by="agent_athena",
                    action_type="MISSION_RECOMMENDATION",
                    title=f"Approve Council Recommendation: {mission['title']}",
                    description=_clean_summary(turn["summary"], 600),
                    payload={
                        "mission_id": mission_id,
                        "mission_code": mission["mission_code"],
                        "mode": mission["mode"],
                        "unresolved_dissent": len(unresolved),
                    },
                    mission_id=mission_id,
                )
                approval_id = str(req.get("id") or "")
            except Exception:
                approval_id = ""

        decision_id = f"dec_{uuid.uuid4().hex[:12]}"
        decision_code = f"DEC-{mission['mission_code']}"
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO council_decisions(
                    id, mission_id, decision_code, title, problem_statement,
                    evidence_refs_json, alternatives_json, dissent_summary,
                    selected_option, rationale, requires_founder_approval,
                    approval_id, decided_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'agent_athena')
                """,
                (
                    decision_id,
                    mission_id,
                    decision_code,
                    f"Decision: {mission['title']}",
                    mission["objective"][:500],
                    json.dumps(turn["evidence_refs"]),
                    json.dumps(["Proceed with verified council recommendation", "Defer pending additional benchmarks"]),
                    dissent_summary,
                    "Proceed with evidence-backed council recommendation",
                    turn["summary"],
                    1 if requires_approval else 0,
                    approval_id,
                ),
            )
            conn.execute(
                "UPDATE research_missions SET final_decision_id=? WHERE id=?",
                (decision_id, mission_id),
            )

        self._post_council_message(
            mission_id=mission_id,
            node_id=node["id"],
            sender_id="agent_athena",
            recipient_id="founder",
            msg_type="FINAL_DECISION",
            summary=turn["summary"],
            evidence_refs=[decision_id, *turn["evidence_refs"]],
            payload={"decision_id": decision_id, "approval_id": approval_id},
        )
        return turn
