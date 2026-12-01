"""OS credential vault and isolated in-memory vault for LARP AI NEXUS."""
from __future__ import annotations

from typing import Protocol

import keyring
from keyring.errors import KeyringError, PasswordDeleteError


class VaultUnavailable(Exception):
    """Raised when the underlying OS credential store cannot be accessed."""


class Vault(Protocol):
    """Secret storage protocol for API keys and local tokens."""

    def read(self, provider: str) -> str | None: ...
    def write(self, provider: str, value: str) -> None: ...
    def delete(self, provider: str) -> None: ...


class SystemVault:
    """Windows Credential Manager backed secret storage scoped strictly to LARP AI Nexus."""

    SERVICE = "LARP AI Nexus"

    def read(self, provider: str) -> str | None:
        try:
            return keyring.get_password(self.SERVICE, provider)
        except (KeyringError, OSError, RuntimeError, ImportError) as exc:
            raise VaultUnavailable(f"Credential store unavailable for read({provider})") from exc

    def write(self, provider: str, value: str) -> None:
        try:
            keyring.set_password(self.SERVICE, provider, value)
        except (KeyringError, OSError, RuntimeError, ImportError) as exc:
            raise VaultUnavailable(f"Credential store unavailable for write({provider})") from exc

    def delete(self, provider: str) -> None:
        try:
            keyring.delete_password(self.SERVICE, provider)
        except PasswordDeleteError:
            if self.read(provider):
                raise VaultUnavailable(f"Credential store failed to delete({provider})") from None
        except (KeyringError, OSError, RuntimeError, ImportError) as exc:
            raise VaultUnavailable(f"Credential store unavailable for delete({provider})") from exc


class MemoryVault:
    """Thread-safe in-memory Vault implementation for isolated tests and ephemeral runs."""

    def __init__(self, initial: dict[str, str] | None = None) -> None:
        self._store: dict[str, str] = dict(initial or {})

    def read(self, provider: str) -> str | None:
        return self._store.get(provider)

    def write(self, provider: str, value: str) -> None:
        self._store[provider] = value

    def delete(self, provider: str) -> None:
        self._store.pop(provider, None)
