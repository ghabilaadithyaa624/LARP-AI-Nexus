"""Evidence- and capability-based intelligence router with failed-strategy avoidance."""
from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass, field
from typing import Any

from backend.core.database import NexusDatabase
from backend.inference.governor import SharedComputeGovernor

ROLE_PROFILES: tuple[str, ...] = (
    "admin_lightweight",
    "coding_specialist",
    "advanced_reasoning",
    "research_analysis",
    "independent_auditing",
    "embedding_retrieval",
)

_ROLE_ALIASES: dict[str, str] = {
    "admin": "admin_lightweight",
    "administrative": "admin_lightweight",
    "admin_lightweight": "admin_lightweight",
    "documentation": "admin_lightweight",
    "knowledge_curator": "admin_lightweight",
    "coding": "coding_specialist",
    "coding_specialist": "coding_specialist",
    "software_engineering": "coding_specialist",
    "code_generation": "coding_specialist",
    "code_repair": "coding_specialist",
    "systems_engineer": "coding_specialist",
    "reasoning": "advanced_reasoning",
    "advanced_reasoning": "advanced_reasoning",
    "strategic": "advanced_reasoning",
    "strategic_architect": "advanced_reasoning",
    "general_reasoning": "advanced_reasoning",
    "research": "research_analysis",
    "research_analysis": "research_analysis",
    "research_scientist": "research_analysis",
    "planning": "research_analysis",
    "auditing": "independent_auditing",
    "independent_auditing": "independent_auditing",
    "independent_auditor": "independent_auditing",
    "review": "independent_auditing",
    "audit": "independent_auditing",
    "embedding": "embedding_retrieval",
    "embedding_retrieval": "embedding_retrieval",
    "retrieval": "embedding_retrieval",
}

_EXPERIMENTAL_BLOCKED_ROLES: frozenset[str] = frozenset(
    {"advanced_reasoning", "research_analysis", "independent_auditing"}
)
_EXPERIMENTAL_BLOCKED_AGENTS: frozenset[str] = frozenset(
    {"agent_athena", "agent_argus"}
)

_CORP_ROLE_SPECS: tuple[dict[str, Any], ...] = (
    {
        "corp_role": "emp_ceo",
        "title": "Chief Executive Officer",
        "nexus_role_profile": "advanced_reasoning",
        "prefer_reasoning": True,
        "min_context": 4096,
    },
    {
        "corp_role": "emp_cto",
        "title": "Chief Technology Officer",
        "nexus_role_profile": "advanced_reasoning",
        "prefer_reasoning": True,
        "min_context": 4096,
    },
    {
        "corp_role": "emp_pm",
        "title": "Product / Project Manager",
        "nexus_role_profile": "research_analysis",
        "prefer_reasoning": False,
        "min_context": 4096,
    },
    {
        "corp_role": "emp_swe",
        "title": "Software Engineer",
        "nexus_role_profile": "coding_specialist",
        "prefer_reasoning": False,
        "min_context": 4096,
    },
    {
        "corp_role": "emp_qa",
        "title": "Quality Assurance Engineer",
        "nexus_role_profile": "independent_auditing",
        "prefer_reasoning": True,
        "min_context": 4096,
    },
    {
        "corp_role": "emp_km",
        "title": "Knowledge Manager",
        "nexus_role_profile": "admin_lightweight",
        "prefer_reasoning": False,
        "min_context": 2048,
    },
    {
        "corp_role": "emp_rd_director",
        "title": "R&D Director",
        "nexus_role_profile": "research_analysis",
        "prefer_reasoning": True,
        "min_context": 4096,
    },
)


class RoutingError(RuntimeError):
    """Raised when no safe, hardware-admissible, non-blocked model satisfies a routing request."""


@dataclass(frozen=True)
class ModelChoice:
    model_id: str
    model_name: str
    role_profile: str
    score: float
    selection_basis: str
    reason: str
    supervisor_model_id: str | None = None
    supervisor_model_name: str | None = None
    escalation_candidates: list[str] = field(default_factory=list)
    blocked_models: list[str] = field(default_factory=list)


def _normalize_role_profile(role_or_profile: str) -> str:
    key = (role_or_profile or "").strip().lower()
    if key in _ROLE_ALIASES:
        return _ROLE_ALIASES[key]
    raise ValueError(
        f"Unknown role profile '{role_or_profile}'. Expected one of {ROLE_PROFILES}."
    )


