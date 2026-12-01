"""Persistent Nexus specialist agent registry (exact 5 organizational identities)."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from backend.core.database import NexusDatabase

CANONICAL_AGENT_IDS: tuple[str, ...] = (
    "agent_athena",
    "agent_prometheus",
    "agent_hephaestus",
    "agent_argus",
    "agent_mnemos",
)

VALID_OPERATIONAL_STATES: frozenset[str] = frozenset(
    {
        "IDLE",
        "ASSIGNED",
        "WAITING_COMPUTE",
        "REASONING",
        "AWAITING_TOOL",
        "EXECUTING",
        "REVIEWING",
        "ACTIVE",
        "WORKING",
        "COOLDOWN",
        "PAUSED",
        "SUSPENDED",
        "FAULTED",
    }
)

NEXUS_AGENT_SPECS: tuple[dict[str, Any], ...] = (
    {
        "id": "agent_athena",
        "callsign": "ATHENA",
        "title": "Chief Intelligence Architect",
        "authority": (
            "Research coordination, strategic intelligence decisions, "
            "disagreement resolution, founder escalation"
        ),
        "responsibilities": [
            "Coordinate multi-agent research DAGs across Nexus specialists",
            "Resolve evidence-backed disagreements raised by ARGUS or PROMETHEUS",
            "Synthesize strategic intelligence decisions with cited alternatives",
            "Escalate high-impact changes and training/patch packages to Founder approval",
        ],
        "charter": (
            "Organizational identity (not a dedicated resident model). Requires stronger "
            "reasoning qualification and verified non-experimental models."
        ),
        "tier": "4",
        "allowed_permissions": [
            "mission.orchestrate",
            "council.decide",
            "council.resolve_disagreement",
            "approval.request",
            "bridge.read_corp",
            "brain.read",
            "arena.read",
        ],
        "default_role_profile": "advanced_reasoning",
        "requires_strong_reasoning": True,
        "allow_experimental_model": False,
    },
    {
        "id": "agent_prometheus",
        "callsign": "PROMETHEUS",
        "title": "Chief AI Research Scientist",
        "authority": (
            "ML research, generalization & fine-tuning failure analysis, "
            "controlled experiments, evaluation design"
        ),
        "responsibilities": [
            "Diagnose model generalization failures, truncation loops, and post-SFT regressions",
            "Design controlled baseline-vs-candidate ML experiments in isolated sandboxes",
            "Analyze Arena capability gaps and specify QLoRA/SFT dataset curation criteria",
            "Design contamination-resistant evaluation tasks and comparative ablations",
        ],
        "charter": (
            "Organizational identity (not a dedicated resident model). Grounded in measured "
            "Arena evidence, controlled experiments, and non-experimental reasoning models."
        ),
        "tier": "4",
        "allowed_permissions": [
            "research.experiment",
            "arena.run",
            "training.analyze_gaps",
            "training.plan_job",
            "bridge.read_corp",
            "brain.read",
            "brain.write_candidate",
        ],
        "default_role_profile": "research_analysis",
        "requires_strong_reasoning": True,
        "allow_experimental_model": False,
    },
    {
        "id": "agent_hephaestus",
        "callsign": "HEPHAESTUS",
        "title": "Principal Systems Improvement Engineer",
        "authority": (
            "Isolated code repair, routing/truncation diagnostics, "
            "skill development, testable worktree patches + rollback"
        ),
        "responsibilities": [
            "Reproduce failures inside isolated sandbox workspaces without touching live Corporation",
            "Author testable engineering skills with explicit input/output contracts",
            "Diagnose model routing, placement, and context-truncation defects",
            "Draft worktree improvement patches with verified rollback instructions",
        ],
        "charter": (
            "Organizational identity (not a dedicated resident model). Operates strictly inside "
            "isolated Nexus worktrees/sandboxes with independent ARGUS verification."
        ),
        "tier": "3",
        "allowed_permissions": [
            "sandbox.execute",
            "proposal.draft",
            "skill.author",
            "worktree.patch_isolated",
            "failure.reproduce",
            "brain.read",
        ],
        "default_role_profile": "coding_specialist",
        "requires_strong_reasoning": False,
        "allow_experimental_model": True,
    },
    {
        "id": "agent_argus",
        "callsign": "ARGUS",
        "title": "Independent Intelligence Auditor",
        "authority": (
            "Independent audit, anti-contamination/leakage detection, "
            "deterministic regression tests, security/permission audit, rejection authority"
        ),
        "responsibilities": [
            "Audit benchmark suites and fine-tuned models for contamination or template leakage",
            "Run deterministic sandbox verification on proposals, skills, and experiment claims",
            "Audit agent permissions, secret redaction, and Corporation read-only boundaries",
            "Exercise independent rejection authority and file structured agent disagreements",
        ],
        "charter": (
            "Organizational identity (not a dedicated resident model). Strictly barred from "
            "experimental models; provides independent adversarial verification."
        ),
        "tier": "4",
        "allowed_permissions": [
            "audit.verify",
            "sandbox.execute_readonly",
            "arena.audit_contamination",
            "proposal.verify",
            "skill.verify",
            "disagreement.raise",
            "brain.read",
        ],
        "default_role_profile": "independent_auditing",
        "requires_strong_reasoning": True,
        "allow_experimental_model": False,
    },
    {
        "id": "agent_mnemos",
        "callsign": "MNEMOS",
        "title": "Chief Knowledge and Learning Engineer",
        "authority": (
            "Obsidian LARP-Nexus-Brain indexing, provenance/citation management, "
            "deduplication/contradiction detection, dataset curation"
        ),
        "responsibilities": [
            "Maintain LARP-Nexus-Brain Obsidian knowledge graph and lifecycle transitions",
            "Index Corporation Brain notes strictly read-only with provenance citations",
            "Detect duplicate or contradicting lessons across experiments and investigations",
            "Curate PII-scrubbed, validated training datasets from verified knowledge",
        ],
        "charter": (
            "Organizational identity (not a dedicated resident model). Enforces provenance, "
            "non-duplication, and strict separation between knowledge notes and model weights."
        ),
        "tier": "2",
        "allowed_permissions": [
            "brain.read",
            "brain.write",
            "brain.index_corp_readonly",
            "dataset.curate",
            "dataset.pii_scan",
            "bridge.read_corp",
        ],
        "default_role_profile": "admin_lightweight",
        "requires_strong_reasoning": False,
        "allow_experimental_model": False,
    },
)

AGENT_SPEC_BY_ID: dict[str, dict[str, Any]] = {spec["id"]: spec for spec in NEXUS_AGENT_SPECS}

_CANONICAL_ORDER_CASE = (
    "CASE id "
    "WHEN 'agent_athena' THEN 1 "
    "WHEN 'agent_prometheus' THEN 2 "
    "WHEN 'agent_argus' THEN 3 "
    "WHEN 'agent_hephaestus' THEN 4 "
    "WHEN 'agent_mnemos' THEN 5 "
    "ELSE 99 END"
)


def _row_to_agent_dict(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    responsibilities = json.loads(item.pop("responsibilities_json", "[]") or "[]")
    allowed_permissions = json.loads(item.pop("allowed_permissions_json", "[]") or "[]")
    spec = AGENT_SPEC_BY_ID.get(item["id"], {})
    item["responsibilities"] = responsibilities
    item["allowed_permissions"] = allowed_permissions
    item["default_role_profile"] = spec.get("default_role_profile", "admin_lightweight")
    item["requires_strong_reasoning"] = bool(spec.get("requires_strong_reasoning", False))
    item["allow_experimental_model"] = bool(spec.get("allow_experimental_model", False))
    item["organizational_identity_only"] = True
    return item


def ensure_nexus_agents(db: NexusDatabase) -> list[dict[str, Any]]:
    """Seed and enforce the exact 5 persistent Nexus organizational agents idempotently."""
    placeholders = ",".join("?" for _ in CANONICAL_AGENT_IDS)
    with db.connect() as conn:
        # Enforce exact 5 persistent agents by removing any non-canonical rows.
        conn.execute(
            f"DELETE FROM nexus_agents WHERE id NOT IN ({placeholders})",
            CANONICAL_AGENT_IDS,
        )
        for spec in NEXUS_AGENT_SPECS:
            conn.execute(
                """INSERT INTO nexus_agents(
                    id, callsign, title, authority, responsibilities_json,
                    charter, tier, allowed_permissions_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    callsign = excluded.callsign,
                    title = excluded.title,
                    authority = excluded.authority,
                    responsibilities_json = excluded.responsibilities_json,
                    charter = excluded.charter,
                    tier = excluded.tier,
                    allowed_permissions_json = excluded.allowed_permissions_json,
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')""",
                (
                    spec["id"],
                    spec["callsign"],
                    spec["title"],
                    spec["authority"],
                    json.dumps(spec["responsibilities"]),
                    spec["charter"],
                    spec["tier"],
                    json.dumps(spec["allowed_permissions"]),
                ),
            )
    return list_agents(db)


