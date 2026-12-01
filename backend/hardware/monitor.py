"""Hardware, GPU, and external compute process monitor for LARP AI NEXUS."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

GPU_FIELDS = (
    "name",
    "driver_version",
    "utilization.gpu",
    "memory.used",
    "memory.total",
    "temperature.gpu",
)


def parse_gpu_rows(output: str) -> list[dict[str, Any]]:
    """Parse CSV rows emitted by nvidia-smi --query-gpu."""
    devices: list[dict[str, Any]] = []
    for line in output.splitlines():
        fields = line.rsplit(",", 5)
        if len(fields) != 6:
            continue
        name, driver, utilization, used, total, temperature = (
            field.strip() for field in fields
        )

        def number(value: str, scale: int = 1) -> float | None:
            try:
                return float(value) * scale
            except ValueError:
                return None

        devices.append(
            {
                "name": name,
                "driver": driver,
                "percent": number(utilization),
                "used_bytes": number(used, 1024**2),
                "total_bytes": number(total, 1024**2),
                "temperature_c": number(temperature),
            }
        )
    return devices


def _resolve_disk_probe(path: Path) -> Path:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return probe


_RELEVANT_PROC_NAME_MARKERS = (
    "larp",
    "ollama",
    "llama",
    "python",
    "uvicorn",
    "powershell",
    "pwsh",
)


class HardwareMonitor:
    """Monitors CPU, RAM, disk, NVIDIA GPU telemetry, and local AI compute processes."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.nvidia_smi = shutil.which("nvidia-smi")
        if not self.nvidia_smi and platform.system() == "Windows":
            program_files = os.environ.get("ProgramFiles")
            if program_files:
                legacy_path = Path(
                    program_files, "NVIDIA Corporation", "NVSMI", "nvidia-smi.exe"
                )
                if legacy_path.is_file():
                    self.nvidia_smi = str(legacy_path)
        self.lock = threading.Lock()
        self.cached: dict[str, Any] = {}
        self.last_sample = 0.0
        self.previous_cpu = psutil.cpu_times()
        self.started = time.monotonic()

    def gpus(self) -> list[dict[str, Any]]:
        if not self.nvidia_smi:
            return []
        try:
            result = subprocess.run(
                [
                    self.nvidia_smi,
                    "--query-gpu=" + ",".join(GPU_FIELDS),
                    "--format=csv,noheader,nounits",
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=2,
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return parse_gpu_rows(result.stdout)
        except (OSError, subprocess.SubprocessError):
            return []

    def inspect_compute_processes(self) -> dict[str, Any]:
        """Inspect active Corporation backend and Ollama inference processes safely."""
        larp_pids: list[int] = []
        larp_rss = 0
        ollama_pids: list[int] = []
        ollama_rss = 0
        ollama_runner_active = False
        nexus_pids: list[int] = []
        items: list[dict[str, Any]] = []

        for proc in psutil.process_iter(["pid", "name"]):
            try:
                info = proc.info
                raw_name = (info.get("name") or "").strip()
                lower_name = raw_name.lower()
                # Prefilter by image name before opening remote PEB handles for cmdline/memory.
                if not any(marker in lower_name for marker in _RELEVANT_PROC_NAME_MARKERS):
                    continue
                cmdline_parts = proc.cmdline() or []
                cmdline_str = " ".join(str(part) for part in cmdline_parts).lower()
                rss_bytes = int(getattr(proc.memory_info(), "rss", 0) or 0)
                pid = int(info["pid"])
                status = str(proc.status() or "")

                role: str | None = None
                if "larp-nexus-backend" in lower_name or "backend.serve" in cmdline_str:
                    role = "nexus_backend"
                    nexus_pids.append(pid)
                elif (
                    "larp-backend" in lower_name
                    or "larp-ai-os" in cmdline_str
                    or "larp_ai_os" in cmdline_str
                ):
                    role = "corp_backend"
                    larp_pids.append(pid)
                    larp_rss += rss_bytes
                elif "ollama" in lower_name:
                    is_runner = (
                        "llama_server" in lower_name
                        or "runner" in cmdline_str
                        or "llama" in lower_name
                    )
                    role = "ollama_runner" if is_runner else "ollama"
                    ollama_pids.append(pid)
                    ollama_rss += rss_bytes
                    if is_runner:
                        ollama_runner_active = True

                if role is not None:
                    items.append(
                        {
                            "pid": pid,
                            "name": raw_name,
                            "role": role,
                            "rss_mb": round(rss_bytes / (1024**2), 1),
                            "status": status,
                        }
                    )
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                continue

        return {
            "larp_backend_active": bool(larp_pids),
            "larp_backend_pids": larp_pids,
            "larp_backend_rss_mb": round(larp_rss / (1024**2), 1),
            "ollama_active": bool(ollama_pids),
            "ollama_runner_active": ollama_runner_active,
            "ollama_pids": ollama_pids,
            "ollama_rss_mb": round(ollama_rss / (1024**2), 1),
            "nexus_backend_pids": nexus_pids,
            "items": items,
        }

    def sample(self, *, force: bool = False) -> dict[str, Any]:
        with self.lock:
            now_mono = time.monotonic()
            if not force and now_mono - self.last_sample < 2.5 and self.cached:
                return self.cached

            current = psutil.cpu_times()
            previous = self.previous_cpu
            elapsed = sum(current) - sum(previous)
            elapsed -= getattr(current, "guest", 0) - getattr(previous, "guest", 0)
            elapsed -= getattr(current, "guest_nice", 0) - getattr(previous, "guest_nice", 0)
            idle = current.idle - previous.idle
            idle += getattr(current, "iowait", 0) - getattr(previous, "iowait", 0)
            cpu = (
                round(max(0.0, min(100.0, (elapsed - idle) / elapsed * 100.0)), 1)
                if elapsed > 0
                else None
            )
            self.previous_cpu = current

            memory = psutil.virtual_memory()
            disk_probe = _resolve_disk_probe(self.data_dir)
            disk = psutil.disk_usage(str(disk_probe))

            self.cached = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "platform": f"{platform.system()} {platform.release()}",
                "architecture": platform.machine(),
                "uptime_seconds": int(now_mono - self.started),
                "cpu": {
                    "percent": cpu,
                    "logical_cores": psutil.cpu_count(),
                    "physical_cores": psutil.cpu_count(logical=False),
                },
                "ram": {
                    "percent": memory.percent,
                    "used_bytes": memory.total - memory.available,
                    "total_bytes": memory.total,
                    "available_bytes": memory.available,
                },
                "disk": {
                    "percent": disk.percent,
                    "used_bytes": disk.used,
                    "total_bytes": disk.total,
                    "free_bytes": disk.free,
                },
                "gpus": self.gpus(),
                "processes": self.inspect_compute_processes(),
            }
            self.last_sample = now_mono
            return self.cached