def _parse_param_billions(raw: str) -> float:
    text = (raw or "").strip().upper()
    if not text:
        return 0.0
    try:
        if text.endswith("B"):
            return float(text[:-1])
        if text.endswith("M"):
            return float(text[:-1]) / 1000.0
    except ValueError:
        return 0.0
    return 0.0


def _row_to_model_dict(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["capabilities"] = json.loads(item.pop("capabilities_json", "[]") or "[]")
    item["is_embedding"] = bool(item.get("is_embedding"))
    item["is_vision"] = bool(item.get("is_vision"))
    item["is_thinking"] = bool(item.get("is_thinking"))
    item["is_experimental"] = bool(item.get("is_experimental"))
    item["commercial_authorized"] = bool(item.get("commercial_authorized"))
    item["available"] = bool(item.get("available"))
    return item


class IntelligenceRouter:
    """Routes tasks to verified local models based on Arena evidence, hardware fit, and failure history."""

    def __init__(self, db: NexusDatabase, governor: SharedComputeGovernor) -> None:
        self.db = db
        self.governor = governor

    def _ensure_default_policies(self, conn: sqlite3.Connection) -> None:
        defaults = {
            "admin_lightweight": (2048, 0),
            "coding_specialist": (4096, 0),
            "advanced_reasoning": (4096, 0),
            "research_analysis": (4096, 0),
            "independent_auditing": (4096, 0),
            "embedding_retrieval": (2048, 0),
        }
        for profile, (min_ctx, allow_exp) in defaults.items():
            conn.execute(
                """INSERT OR IGNORE INTO routing_policies(
                    id, role_profile, preferred_model_name, supervisor_model_name,
                    min_context, allow_experimental
                ) VALUES (?, ?, '', '', ?, ?)""",
                (f"policy_{profile}", profile, min_ctx, allow_exp),
            )

    def list_models(self, *, available_only: bool = False) -> list[dict[str, Any]]:
        """List registered models ordered by availability and measured composite score."""
        query = "SELECT * FROM model_registry"
        if available_only:
            query += " WHERE available = 1"
        query += " ORDER BY available DESC, arena_composite_score DESC, model_name ASC"
        with self.db.connect() as conn:
            rows = conn.execute(query).fetchall()
        return [_row_to_model_dict(row) for row in rows]

    def sync_models(self, discovered: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Upsert discovered Ollama models into model_registry while preserving Arena scores."""
        with self.db.connect() as conn:
            self._ensure_default_policies(conn)
            conn.execute("UPDATE model_registry SET available = 0 WHERE provider = 'ollama'")

            for item in discovered:
                model_name = str(item.get("model_name") or "").strip()
                if not model_name:
                    continue
                provider = str(item.get("provider") or "ollama").strip() or "ollama"
                model_id = f"{provider}:{model_name}"
                caps = [str(c) for c in (item.get("capabilities") or []) if isinstance(c, str)]
                is_emb = 1 if (item.get("is_embedding") or "embedding" in caps) else 0
                is_vis = 1 if (item.get("is_vision") or "vision" in caps) else 0
                is_thk = 1 if (item.get("is_thinking") or "thinking" in caps) else 0
                is_exp = 1 if (item.get("is_experimental") or "larp-engineer" in model_name.lower()) else 0
                if item.get("is_experimental") is False and "larp-engineer" in model_name.lower():
                    is_exp = 0
                comm_auth = 1 if item.get("commercial_authorized") else 0

                conn.execute(
                    """INSERT INTO model_registry(
                        id, provider, model_name, family, parameter_size, quantization,
                        disk_bytes, max_context_tokens, is_embedding, is_vision,
                        is_thinking, is_experimental, license_name, license_class,
                        commercial_authorized, available, capabilities_json,
                        last_discovered_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                    ON CONFLICT(provider, model_name) DO UPDATE SET
                        family = excluded.family,
                        parameter_size = excluded.parameter_size,
                        quantization = excluded.quantization,
                        disk_bytes = excluded.disk_bytes,
                        max_context_tokens = excluded.max_context_tokens,
                        is_embedding = excluded.is_embedding,
                        is_vision = excluded.is_vision,
                        is_thinking = excluded.is_thinking,
                        is_experimental = CASE
                            WHEN excluded.is_experimental = 0 THEN 0
                            ELSE model_registry.is_experimental
                        END,
                        license_name = excluded.license_name,
                        license_class = excluded.license_class,
                        commercial_authorized = CASE
                            WHEN model_registry.commercial_authorized = 1 THEN 1
                            ELSE excluded.commercial_authorized
                        END,
                        available = 1,
                        capabilities_json = excluded.capabilities_json,
                        last_discovered_at = excluded.last_discovered_at""",
                    (
                        model_id,
                        provider,
                        model_name,
                        str(item.get("family") or ""),
                        str(item.get("parameter_size") or ""),
                        str(item.get("quantization") or ""),
                        int(item.get("disk_bytes") or 0),
                        int(item.get("max_context_tokens") or 4096),
                        is_emb,
                        is_vis,
                        is_thk,
                        is_exp,
                        str(item.get("license_name") or "UNKNOWN"),
                        str(item.get("license_class") or "UNKNOWN"),
                        comm_auth,
                        json.dumps(caps),
                    ),
                )
        return self.list_models()

    def _has_measured_scores(self, model: dict[str, Any]) -> bool:
        return any(
            float(model.get(col) or 0.0) > 0.0
            for col in (
                "arena_composite_score",
                "reasoning_score",
                "coding_score",
                "auditing_score",
                "planning_score",
                "admin_score",
            )
        )

    def _score_candidate(
        self,
        model: dict[str, Any],
        role_profile: str,
        *,
        prefer_reasoning: bool,
        preferred_model_name: str,
        prior_attempt_count: int,
        placement_mode: str,
    ) -> tuple[float, str]:
        if role_profile == "embedding_retrieval":
            base = 60.0 if model["is_embedding"] else 0.0
            if model["commercial_authorized"]:
                base += 10.0
            if preferred_model_name and model["model_name"] == preferred_model_name:
                base += 8.0
            return round(base, 3), "embedding_capability"

        measured = self._has_measured_scores(model)
        composite = float(model.get("arena_composite_score") or 0.0)
        reasoning = float(model.get("reasoning_score") or 0.0)
        coding = float(model.get("coding_score") or 0.0)
        auditing = float(model.get("auditing_score") or 0.0)
        planning = float(model.get("planning_score") or 0.0)
        admin = float(model.get("admin_score") or 0.0)
        tps = float(model.get("avg_tokens_per_sec") or 0.0)
        fail_rate = float(model.get("failure_rate") or 0.0)
        caps = model.get("capabilities") or []

        speed_bonus = min(15.0, tps / 4.0) if tps > 0 else 0.0
        reliability_bonus = max(0.0, 10.0 * (1.0 - min(1.0, fail_rate)))
        param_b = _parse_param_billions(str(model.get("parameter_size") or ""))

        if measured:
            if role_profile == "admin_lightweight":
                score = (
                    0.45 * admin
                    + 0.25 * composite
                    + 0.15 * planning
                    + speed_bonus
                    + 0.5 * reliability_bonus
                )
            elif role_profile == "coding_specialist":
                score = (
                    12.0
                    + 0.45 * coding
                    + 0.25 * composite
                    + 0.15 * reasoning
                    + 0.15 * auditing
                    + reliability_bonus
                )
            elif role_profile == "advanced_reasoning":
                score = (
                    12.0
                    + 0.45 * reasoning
                    + 0.25 * planning
                    + 0.20 * composite
                    + 0.10 * auditing
                    + reliability_bonus
                )
            elif role_profile == "research_analysis":
                score = (
                    12.0
                    + 0.40 * reasoning
                    + 0.25 * planning
                    + 0.20 * auditing
                    + 0.15 * composite
                    + reliability_bonus
                )
            else:  # independent_auditing
                score = (
                    12.0
                    + 0.45 * auditing
                    + 0.25 * reasoning
                    + 0.20 * composite
                    + 0.10 * coding
                    + reliability_bonus
                )
            basis = "arena_measured"
        else:
            # Unbenchmarked model receives capability-based prior strictly below verified Arena models.
            score = 10.0
            if model["is_thinking"]:
                score += 3.0 if role_profile in {"advanced_reasoning", "research_analysis", "independent_auditing"} else 1.0
            if "tools" in caps:
                score += 2.0
            if int(model.get("max_context_tokens") or 0) >= 8192:
                score += 2.0
            if model["commercial_authorized"]:
                score += 2.0
            if placement_mode == "FULL_GPU":
                score += 2.0
                if param_b >= 1.5:
                    score += min(4.0, param_b * 0.8)
            basis = "unmeasured_capability_prior"

        if (
            0.0 < param_b < 1.5
            and role_profile in {"advanced_reasoning", "research_analysis", "independent_auditing", "coding_specialist"}
        ):
            score -= 25.0

        if prefer_reasoning:
            score += 0.20 * reasoning + (5.0 if model["is_thinking"] else 0.0)

        if not model["commercial_authorized"]:
            score -= 6.0

        score -= fail_rate * 25.0
        if prior_attempt_count == 1:
            score -= 35.0

        if preferred_model_name and model["model_name"] == preferred_model_name:
            score += 8.0
            if basis != "arena_measured":
                basis = "policy_preferred"

        return round(score, 3), basis

    def _select_supervisor(
        self,
        *,
        selected: dict[str, Any],
        candidates: list[dict[str, Any]],
        policy_supervisor_name: str,
        blocked_ids: set[str],
    ) -> tuple[str | None, str | None]:
        non_exp = [
            m
            for m in candidates
            if not m["is_experimental"]
            and not m["is_embedding"]
            and m["id"] not in blocked_ids
        ]
        if not non_exp:
            return None, None

        if policy_supervisor_name:
            for m in non_exp:
                if m["model_name"] == policy_supervisor_name and m["id"] != selected["id"]:
                    return m["id"], m["model_name"]

        # Prefer a verified independent auditor/reasoner distinct from an experimental or smaller worker.
        other = [m for m in non_exp if m["id"] != selected["id"]]
        pool = other if other else non_exp
        ranked = sorted(
            pool,
            key=lambda m: (
                float(m.get("auditing_score") or 0.0) * 0.45
                + float(m.get("reasoning_score") or 0.0) * 0.35
                + float(m.get("arena_composite_score") or 0.0) * 0.20,
                1 if m["is_thinking"] else 0,
                int(m.get("max_context_tokens") or 0),
            ),
            reverse=True,
        )
        top = ranked[0]
        return top["id"], top["model_name"]

    def select_model(
        self,
        role_or_profile: str,
        *,
        agent_id: str | None = None,
        task_signature: str = "",
        min_context: int = 2048,
        prefer_reasoning: bool = False,
    ) -> ModelChoice:
        """Select the best safe, non-blocked, hardware-admissible model for a role profile."""
        role_profile = _normalize_role_profile(role_or_profile)
        with self.db.connect() as conn:
            self._ensure_default_policies(conn)
            model_rows = conn.execute(
                "SELECT * FROM model_registry WHERE available = 1"
            ).fetchall()
            policy_row = conn.execute(
                "SELECT * FROM routing_policies WHERE role_profile = ?",
                (role_profile,),
            ).fetchone()
            fail_rows = (
                conn.execute(
                    """SELECT model_id, attempt_count, blocked_until_strategy_change
                       FROM failed_strategy_history
                       WHERE task_signature = ?""",
                    (task_signature,),
                ).fetchall()
                if task_signature
                else []
            )
            settings = self.db.settings()

        all_models = [_row_to_model_dict(r) for r in model_rows]
        if not all_models:
            raise RoutingError("No available local models found in model_registry.")

        policy = dict(policy_row) if policy_row else {}
        effective_min_ctx = max(int(min_context or 0), int(policy.get("min_context") or 0))
        allow_exp_flag = bool(policy.get("allow_experimental")) or bool(
            settings.get("allow_experimental_models")
        )
        preferred_model_name = str(policy.get("preferred_model_name") or "").strip()
        policy_supervisor_name = str(policy.get("supervisor_model_name") or "").strip()

        attempt_map: dict[str, int] = {}
        blocked_ids: set[str] = set()
        for row in fail_rows:
            mid = str(row["model_id"])
            attempts = int(row["attempt_count"] or 0)
            attempt_map[mid] = max(attempt_map.get(mid, 0), attempts)
            if int(row["blocked_until_strategy_change"] or 0) == 1 or attempts >= 2:
                blocked_ids.add(mid)

        exp_disallowed = (
            role_profile in _EXPERIMENTAL_BLOCKED_ROLES
            or (agent_id or "") in _EXPERIMENTAL_BLOCKED_AGENTS
        )

        # Split embedding vs generative first.
        if role_profile == "embedding_retrieval":
            type_pool = [m for m in all_models if m["is_embedding"]]
            if not type_pool:
                raise RoutingError("No available embedding model found for embedding_retrieval.")
        else:
            type_pool = [m for m in all_models if not m["is_embedding"]]
            if not type_pool:
                raise RoutingError("No available generative models found in model_registry.")

        # Apply failed strategy avoidance.
        non_blocked = [m for m in type_pool if m["id"] not in blocked_ids]
        if not non_blocked:
            raise RoutingError(
                f"All available models for '{role_profile}' are blocked for task_signature '{task_signature}'."
            )

        # Apply experimental guard.
        if exp_disallowed:
            eligible = [m for m in non_blocked if not m["is_experimental"]]
            if not eligible:
                raise RoutingError(
                    f"Experimental models are prohibited for role '{role_profile}' / agent '{agent_id or 'any'}', and no non-experimental model is available."
                )
        elif not allow_exp_flag:
            non_exp = [m for m in non_blocked if not m["is_experimental"]]
            eligible = non_exp if non_exp else non_blocked
        else:
            eligible = non_blocked

        # Avoid pure vision-only models for text/code/audit roles unless nothing else exists.
        if role_profile != "embedding_retrieval":
            non_vision = [
                m
                for m in eligible
                if not (
                    m["is_vision"]
                    and "tools" not in m["capabilities"]
                    and not m["is_thinking"]
                )
            ]
            if non_vision:
                eligible = non_vision

        # Context length filter (soft fallback only if none satisfy).
        ctx_filtered = [m for m in eligible if int(m.get("max_context_tokens") or 0) >= effective_min_ctx]
        if ctx_filtered:
            eligible = ctx_filtered

        # Hardware fit gate for generative models.
        scored_candidates: list[tuple[float, str, dict[str, Any], str]] = []
        hw_rejections: list[str] = []
        for model in eligible:
            if role_profile == "embedding_retrieval":
                placement_mode = "CPU_FORCED"
            else:
                fit = self.governor.forecast_fit(
                    model_name=model["model_name"],
                    disk_bytes=int(model.get("disk_bytes") or 0),
                    target_ctx=max(2048, effective_min_ctx),
                    settings=settings,
                )
                if not fit["admissible"]:
                    hw_rejections.append(f"{model['model_name']}: {fit['reason']}")
                    continue
                placement_mode = str(fit["placement_mode"])

            score, basis = self._score_candidate(
                model,
                role_profile,
                prefer_reasoning=prefer_reasoning,
                preferred_model_name=preferred_model_name,
                prior_attempt_count=attempt_map.get(model["id"], 0),
                placement_mode=placement_mode,
            )
            scored_candidates.append((score, basis, model, placement_mode))

        if not scored_candidates:
            raise RoutingError(
                f"No hardware-admissible model for '{role_profile}'. Rejections: {'; '.join(hw_rejections)}"
            )

        scored_candidates.sort(
            key=lambda item: (
                item[0],
                float(item[2].get("arena_composite_score") or 0.0),
                1 if item[2]["commercial_authorized"] else 0,
                int(item[2].get("max_context_tokens") or 0),
            ),
            reverse=True,
        )
        top_score, top_basis, winner, placement_mode = scored_candidates[0]
        sup_id, sup_name = self._select_supervisor(
            selected=winner,
            candidates=all_models,
            policy_supervisor_name=policy_supervisor_name,
            blocked_ids=blocked_ids,
        )
        escalation = [item[2]["id"] for item in scored_candidates[1:4]]

        reason = (
            f"Selected {winner['model_name']} for {role_profile} via {top_basis} "
            f"(score={top_score}, placement={placement_mode}, ctx={winner['max_context_tokens']})"
        )
        if winner["is_experimental"] and sup_name:
            reason += f"; supervised by {sup_name}"

        return ModelChoice(
            model_id=winner["id"],
            model_name=winner["model_name"],
            role_profile=role_profile,
            score=top_score,
            selection_basis=top_basis,
            reason=reason,
            supervisor_model_id=sup_id,
            supervisor_model_name=sup_name,
            escalation_candidates=escalation,
            blocked_models=sorted(blocked_ids),
        )

    def record_strategy_outcome(
        self,
        task_signature: str,
        model_id: str,
        success: bool,
        failure_class: str = "",
        error_excerpt: str = "",
        *,
        block_immediately: bool = False,
    ) -> None:
        """Record execution outcome and block repeated failing (task_signature, model_id) pairs."""
        sig = (task_signature or "").strip()
        raw_mid = (model_id or "").strip()
        if not sig or not raw_mid:
            return

        with self.db.connect() as conn:
            resolved = conn.execute(
                "SELECT id FROM model_registry WHERE id = ? OR model_name = ? LIMIT 1",
                (raw_mid, raw_mid),
            ).fetchone()
            mid = str(resolved["id"]) if resolved else raw_mid

            existing = conn.execute(
                """SELECT id, attempt_count
                   FROM failed_strategy_history
                   WHERE task_signature = ? AND model_id = ?
                   ORDER BY created_at DESC LIMIT 1""",
                (sig, mid),
            ).fetchone()

            if success:
                if existing is not None:
                    conn.execute(
                        """UPDATE failed_strategy_history
                           SET blocked_until_strategy_change = 0
                           WHERE task_signature = ? AND model_id = ?""",
                        (sig, mid),
                    )
                return

            severe = block_immediately or (failure_class or "").strip().upper() in {
                "CONTAMINATION",
                "POLICY_VIOLATION",
                "UNSAFE_RESOURCE",
            }
            if existing is not None:
                next_attempts = int(existing["attempt_count"] or 1) + 1
                conn.execute(
                    """UPDATE failed_strategy_history
                       SET attempt_count = ?,
                           failure_class = ?,
                           error_excerpt = ?,
                           blocked_until_strategy_change = 1
                       WHERE id = ?""",
                    (
                        next_attempts,
                        failure_class[:80],
                        (error_excerpt or "")[:400],
                        existing["id"],
                    ),
                )
            else:
                conn.execute(
                    """INSERT INTO failed_strategy_history(
                        id, task_signature, model_id, failure_class,
                        error_excerpt, attempt_count, blocked_until_strategy_change
                    ) VALUES (?, ?, ?, ?, ?, 1, ?)""",
                    (
                        f"fsh_{uuid.uuid4().hex[:16]}",
                        sig,
                        mid,
                        failure_class[:80],
                        (error_excerpt or "")[:400],
                        1 if severe else 0,
                    ),
                )

    def recommend_corporation_routing(self) -> list[dict[str, Any]]:
        """Produce strictly non-mutating, Arena-backed routing recommendations for Corporation roles."""
        models = {m["model_name"]: m for m in self.list_models(available_only=True)}
        recommendations: list[dict[str, Any]] = []

        for spec in _CORP_ROLE_SPECS:
            corp_role = spec["corp_role"]
            profile = spec["nexus_role_profile"]
            try:
                choice = self.select_model(
                    profile,
                    min_context=int(spec["min_context"]),
                    prefer_reasoning=bool(spec["prefer_reasoning"]),
                )
                model_meta = models.get(choice.model_name, {})
                recommendations.append(
                    {
                        "corp_role": corp_role,
                        "title": spec["title"],
                        "nexus_role_profile": profile,
                        "recommended_model": choice.model_name,
                        "recommended_model_id": choice.model_id,
                        "supervisor_model": choice.supervisor_model_name,
                        "score": choice.score,
                        "selection_basis": choice.selection_basis,
                        "reason": choice.reason,
                        "experimental_allowed": profile == "coding_specialist",
                        "arena_evidence": {
                            "arena_composite_score": model_meta.get("arena_composite_score", 0.0),
                            "reasoning_score": model_meta.get("reasoning_score", 0.0),
                            "coding_score": model_meta.get("coding_score", 0.0),
                            "auditing_score": model_meta.get("auditing_score", 0.0),
                            "planning_score": model_meta.get("planning_score", 0.0),
                            "avg_tokens_per_sec": model_meta.get("avg_tokens_per_sec", 0.0),
                        },
                        "advisory_only": True,
                    }
                )
            except RoutingError as exc:
                recommendations.append(
                    {
                        "corp_role": corp_role,
                        "title": spec["title"],
                        "nexus_role_profile": profile,
                        "recommended_model": None,
                        "recommended_model_id": None,
                        "supervisor_model": None,
                        "score": 0.0,
                        "selection_basis": "unavailable",
                        "reason": str(exc),
                        "experimental_allowed": profile == "coding_specialist",
                        "arena_evidence": {},
                        "advisory_only": True,
                    }
                )
        return recommendations
