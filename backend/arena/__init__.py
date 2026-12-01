"""Model Arena frozen 13-capability suites and sandboxed evaluation engine."""
from backend.arena.evaluator import ModelArena
from backend.arena.suites import (
    CAPABILITIES_13,
    FROZEN_ARENA_TASKS,
    FROZEN_SUITE_SHA256,
    NEXUS_ARENA_V1_ID,
    NEXUS_ARENA_V1_VERSION,
    compute_suite_sha256,
    ensure_arena_suites,
    get_frozen_suite,
    sandbox_python_command,
    verify_task_output,
)

__all__ = [
    "CAPABILITIES_13",
    "FROZEN_ARENA_TASKS",
    "FROZEN_SUITE_SHA256",
    "ModelArena",
    "NEXUS_ARENA_V1_ID",
    "NEXUS_ARENA_V1_VERSION",
    "compute_suite_sha256",
    "ensure_arena_suites",
    "get_frozen_suite",
    "sandbox_python_command",
    "verify_task_output",
]