def list_agents(db: NexusDatabase) -> list[dict[str, Any]]:
    """Return the persistent Nexus agents ordered canonically."""
    placeholders = ",".join("?" for _ in CANONICAL_AGENT_IDS)
    with db.connect() as conn:
        rows = conn.execute(
            f"""SELECT id, callsign, title, authority, responsibilities_json, charter,
                       tier, allowed_permissions_json, operational_state,
                       current_node_id, assigned_model_id, tasks_completed,
                       tasks_failed, updated_at
                FROM nexus_agents
                WHERE id IN ({placeholders})
                ORDER BY {_CANONICAL_ORDER_CASE}""",
            CANONICAL_AGENT_IDS,
        ).fetchall()
    return [_row_to_agent_dict(row) for row in rows]


def get_agent(db: NexusDatabase, agent_id: str) -> dict[str, Any]:
    """Fetch a single persistent Nexus agent by ID."""
    if agent_id not in AGENT_SPEC_BY_ID:
        raise ValueError(f"Unknown Nexus agent '{agent_id}'. Expected one of {CANONICAL_AGENT_IDS}.")
    with db.connect() as conn:
        row = conn.execute(
            """SELECT id, callsign, title, authority, responsibilities_json, charter,
                      tier, allowed_permissions_json, operational_state,
                      current_node_id, assigned_model_id, tasks_completed,
                      tasks_failed, updated_at
               FROM nexus_agents WHERE id = ?""",
            (agent_id,),
        ).fetchone()
    if row is None:
        ensure_nexus_agents(db)
        with db.connect() as conn:
            row = conn.execute(
                """SELECT id, callsign, title, authority, responsibilities_json, charter,
                          tier, allowed_permissions_json, operational_state,
                          current_node_id, assigned_model_id, tasks_completed,
                          tasks_failed, updated_at
                   FROM nexus_agents WHERE id = ?""",
                (agent_id,),
            ).fetchone()
    assert row is not None
    return _row_to_agent_dict(row)


