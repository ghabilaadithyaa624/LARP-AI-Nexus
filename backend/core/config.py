"""Runtime configuration and read-only Corporation path discovery for LARP AI Nexus."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from platformdirs import user_data_path

DEV_ORIGIN = "http://127.0.0.1:1421"
DEFAULT_CORP_REPO_DIR = Path.home() / "Downloads" / "LARP-AI-OS"


def default_data_dir() -> Path:
    return user_data_path("LARP AI Nexus", "LARP")


def default_corp_data_dir() -> Path:
    return user_data_path("LARP AI OS", "LARP")


@dataclass(frozen=True)
class NexusConfig:
    """Validated runtime configuration for the LARP AI Nexus backend."""

    data_dir: Path = field(default_factory=default_data_dir)
    token: str = ""
    browser_origin: str | None = None
    corp_repo_dir: Path | None = None
    corp_data_dir: Path | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.data_dir, Path):
            object.__setattr__(self, "data_dir", Path(self.data_dir))
        if self.corp_repo_dir is None:
            object.__setattr__(self, "corp_repo_dir", DEFAULT_CORP_REPO_DIR)
        elif not isinstance(self.corp_repo_dir, Path):
            object.__setattr__(self, "corp_repo_dir", Path(self.corp_repo_dir))
        if self.corp_data_dir is None:
            object.__setattr__(self, "corp_data_dir", default_corp_data_dir())
        elif not isinstance(self.corp_data_dir, Path):
            object.__setattr__(self, "corp_data_dir", Path(self.corp_data_dir))

        if len(self.token) < 32 or not self.token.isascii():
            raise ValueError(
                "Set NEXUS_API_TOKEN to a random ASCII token of at least 32 characters."
            )
        if self.browser_origin and self.browser_origin != DEV_ORIGIN:
            raise ValueError(f"The development origin must be {DEV_ORIGIN}.")

    @classmethod
    def from_environment(cls) -> NexusConfig:
        raw_data_dir = os.environ.get("NEXUS_DATA_DIR")
        raw_corp_repo = os.environ.get("NEXUS_CORP_REPO_DIR")
        raw_corp_data = os.environ.get("NEXUS_CORP_DATA_DIR")
        raw_origin = os.environ.get("NEXUS_DEV_ORIGIN") or None
        return cls(
            data_dir=Path(raw_data_dir) if raw_data_dir else default_data_dir(),
            token=os.environ.get("NEXUS_API_TOKEN", ""),
            browser_origin=raw_origin,
            corp_repo_dir=Path(raw_corp_repo) if raw_corp_repo else DEFAULT_CORP_REPO_DIR,
            corp_data_dir=Path(raw_corp_data) if raw_corp_data else default_corp_data_dir(),
        )

    @property
    def origins(self) -> list[str]:
        allowed = [
            "http://tauri.localhost",
            "https://tauri.localhost",
            "tauri://localhost",
        ]
        if self.browser_origin:
            allowed.append(self.browser_origin)
        return allowed

    @property
    def db_path(self) -> Path:
        return self.data_dir / "nexus.sqlite3"

    @property
    def brain_dir(self) -> Path:
        return self.data_dir / "LARP-Nexus-Brain"

    @property
    def compute_lease_path(self) -> Path:
        return user_data_path("LARP AI Nexus", "LARP").parent / ".compute_lease.json"

    @property
    def corp_db_path(self) -> Path:
        assert self.corp_data_dir is not None
        return self.corp_data_dir / "workspace.sqlite3"

    @property
    def corp_brain_dir(self) -> Path:
        assert self.corp_data_dir is not None
        return self.corp_data_dir / "LARP-Corporation-Brain"

    @property
    def corp_training_env_dir(self) -> Path:
        assert self.corp_data_dir is not None
        return self.corp_data_dir / "training_env"
