"""SQLite persistence layer for LARP AI NEXUS v1.0.0."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from backend.core.schema import apply_migrations

DEFAULT_SETTINGS: dict[str, Any] = {
    "external_network": False,
    "theme": "dark",
    "ram_warning": 85,
    "vram_warning": 90,
    "ollama_port": 11434,
    "embedding_model": "",
    "ollama_cpu": False,
    "local_port": 1234,
    "compatible_url": "",
    "monitor_interval_sec": 30,
    "default_token_budget": 60000,
    "allow_experimental_models": False,
    "cooperative_lease_enabled": True,
}


class NexusDatabase:
    """Thread-safe SQLite database wrapper configured for WAL mode and forward-only migrations."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            apply_migrations(conn, self.path)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def settings(self) -> dict[str, Any]:
        with self.connect() as conn:
            stored = {
                row["key"]: json.loads(row["value"])
                for row in conn.execute("SELECT key, value FROM settings")
            }
        return DEFAULT_SETTINGS | stored

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not patch:
            return self.settings()
        with self.connect() as conn:
            conn.executemany(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ((key, json.dumps(value)) for key, value in patch.items()),
            )
            self.record_activity(conn, "settings", "Updated Nexus workspace settings")
        return self.settings()

    @staticmethod
    def record_activity(conn: sqlite3.Connection, kind: str, summary: str) -> None:
        conn.execute(
            "INSERT INTO activity(kind, summary) VALUES (?, ?)",
            (kind, summary),
        )
        conn.execute(
            "DELETE FROM activity WHERE id <= (SELECT COALESCE(max(id), 0) - 2000 FROM activity)"
        )

    def recent_activity(self, limit: int = 20) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, kind, summary, created_at FROM activity ORDER BY id DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
        return [dict(row) for row in rows]