def set_agent_state(
    db: NexusDatabase,
    agent_id: str,
    state: str,
    current_node_id: str | None = None,
    assigned_model_id: str | None = None,
    *,
    increment_completed: bool = False,
    increment_failed: bool = False,
) -> None:
    """Update the operational state, active node/model assignment, and counters of a Nexus agent."""
    if agent_id not in AGENT_SPEC_BY_ID:
        raise ValueError(f"Unknown Nexus agent '{agent_id}'. Expected one of {CANONICAL_AGENT_IDS}.")
    normalized_state = str(state).strip().upper()
    if normalized_state not in VALID_OPERATIONAL_STATES:
        raise ValueError(
            f"Invalid operational_state '{state}'. Must be one of {sorted(VALID_OPERATIONAL_STATES)}."
        )
    ensure_nexus_agents(db)
    completed_delta = 1 if increment_completed else 0
    failed_delta = 1 if increment_failed else 0
    with db.connect() as conn:
        conn.execute(
            """UPDATE nexus_agents
               SET operational_state = ?,
                   current_node_id = ?,
                   assigned_model_id = ?,
                   tasks_completed = tasks_completed + ?,
                   tasks_failed = tasks_failed + ?,
                   updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
               WHERE id = ?""",
            (
                normalized_state,
                current_node_id,
                assigned_model_id,
                completed_delta,
                failed_delta,
                agent_id,
            ),
        )
