"""Shared compute governor for 6 GB VRAM / 16 GB RAM hosts with cooperative cross-app leases."""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import psutil

from backend.core.database import NexusDatabase
from backend.hardware.monitor import HardwareMonitor
from backend.inference.ollama_gateway import (
    InferenceCancelledError,
    OllamaGateway,
    OllamaGatewayError,
)

VRAM_SAFETY_RESERVE_MB = 1400
RAM_SAFETY_FLOOR_MB = 850
RAM_14B_MIN_FREE_MB = 3800
DEFAULT_LEASE_TTL_SECONDS = 180
_LARGE_14B_RE = re.compile(r"(?:^|[:_-])1[34]b(?:$|[:_-])", re.IGNORECASE)


class ComputeBlockedError(OllamaGatewayError):
    """Base error for hardware, lease contention, or emergency-stop inference refusal."""

    def __init__(
        self,
        message: str,
        *,
        status: int = 503,
        retryable: bool = True,
        error_code: str = "compute_blocked",
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, status=status, retryable=retryable, error_code=error_code)
        self.detail = detail or {}


class ResourceBlockedError(ComputeBlockedError):
    """Raised when local RAM/VRAM headroom cannot safely admit the requested model."""

    def __init__(self, reason: str, snapshot: dict[str, Any]) -> None:
        self.snapshot = snapshot
        super().__init__(
            reason,
            status=503,
            retryable=True,
            error_code="resource_blocked",
            detail=snapshot,
        )


class ComputeBusyError(ComputeBlockedError):
    """Raised when Corporation or external GPU compute occupies the slot past wait timeout."""

    def __init__(self, reason: str, external_state: dict[str, Any]) -> None:
        self.external_state = external_state
        super().__init__(
            reason,
            status=429,
            retryable=True,
            error_code="compute_busy",
            detail=external_state,
        )


class EmergencyStopActiveError(ComputeBlockedError):
    """Raised when Nexus emergency stop is latched."""

    def __init__(self, reason: str = "") -> None:
        msg = f"Emergency stop is active: {reason}" if reason else "Emergency stop is active."
        super().__init__(
            msg,
            status=423,
            retryable=False,
            error_code="emergency_stop_active",
            detail={"reason": reason},
        )


@dataclass(frozen=True)
class InferencePlan:
    model_name: str
    num_ctx: int
    num_gpu: int | None
    think: bool | None
    keep_alive: str
    placement_mode: str
    estimated_vram_mb: int = 0
    estimated_ram_mb: int = 0


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _is_corp_process(name: str, cmdline: str) -> bool:
    low_name = name.lower()
    low_cmd = cmdline.lower()
    if "larp-nexus" in low_name or "larp_ai_nexus" in low_cmd:
        return False
    return (
        "larp-backend" in low_name
        or "larp-ai-os" in low_name
        or "larp-ai-os" in low_cmd
        or "larp_ai_os" in low_cmd
    )


