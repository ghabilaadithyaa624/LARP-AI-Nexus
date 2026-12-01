"""Security, secrets vault, sandbox containment, least-privilege policy, and audit logging."""
from __future__ import annotations

from backend.security.audit import append_audit, emit_event, list_audit_entries, list_events, verify_audit_chain
from backend.security.policy import (
    AGENT_PERMISSIONS,
    FOUNDER_ONLY_PERMISSIONS,
    ApprovalEngine,
    LeastPrivilegePolicy,
    redact_secrets,
    sanitize_untrusted_text,
    scan_sensitive_content,
    validate_corp_target_protection,
)
from backend.security.sandbox import (
    PolicyDeniedError,
    SandboxResult,
    ensure_isolated_workspace,
    resolve_jailed_path,
    run_sandboxed_python,
    sandbox_python_command,
    scrubbed_env,
)
from backend.security.vault import MemoryVault, SystemVault, Vault, VaultUnavailable

__all__ = [
    "AGENT_PERMISSIONS",
    "FOUNDER_ONLY_PERMISSIONS",
    "ApprovalEngine",
    "LeastPrivilegePolicy",
    "MemoryVault",
    "PolicyDeniedError",
    "SandboxResult",
    "SystemVault",
    "Vault",
    "VaultUnavailable",
    "append_audit",
    "emit_event",
    "ensure_isolated_workspace",
    "list_audit_entries",
    "list_events",
    "redact_secrets",
    "resolve_jailed_path",
    "run_sandboxed_python",
    "sandbox_python_command",
    "sanitize_untrusted_text",
    "scan_sensitive_content",
    "scrubbed_env",
    "validate_corp_target_protection",
    "verify_audit_chain",
]
