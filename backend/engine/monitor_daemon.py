"""Lightweight passive monitor scheduler for LARP AI NEXUS (zero idle GPU inference)."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from backend.core.config import NexusConfig
from backend.core.database import NexusDatabase


class MonitorScheduler:
    """Periodic passive observer active when operating_state.mode == 'MONITOR'."""

    def __init__(
        self,
        db: NexusDatabase,
        config: NexusConfig,
        governor: Any = None,
        bridge: Any = None,
    ) -> None:
        self.db = db
        self.config = config
        self.governor = governor
        self.bridge = bridge
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    def attach_bridge(self, bridge: Any) -> None:
        self.bridge = bridge

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._stop_event.clear()
        self._task = loop.create_task(self._loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            interval = 30
            mode = "SUPERVISED"
            paused = False
            emergency_stop = False
            try:
                with self.db.connect() as conn:
                    row = conn.execute(
                        "SELECT mode, paused, emergency_stop, monitor_interval_sec FROM operating_state WHERE id='singleton'"
                    ).fetchone()
                    if row is not None:
                        mode = str(row["mode"])
                        paused = bool(row["paused"])
                        emergency_stop = bool(row["emergency_stop"])
                        interval = max(5, int(row["monitor_interval_sec"]))
                if mode == "MONITOR" and not paused and not emergency_stop:
                    await self.run_tick(force=False)
            except asyncio.CancelledError:
                raise
            except Exception:
                pass

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
            except TimeoutError:
                continue

    def _read_compute_lease(self) -> dict[str, Any] | None:
        lease_path = self.config.compute_lease_path
        if not lease_path.is_file():
            return None
        try:
            data = json.loads(lease_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def _inspect_corp_failures_readonly(self) -> tuple[str, list[dict[str, Any]]]:
        """Inspect Corporation DB strictly with mode=ro URI for newly failed projects."""
        corp_db = self.config.corp_db_path
        if not corp_db.is_file():
            return "not_found", []
        uri = f"{corp_db.resolve().as_uri()}?mode=ro"
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=2.0)
            conn.row_factory = sqlite3.Row
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "projects" not in tables:
                return "no_projects_table", []

            failed_rows = conn.execute(
                """
                SELECT id, slug, name, status, error_detail, updated_at
                FROM projects
                WHERE UPPER(status) IN ('FAILED', 'ERROR', 'FAULTED')
                ORDER BY updated_at DESC
                LIMIT 20
                """
            ).fetchall()
            failed = [dict(r) for r in failed_rows]

            with self.db.connect() as nexus_conn:
                investigated = {
                    row[0]
                    for row in nexus_conn.execute(
                        "SELECT source_project_id FROM failure_investigations"
                    ).fetchall()
                }
                already_flagged = {
                    row[0]
                    for row in nexus_conn.execute(
                        "SELECT detail_json FROM nexus_events WHERE event_type='monitor_corp_failure_detected'"
                    ).fetchall()
                }

            new_failures = []
            for item in failed:
                pid = str(item["id"])
                if pid in investigated:
                    continue
                if any(pid in raw for raw in already_flagged):
                    continue
                new_failures.append(item)

            corp_status = "healthy" if not failed else f"{len(failed)}_failed_projects"
            return corp_status, new_failures
        except sqlite3.Error:
            return "read_error", []
        finally:
            if conn is not None:
                conn.close()

    async def run_tick(self, *, force: bool = False) -> dict[str, Any]:
        """Execute one passive telemetry + read-only Corporation health tick."""
        with self.db.connect() as conn:
            op = conn.execute(
                "SELECT mode, paused, emergency_stop FROM operating_state WHERE id='singleton'"
            ).fetchone()
        mode = str(op["mode"]) if op else "SUPERVISED"
        if not force and mode != "MONITOR":
            return {"skipped": True, "reason": f"Operating mode is {mode}"}

        settings = self.db.settings()
        ram_pct: float | None = None
        vram_pct: float | None = None
        ollama_online = False
        external_active = False

        if self.governor is not None:
            try:
                snap = self.governor.snapshot_resources()
                ram_pct = snap.get("ram_percent")
                vram_total = float(snap.get("vram_total_mb") or 0)
                vram_used = float(snap.get("vram_used_mb") or 0)
                if vram_total > 0:
                    vram_pct = round((vram_used / vram_total) * 100.0, 1)
            except Exception:
                pass
            if hasattr(self.governor, "detect_external_inference"):
                try:
                    ext = self.governor.detect_external_inference(settings)
                    if asyncio.iscoroutine(ext):
                        ext = await ext
                    if isinstance(ext, dict):
                        external_active = bool(ext.get("external_active") or ext.get("lease_conflict"))
                except Exception:
                    pass
            if hasattr(self.governor, "gateway") and self.governor.gateway is not None:
                try:
                    status = await self.governor.gateway.ollama_status(settings)
                    ollama_online = bool(status.get("online"))
                except Exception:
                    pass

        lease = self._read_compute_lease()
        if lease and str(lease.get("holder_app") or "").lower() not in {"", "nexus", "larp-ai-nexus"}:
            external_active = True

        corp_status, new_failures = self._inspect_corp_failures_readonly()
        actions_taken: list[str] = []

        if self.bridge is not None and hasattr(self.bridge, "discover_corporation"):
            try:
                disc = self.bridge.discover_corporation()
                if disc.get("db_exists"):
                    actions_taken.append(f"corp_readonly_check:{corp_status}")
            except Exception:
                pass

        for failure in new_failures[:5]:
            pid = str(failure["id"])
            pname = str(failure.get("name") or pid)
            actions_taken.append(f"recommend_investigation:{pid}")
            with self.db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO nexus_events(event_type, actor, summary, detail_json)
                    VALUES ('monitor_corp_failure_detected', 'monitor_scheduler', ?, ?)
                    """,
                    (
                        f"New Corporation failure detected in '{pname}'; queued SUPERVISED investigation recommendation",
                        json.dumps({"project_id": pid, "project_name": pname, "recommended_mode": "SUPERVISED"}),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO council_messages(
                        id, mission_id, node_id, sender_id, recipient_id, msg_type,
                        summary, evidence_refs_json, payload_json
                    ) VALUES (?, NULL, NULL, 'agent_athena', 'founder', 'MONITOR_ALERT', ?, ?, ?)
                    """,
                    (
                        f"cmsg_{uuid.uuid4().hex[:12]}",
                        f"Passive Monitor detected newly failed Corporation project '{pname}' ({pid}). Recommend running Failure Investigation.",
                        json.dumps([f"corp_project:{pid}"]),
                        json.dumps({"project_id": pid, "recommended_mode": "SUPERVISED"}),
                    ),
                )
                self.db.record_activity(
                    conn,
                    "monitor",
                    f"Recommended investigation for newly failed Corporation project '{pname}'",
                )

        summary = (
            f"mode={mode}, corp={corp_status}, new_failures={len(new_failures)}, "
            f"external_inference={external_active}, ollama_online={ollama_online}"
        )
        with self.db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO monitor_ticks(
                    mode, ollama_online, external_inference_active, corp_status,
                    ram_percent, vram_percent, findings_count, actions_taken_json, summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mode,
                    1 if ollama_online else 0,
                    1 if external_active else 0,
                    corp_status,
                    ram_pct,
                    vram_pct,
                    len(new_failures),
                    json.dumps(actions_taken),
                    summary,
                ),
            )
            tick_id = int(cursor.lastrowid or 0)
            row = conn.execute("SELECT * FROM monitor_ticks WHERE id=?", (tick_id,)).fetchone()
        return dict(row) if row else {"id": tick_id, "summary": summary, "findings_count": len(new_failures)}