class SharedComputeGovernor:
    """Serializes heavyweight inference, coordinates cross-app leases, and enforces safety budgets."""

    def __init__(
        self,
        db: NexusDatabase,
        monitor: HardwareMonitor,
        gateway: OllamaGateway,
        data_dir: Path | str,
    ) -> None:
        self.db = db
        self.monitor = monitor
        self.gateway = gateway
        self.data_dir = Path(data_dir)
        self._gpu_gate = asyncio.Lock()
        self._resident_model: str | None = None
        self._nexus_loaded_models: set[str] = set()
        self._active_cancel_event: asyncio.Event | None = None
        self._corp_cpu_samples: dict[int, tuple[float, float]] = {}

    @property
    def lease_path(self) -> Path:
        """Resolve cooperative lease path (%LOCALAPPDATA%\\LARP\\.compute_lease.json or isolated)."""
        if os.environ.get("NEXUS_ISOLATED_LEASE") == "1":
            return self.data_dir / ".compute_lease.json"
        temp_root = Path(tempfile.gettempdir()).resolve()
        try:
            parent_resolved = self.data_dir.parent.resolve()
        except OSError:
            parent_resolved = self.data_dir.parent
        if parent_resolved == temp_root:
            return self.data_dir / ".compute_lease.json"
        return self.data_dir.parent / ".compute_lease.json"

    def snapshot_resources(self) -> dict[str, Any]:
        """Take a normalized snapshot of host RAM, VRAM, GPU temperature, and resident model."""
        sample = self.monitor.sample()
        ram = sample.get("ram") or {}
        ram_total_bytes = int(ram.get("total_bytes") or 0)
        ram_used_bytes = int(ram.get("used_bytes") or 0)
        ram_avail_bytes = int(ram.get("available_bytes") or max(0, ram_total_bytes - ram_used_bytes))
        ram_total_mb = int(ram_total_bytes / (1024**2))
        ram_used_mb = int(ram_used_bytes / (1024**2))
        ram_free_mb = int(ram_avail_bytes / (1024**2))

        gpus = sample.get("gpus") or []
        gpu0 = gpus[0] if gpus else {}
        vram_total_mb = int((gpu0.get("total_bytes") or 0) / (1024**2))
        vram_used_mb = int((gpu0.get("used_bytes") or 0) / (1024**2))
        vram_free_mb = max(0, vram_total_mb - vram_used_mb)
        gpu_percent = gpu0.get("percent")
        return {
            "ram_total_mb": ram_total_mb,
            "ram_used_mb": ram_used_mb,
            "ram_free_mb": ram_free_mb,
            "ram_percent": ram.get("percent"),
            "vram_total_mb": vram_total_mb,
            "vram_used_mb": vram_used_mb,
            "vram_free_mb": vram_free_mb,
            "gpu_percent": gpu_percent,
            "gpu_temp_c": gpu0.get("temperature_c"),
            "resident_model": self._resident_model,
            "nexus_loaded_models": sorted(self._nexus_loaded_models),
        }

    def _read_foreign_lease(self) -> tuple[bool, dict[str, Any] | None, str]:
        path = self.lease_path
        if not path.is_file():
            return False, None, ""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False, None, ""
        if not isinstance(data, dict):
            return False, None, ""

        holder_app = str(data.get("holder_app") or "")
        holder_pid = int(data.get("holder_pid") or 0)
        if holder_app == "LARP AI Nexus" and holder_pid == os.getpid():
            return False, data, ""

        expires_at = _parse_iso_utc(str(data.get("expires_at") or ""))
        if expires_at is None or expires_at <= _utcnow():
            return False, data, "stale_expired_lease"

        if holder_pid > 0 and not psutil.pid_exists(holder_pid):
            return False, data, "stale_dead_pid_lease"

        model_name = str(data.get("model_name") or "unknown")
        return (
            True,
            data,
            f"Cooperative compute lease held by {holder_app or 'external'} (pid {holder_pid}) for {model_name}",
        )

    def _inspect_corp_cpu_activity(self) -> tuple[bool, list[int], float]:
        """Conservatively measure Corporation backend/app CPU usage without ever terminating it."""
        now_mono = time.monotonic()
        corp_pids: list[int] = []
        max_cpu_pct = 0.0
        active_pids_seen: set[int] = set()

        for proc in psutil.process_iter(["pid", "name"]):
            try:
                info = proc.info
                raw_name = str(info.get("name") or "")
                low_name = raw_name.lower()
                if not any(marker in low_name for marker in ("larp", "python", "powershell", "pwsh")):
                    continue
                cmdline = " ".join(str(part) for part in (proc.cmdline() or []))
                if not _is_corp_process(raw_name, cmdline):
                    continue
                pid = int(info["pid"])
                corp_pids.append(pid)
                active_pids_seen.add(pid)
                cpu_times = proc.cpu_times()
                total_cpu = float(getattr(cpu_times, "user", 0.0) + getattr(cpu_times, "system", 0.0))
                prev = self._corp_cpu_samples.get(pid)
                if prev is not None and now_mono > prev[0]:
                    dt = now_mono - prev[0]
                    cpu_pct = max(0.0, ((total_cpu - prev[1]) / dt) * 100.0)
                    max_cpu_pct = max(max_cpu_pct, cpu_pct)
                self._corp_cpu_samples[pid] = (now_mono, total_cpu)
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                continue

        for stale_pid in list(self._corp_cpu_samples):
            if stale_pid not in active_pids_seen:
                self._corp_cpu_samples.pop(stale_pid, None)

        return max_cpu_pct >= 10.0, corp_pids, round(max_cpu_pct, 1)

    async def detect_external_inference(
        self, settings: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Conservatively detect external compute (Corp lease, foreign Ollama /api/ps, Corp CPU, high GPU)."""
        effective_settings = settings if settings is not None else self.db.settings()
        lease_active, lease_data, lease_reason = self._read_foreign_lease()

        ps = await self.gateway.ollama_status(effective_settings)
        active_names = [
            str(m.get("name"))
            for m in ps.get("active", [])
            if isinstance(m, dict) and m.get("name")
        ]
        foreign_models = [name for name in active_names if name not in self._nexus_loaded_models]
        foreign_ollama_model = bool(foreign_models)

        corp_cpu_active, corp_pids, corp_cpu_pct = await asyncio.to_thread(
            self._inspect_corp_cpu_activity
        )
        raw_hw = await asyncio.to_thread(self.monitor.sample)
        gpus = raw_hw.get("gpus") or []
        gpu_pct = gpus[0].get("percent") if gpus and isinstance(gpus[0], dict) else None
        proc_info = raw_hw.get("processes") or {}
        ollama_runner_active = bool(proc_info.get("ollama_runner_active"))

        high_gpu_compute = bool(
            not self._gpu_gate.locked()
            and gpu_pct is not None
            and float(gpu_pct) >= 40.0
            and (ollama_runner_active or bool(corp_pids) or float(gpu_pct) >= 55.0)
        )
        idle_warm_cache = bool(
            foreign_ollama_model
            and not lease_active
            and not corp_pids
            and not corp_cpu_active
            and (gpu_pct is None or float(gpu_pct) < 15.0)
        )
        blocking_foreign_model = bool(foreign_ollama_model and not idle_warm_cache)

        reasons: list[str] = []
        if lease_active and lease_reason:
            reasons.append(lease_reason)
        if blocking_foreign_model:
            reasons.append(f"Ollama /api/ps has active non-Nexus model(s): {', '.join(foreign_models)}")
        if corp_cpu_active:
            reasons.append(f"Corporation process CPU active ({corp_cpu_pct}% across pids {corp_pids})")
        if high_gpu_compute:
            reasons.append(f"High GPU compute utilization ({gpu_pct}%) detected externally")

        active = bool(lease_active or blocking_foreign_model or corp_cpu_active or high_gpu_compute)
        return {
            "active": active,
            "lease_active": lease_active,
            "foreign_ollama_model": foreign_ollama_model,
            "blocking_foreign_model": blocking_foreign_model,
            "idle_warm_cache": idle_warm_cache,
            "foreign_models": foreign_models,
            "corp_cpu_active": corp_cpu_active,
            "corp_cpu_percent": corp_cpu_pct,
            "corp_pids": corp_pids,
            "high_gpu_compute": high_gpu_compute,
            "gpu_percent": gpu_pct,
            "ollama_online": bool(ps.get("online")),
            "ollama_active": active_names,
            "lease": lease_data,
            "reasons": reasons,
        }

    def forecast_fit(
        self,
        *,
        model_name: str,
        disk_bytes: int | None,
        target_ctx: int = 4096,
        settings: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Check whether a model fits within 6 GB VRAM / 16 GB RAM budgets without mutating state."""
        cfg = settings if settings is not None else self.db.settings()
        try:
            plan = self.plan_placement(
                model_name=model_name,
                disk_bytes=disk_bytes,
                capabilities=[],
                max_context_tokens=max(2048, target_ctx),
                profile="economy" if target_ctx <= 4096 else "balanced",
                prefer_thinking=False,
                settings=cfg,
            )
            return {
                "admissible": True,
                "placement_mode": plan.placement_mode,
                "num_ctx": plan.num_ctx,
                "num_gpu": plan.num_gpu,
                "estimated_vram_mb": plan.estimated_vram_mb,
                "estimated_ram_mb": plan.estimated_ram_mb,
                "reason": "OK",
            }
        except ResourceBlockedError as exc:
            return {
                "admissible": False,
                "placement_mode": "BLOCKED",
                "num_ctx": 0,
                "num_gpu": 0,
                "estimated_vram_mb": 0,
                "estimated_ram_mb": 0,
                "reason": str(exc),
            }

    def plan_placement(
        self,
        model_name: str,
        disk_bytes: int | None,
        capabilities: list[str],
        max_context_tokens: int | None,
        profile: str = "balanced",
        prefer_thinking: bool = False,
        settings: dict[str, Any] | None = None,
    ) -> InferencePlan:
        """Compute safe num_ctx, GPU layer offload, thinking flag, and placement mode for 6 GB VRAM / 16 GB RAM."""
        cfg = settings if settings is not None else self.db.settings()
        res = self.snapshot_resources()
        size_mb = int((disk_bytes or 0) / (1024**2))
        has_thinking = "thinking" in capabilities
        is_14b_class = size_mb >= 7000 or bool(_LARGE_14B_RE.search(model_name or ""))

        if profile == "economy":
            target_ctx = 4096 if (size_mb > 3600 or is_14b_class) else 5120
            think_flag: bool | None = False if has_thinking else None
        elif profile == "deep":
            target_ctx = 8192
            think_flag = (
                True
                if (prefer_thinking and has_thinking)
                else (False if has_thinking else None)
            )
        else:
            target_ctx = 6144
            think_flag = False if has_thinking else None

        if max_context_tokens and max_context_tokens > 0:
            target_ctx = min(target_ctx, int(max_context_tokens))

        ram_free_mb = int(res["ram_free_mb"])
        vram_total_mb = int(res["vram_total_mb"])

        if ram_free_mb < 3200:
            target_ctx = min(target_ctx, 4096 if (size_mb > 3600 or is_14b_class) else 6144)
        if ram_free_mb < 1500 and size_mb > 3500:
            target_ctx = min(target_ctx, 3584)

        if cfg.get("ollama_cpu"):
            needed_ram = max(size_mb + 800, RAM_SAFETY_FLOOR_MB)
            if ram_free_mb < needed_ram:
                raise ResourceBlockedError(
                    f"Insufficient free RAM ({ram_free_mb} MiB < {needed_ram} MiB) for CPU_FORCED {model_name}.",
                    res,
                )
            return InferencePlan(
                model_name=model_name,
                num_ctx=min(target_ctx, 4096),
                num_gpu=0,
                think=think_flag,
                keep_alive="90s",
                placement_mode="CPU_FORCED",
                estimated_vram_mb=0,
                estimated_ram_mb=size_mb + 512,
            )

        if vram_total_mb <= 0:
            needed_ram = max(size_mb + 800, RAM_SAFETY_FLOOR_MB)
            if ram_free_mb < needed_ram:
                raise ResourceBlockedError(
                    f"Insufficient free RAM ({ram_free_mb} MiB < {needed_ram} MiB) for CPU_NO_GPU {model_name}.",
                    res,
                )
            return InferencePlan(
                model_name=model_name,
                num_ctx=min(target_ctx, 4096),
                num_gpu=0,
                think=think_flag,
                keep_alive="90s",
                placement_mode="CPU_NO_GPU",
                estimated_vram_mb=0,
                estimated_ram_mb=size_mb + 512,
            )

        if is_14b_class:
            allow_override = bool(cfg.get("allow_unsafe_14b_override"))
            if ram_free_mb < RAM_14B_MIN_FREE_MB and not allow_override:
                raise ResourceBlockedError(
                    f"Blocked unsafe 14B load for {model_name}: free RAM {ram_free_mb} MiB < {RAM_14B_MIN_FREE_MB} MiB.",
                    res,
                )
            if ram_free_mb < RAM_SAFETY_FLOOR_MB:
                raise ResourceBlockedError(
                    f"Critically low free RAM ({ram_free_mb} MiB) for {model_name}.",
                    res,
                )
            bounded_ctx = min(target_ctx, 3072)
            return InferencePlan(
                model_name=model_name,
                num_ctx=bounded_ctx,
                num_gpu=20,
                think=think_flag,
                keep_alive="60s",
                placement_mode="BOUNDED_HYBRID_14B",
                estimated_vram_mb=min(vram_total_mb - 600, 4800),
                estimated_ram_mb=max(2600, int(size_mb * 0.55)),
            )

        effective_vram_budget = max(0, vram_total_mb - VRAM_SAFETY_RESERVE_MB)
        full_gpu_threshold = max(3600, effective_vram_budget - 600)
        if size_mb <= full_gpu_threshold:
            if ram_free_mb < RAM_SAFETY_FLOOR_MB:
                raise ResourceBlockedError(
                    f"Insufficient system RAM ({ram_free_mb} MiB < {RAM_SAFETY_FLOOR_MB} MiB) to load {model_name}.",
                    res,
                )
            kv_est = max(256, int(target_ctx * 0.12))
            return InferencePlan(
                model_name=model_name,
                num_ctx=target_ctx,
                num_gpu=None,
                think=think_flag,
                keep_alive="90s",
                placement_mode="FULL_GPU",
                estimated_vram_mb=min(vram_total_mb, size_mb + kv_est),
                estimated_ram_mb=512,
            )

        # 7B-9B edge hybrid fit on 6 GB VRAM + 16 GB RAM
        min_ram_needed = max(1200, int(size_mb * 0.35))
        if ram_free_mb < min_ram_needed:
            raise ResourceBlockedError(
                f"Insufficient system RAM ({ram_free_mb} MiB < {min_ram_needed} MiB) for hybrid placement of {model_name} ({size_mb} MiB).",
                res,
            )
        bounded_ctx = min(target_ctx, 4608 if ram_free_mb >= 2000 else 3584)
        return InferencePlan(
            model_name=model_name,
            num_ctx=bounded_ctx,
            num_gpu=None,
            think=think_flag,
            keep_alive="90s",
            placement_mode="EDGE_VRAM_HYBRID",
            estimated_vram_mb=min(vram_total_mb, max(size_mb - 1024, effective_vram_budget)),
            estimated_ram_mb=max(1024, int(size_mb * 0.35)),
        )

    def _acquire_lease(self, plan: InferencePlan, ttl_seconds: int = DEFAULT_LEASE_TTL_SECONDS) -> str:
        lease_id = f"lease_{uuid.uuid4().hex[:16]}"
        now = _utcnow()
        expires = now + timedelta(seconds=max(30, int(ttl_seconds)))
        acquired_iso = now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        expires_iso = expires.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

        payload = {
            "lease_id": lease_id,
            "holder_app": "LARP AI Nexus",
            "holder_pid": os.getpid(),
            "model_name": plan.model_name,
            "workload_kind": "inference",
            "vram_reserved_mb": plan.estimated_vram_mb,
            "ram_reserved_mb": plan.estimated_ram_mb,
            "acquired_at": acquired_iso,
            "expires_at": expires_iso,
        }
        self.lease_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.lease_path.with_name(f".compute_lease.{os.getpid()}.tmp")
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp_path, self.lease_path)

        with self.db.connect() as conn:
            conn.execute(
                """UPDATE compute_leases
                   SET status = 'EXPIRED'
                   WHERE status = 'ACTIVE' AND expires_at != '' AND expires_at < ?""",
                (acquired_iso,),
            )
            conn.execute(
                """INSERT INTO compute_leases(
                    id, holder_app, holder_pid, model_name, workload_kind,
                    vram_reserved_mb, ram_reserved_mb, status, acquired_at, expires_at
                ) VALUES (?, 'LARP AI Nexus', ?, ?, 'inference', ?, ?, 'ACTIVE', ?, ?)""",
                (
                    lease_id,
                    os.getpid(),
                    plan.model_name,
                    plan.estimated_vram_mb,
                    plan.estimated_ram_mb,
                    acquired_iso,
                    expires_iso,
                ),
            )
        return lease_id

    def _release_lease(self, lease_id: str, *, preempted: bool = False) -> None:
        status = "PREEMPTED" if preempted else "RELEASED"
        released_iso = _utcnow().strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE compute_leases SET status = ?, released_at = ? WHERE id = ? AND status = 'ACTIVE'",
                (status, released_iso, lease_id),
            )
        if self.lease_path.is_file():
            try:
                current = json.loads(self.lease_path.read_text(encoding="utf-8"))
                if (
                    isinstance(current, dict)
                    and current.get("lease_id") == lease_id
                    and int(current.get("holder_pid") or 0) == os.getpid()
                ):
                    self.lease_path.unlink(missing_ok=True)
            except (OSError, ValueError):
                pass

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
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO nexus_events(mission_id, node_id, event_type, actor, summary, detail_json)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    mission_id,
                    node_id,
                    event_type,
                    actor,
                    summary[:500],
                    json.dumps(detail or {}),
                ),
            )

    def is_emergency_stopped(self) -> bool:
        """Return True if the operating_state emergency_stop flag is latched."""
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT emergency_stop FROM operating_state WHERE id = 'singleton'"
            ).fetchone()
        return bool(row and int(row["emergency_stop"]) == 1)

    def set_emergency_stop(self, active: bool, reason: str = "") -> dict[str, Any]:
        """Toggle emergency stop state, interrupt active inference, and mark active leases preempted."""
        flag = 1 if active else 0
        clean_reason = (reason or "").strip() if active else ""
        with self.db.connect() as conn:
            conn.execute(
                """UPDATE operating_state
                   SET emergency_stop = ?,
                       emergency_reason = ?,
                       updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                   WHERE id = 'singleton'""",
                (flag, clean_reason),
            )
            if active:
                conn.execute(
                    """UPDATE compute_leases
                       SET status = 'PREEMPTED',
                           released_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                       WHERE status = 'ACTIVE' AND holder_app = 'LARP AI Nexus'"""
                )
                conn.execute(
                    """INSERT INTO nexus_events(event_type, actor, summary, detail_json)
                       VALUES ('emergency_stop', 'governor', ?, ?)""",
                    (
                        f"Emergency stop engaged: {clean_reason or 'founder request'}",
                        json.dumps({"active": True, "reason": clean_reason}),
                    ),
                )
            else:
                conn.execute(
                    """INSERT INTO nexus_events(event_type, actor, summary, detail_json)
                       VALUES ('emergency_stop_cleared', 'governor', 'Emergency stop cleared', '{}')"""
                )
            row = conn.execute(
                "SELECT * FROM operating_state WHERE id = 'singleton'"
            ).fetchone()

        if active and self._active_cancel_event is not None:
            self._active_cancel_event.set()
        return dict(row) if row else {"emergency_stop": flag, "emergency_reason": clean_reason}

    async def unload_resident(self, settings: dict[str, Any] | None = None) -> list[str]:
        """Safely unload Nexus-loaded resident Ollama models without disrupting external leases."""
        effective_settings = settings if settings is not None else self.db.settings()
        lease_active, _, _ = self._read_foreign_lease()
        if lease_active:
            return []

        ps = await self.gateway.ollama_status(effective_settings)
        active_names = [
            str(m.get("name"))
            for m in ps.get("active", [])
            if isinstance(m, dict) and m.get("name")
        ]
        unloaded: list[str] = []
        for name in active_names:
            if self._nexus_loaded_models and name not in self._nexus_loaded_models:
                continue
            if await self.gateway.unload_model(name, effective_settings):
                unloaded.append(name)
                self._nexus_loaded_models.discard(name)
                if self._resident_model == name:
                    self._resident_model = None
        return unloaded

    async def _notify_status(
        self, callback: Callable[[str], Any] | None, status: str
    ) -> None:
        if callback is None:
            return
        result = callback(status)
        if inspect.isawaitable(result):
            await result

    async def _wait_for_external_compute(
        self,
        settings: dict[str, Any],
        *,
        mission_id: str | None,
        node_id: str | None,
        on_status: Callable[[str], Any] | None,
        cancel_event: asyncio.Event | None,
        timeout_sec: float,
    ) -> None:
        if not settings.get("cooperative_lease_enabled", True):
            return

        ext = await self.detect_external_inference(settings)
        if not ext["active"]:
            return

        await self._notify_status(on_status, "WAITING_COMPUTE")
        self._emit_event(
            event_type="waiting_compute",
            actor="governor",
            summary=f"Waiting politely for external compute: {'; '.join(ext['reasons'])}",
            mission_id=mission_id,
            node_id=node_id,
            detail=ext,
        )

        deadline = time.monotonic() + max(0.0, float(timeout_sec))
        while ext["active"]:
            if self.is_emergency_stopped():
                raise EmergencyStopActiveError("Emergency stop activated while waiting for compute.")
            if cancel_event is not None and cancel_event.is_set():
                raise InferenceCancelledError("Cancelled while waiting for external compute slot.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ComputeBusyError(
                    f"External compute active after {timeout_sec:.1f}s wait: {'; '.join(ext['reasons'])}",
                    ext,
                )
            await asyncio.sleep(min(0.5, remaining))
            ext = await self.detect_external_inference(settings)

    async def execute_chat(
        self,
        *,
        model_id: str | None = None,
        model_name: str | None = None,
        messages: list[dict[str, Any]],
        system: str = "",
        temperature: float = 0.2,
        max_tokens: int = 1024,
        profile: str = "balanced",
        prefer_thinking: bool = False,
        response_format: str | dict[str, Any] | None = None,
        mission_id: str | None = None,
        node_id: str | None = None,
        actor: str = "nexus",
        timeout_seconds: float = 120.0,
        cancel_event: asyncio.Event | None = None,
        on_status: Callable[[str], Any] | None = None,
        wait_timeout_sec: float | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Acquire exclusive cooperative GPU slot, manage model swap safely, and execute inference."""
        if self.is_emergency_stopped():
            raise EmergencyStopActiveError()

        target = (model_id or model_name or "").strip()
        if not target:
            raise OllamaGatewayError("Either model_id or model_name is required.", status=422)

        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM model_registry WHERE id = ? OR model_name = ? LIMIT 1",
                (target, target),
            ).fetchone()
            settings = self.db.settings()

        if row is None:
            raise OllamaGatewayError(
                f"Model '{target}' is not registered in model_registry.",
                status=404,
                retryable=False,
                error_code="model_not_found",
            )
        if int(row["is_embedding"]) == 1:
            raise OllamaGatewayError(
                f"Model '{row['model_name']}' is an embedding model and cannot run chat.",
                status=422,
                retryable=False,
                error_code="invalid_model_type",
            )

        resolved_id = str(row["id"])
        resolved_name = str(row["model_name"])
        caps = json.loads(row["capabilities_json"] or "[]")
        disk_bytes = int(row["disk_bytes"] or 0)
        max_ctx = int(row["max_context_tokens"] or 4096)

        effective_wait = (
            float(wait_timeout_sec)
            if wait_timeout_sec is not None
            else float(settings.get("external_wait_timeout_sec", 15.0))
        )

        async with self._gpu_gate:
            if self.is_emergency_stopped():
                raise EmergencyStopActiveError()

            await self._wait_for_external_compute(
                settings,
                mission_id=mission_id,
                node_id=node_id,
                on_status=on_status,
                cancel_event=cancel_event,
                timeout_sec=effective_wait,
            )

            ps = await self.gateway.ollama_status(settings)
            active_names = [
                str(m.get("name"))
                for m in ps.get("active", [])
                if isinstance(m, dict) and m.get("name")
            ]
            evicted: list[str] = []
            for loaded in active_names:
                if loaded != resolved_name:
                    if await self.gateway.unload_model(loaded, settings):
                        evicted.append(loaded)
                    self._nexus_loaded_models.discard(loaded)
                    if self._resident_model == loaded:
                        self._resident_model = None
            if evicted:
                self._emit_event(
                    event_type="resource_swap",
                    actor="governor",
                    summary=f"Unloaded {evicted} before loading {resolved_name}",
                    mission_id=mission_id,
                    node_id=node_id,
                    detail={"evicted": evicted, "next_model": resolved_name},
                )

            plan = self.plan_placement(
                model_name=resolved_name,
                disk_bytes=disk_bytes,
                capabilities=caps,
                max_context_tokens=max_ctx,
                profile=profile,
                prefer_thinking=prefer_thinking,
                settings=settings,
            )

            before = self.snapshot_resources()
            lease_id = self._acquire_lease(plan)
            # Mark model as owned by Nexus before dispatching so timeouts/cancellations cannot orphan it as foreign.
            self._resident_model = plan.model_name
            self._nexus_loaded_models.add(plan.model_name)
            internal_cancel = cancel_event or asyncio.Event()
            self._active_cancel_event = internal_cancel
            preempted = False

            await self._notify_status(on_status, "REASONING")

            try:
                est_prompt_tokens = max(
                    1,
                    (len(system) + sum(len(str(m.get("content") or "")) for m in messages)) // 4,
                )
                text = ""
                metrics: dict[str, Any] = {}
                for attempt in range(2):
                    if self.is_emergency_stopped():
                        preempted = True
                        raise EmergencyStopActiveError()

                    ctx_try = plan.num_ctx if attempt == 0 else min(plan.num_ctx, 3072)
                    think_try = plan.think if attempt == 0 else (False if "thinking" in caps else None)
                    out_budget = max(128, min(int(max_tokens), max(256, ctx_try - est_prompt_tokens - 64)))

                    try:
                        text, metrics = await self.gateway.chat_once(
                            model=plan.model_name,
                            settings=settings,
                            messages=messages,
                            system=system,
                            temperature=temperature,
                            max_tokens=out_budget,
                            num_ctx=ctx_try,
                            num_gpu=plan.num_gpu,
                            think=think_try,
                            keep_alive=plan.keep_alive,
                            response_format=response_format,
                            timeout_seconds=timeout_seconds,
                            cancel_event=internal_cancel,
                        )
                        if (
                            attempt == 0
                            and not text.strip()
                            and metrics.get("done_reason") == "length"
                            and metrics.get("thinking_present")
                        ):
                            # Recover cleanly when thinking consumed the entire output token budget.
                            self._emit_event(
                                event_type="resource_recovery",
                                actor="governor",
                                summary=f"Empty output from thinking truncation on {resolved_name}; retrying with think=False",
                                mission_id=mission_id,
                                node_id=node_id,
                            )
                            continue
                        plan = InferencePlan(
                            model_name=plan.model_name,
                            num_ctx=ctx_try,
                            num_gpu=plan.num_gpu,
                            think=think_try,
                            keep_alive=plan.keep_alive,
                            placement_mode=plan.placement_mode,
                            estimated_vram_mb=plan.estimated_vram_mb,
                            estimated_ram_mb=plan.estimated_ram_mb,
                        )
                        break
                    except InferenceCancelledError:
                        preempted = self.is_emergency_stopped()
                        raise
                    except OllamaGatewayError as exc:
                        err_low = str(exc).casefold()
                        if not exc.retryable or attempt == 1 or "timeout" in err_low:
                            if exc.status == 503 and any(
                                k in err_low for k in ("memory", "vram", "cuda", "allocate")
                            ):
                                raise ResourceBlockedError(str(exc), self.snapshot_resources()) from exc
                            raise
                        await self.gateway.unload_model(plan.model_name, settings)
                        self._nexus_loaded_models.discard(plan.model_name)
                        self._resident_model = None
                        self._emit_event(
                            event_type="resource_recovery",
                            actor="governor",
                            summary=f"Recovered {resolved_name} by unloading & stepping num_ctx to {min(plan.num_ctx, 3072)}",
                            mission_id=mission_id,
                            node_id=node_id,
                            detail={"error": str(exc)},
                        )
                        await asyncio.sleep(0.5)
            finally:
                self._active_cancel_event = None
                self._release_lease(lease_id, preempted=preempted)

            after = self.snapshot_resources()
            self._resident_model = plan.model_name
            self._nexus_loaded_models.add(plan.model_name)

            metrics["model_id"] = resolved_id
            metrics["placement_mode"] = plan.placement_mode
            metrics["num_ctx"] = plan.num_ctx
            metrics["num_gpu"] = plan.num_gpu
            metrics["lease_id"] = lease_id
            metrics["vram_used_mb"] = after["vram_used_mb"]
            metrics["vram_total_mb"] = after["vram_total_mb"]
            metrics["ram_used_mb"] = after["ram_used_mb"]
            metrics["ram_free_mb"] = after["ram_free_mb"]
            metrics["peak_vram_mb"] = max(before["vram_used_mb"], after["vram_used_mb"])
            metrics["peak_ram_mb"] = max(before["ram_used_mb"], after["ram_used_mb"])

            self._emit_event(
                event_type="inference_completed",
                actor=actor,
                summary=f"{resolved_name} ({plan.placement_mode}) -> {metrics.get('eval_count', 0)} tok @ {metrics.get('tokens_per_sec', 0.0)} tok/s",
                mission_id=mission_id,
                node_id=node_id,
                detail=metrics,
            )
            return text, metrics
