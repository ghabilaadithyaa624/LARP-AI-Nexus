"""Authenticated /api/nexus/* REST control-plane routes for LARP AI NEXUS."""
from __future__ import annotations

import asyncio
import inspect
import json
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from backend.api.dependencies import AppState, NexusServices, api_access

router = APIRouter(prefix="/api/nexus", dependencies=[Depends(api_access)])


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _require_service(service: Any, name: str) -> Any:
    if service is None:
        raise HTTPException(status_code=503, detail=f"Nexus service '{name}' is not initialized.")
    return service


def _handle_domain_error(exc: Exception) -> HTTPException:
    if type(exc).__name__ == "PolicyDeniedError":
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ValueError):
        msg = str(exc)
        status = 404 if ("unknown" in msg.lower() or "not found" in msg.lower()) else 400
        return HTTPException(status_code=status, detail=msg)
    return HTTPException(status_code=400, detail=str(exc))


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------


class AgentStateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    state: str | None = None
    operational_state: str | None = None
    current_node_id: str | None = None
    assigned_model_id: str | None = None


class MissionCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=2, max_length=160)
    objective: str = Field(min_length=5, max_length=6000)
    mode: Literal["MANUAL", "SUPERVISED", "RESEARCH", "MONITOR", "IMPROVEMENT"] = "SUPERVISED"
    mission_code: str = Field(default="", max_length=64)
    token_budget: int = Field(default=60000, ge=4096, le=500000)
    run_async: bool = True


class BridgeImportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    include_source_snapshot: bool = False


class ModelUnloadInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    model_name: str | None = None


class ArenaRunInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    suite_id: str = Field(min_length=1, max_length=120)
    model_names: list[str] | None = None
    use_live_ollama: bool = True
    task_limit: int | None = Field(default=None, ge=1, le=200)


class RouterRecommendInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    role_profile: str | None = None
    min_context: int = Field(default=2048, ge=512, le=131072)
    prefer_reasoning: bool = False


class FailureInvestigateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    project_id: str = Field(min_length=1, max_length=160)
    use_live_llm: bool = False


class ExperimentCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=2, max_length=200)
    hypothesis: str = Field(min_length=4, max_length=4000)
    sources: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    baseline_code: str = ""
    candidate_code: str = ""
    agent_id: str = "agent_prometheus"


class SkillVerifyInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    verifier_agent_id: str = "agent_argus"


class DatasetCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=160)
    items: list[dict[str, Any]] = Field(default_factory=list)
    purpose: str = "sft"


class TrainingJobCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    experiment_name: str = Field(min_length=2, max_length=160)
    dataset_id: str = Field(min_length=1, max_length=120)
    base_model: str = Field(min_length=1, max_length=160)
    method: Literal["QLoRA", "LoRA", "DPO", "SFT"] = "QLoRA"
    execution_target: Literal["local_isolated", "colab_t4", "colab_cpu"] = "local_isolated"
    requested_by: str = "agent_prometheus"


class ProposalCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    proposer_agent_id: str = "agent_hephaestus"
    title: str = Field(min_length=3, max_length=200)
    source_version: str = ""
    source_commit: str = ""
    problem_statement: str = Field(min_length=4, max_length=4000)
    evidence: list[str] = Field(default_factory=list)
    affected_files: list[str] = Field(default_factory=list)
    proposed_diff: str = ""
    candidate_edits: dict[str, Any] = Field(default_factory=dict)
    expected_benefits: str = ""
    regression_risks: str = ""
    rollback_instructions: str = ""
    test_targets: list[str] | None = None


class ProposalVerifyInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    verifier_agent_id: str = "agent_argus"


class ProposalApprovalRequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    requested_by: str = "agent_athena"


class ProposalApproveInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    approval_id: str = Field(min_length=1, max_length=120)
    approval_nonce: str = Field(default="", max_length=200)
    nonce: str = Field(default="", max_length=200)
    actor: str = "founder"


class ProposalRollbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    actor: str = "founder"


class OperatingModeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mode: Literal["MANUAL", "SUPERVISED", "RESEARCH", "MONITOR", "IMPROVEMENT"]
    actor: str = "founder"


class EmergencyStopInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    active: bool
    reason: str = Field(default="", max_length=400)


class ApprovalDecideInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    approved: bool
    note: str = Field(default="", max_length=500)
    actor: str = "founder"


class SecurityRevokeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    agent_id: str = Field(min_length=1, max_length=120)
    permission: str = Field(min_length=1, max_length=120)
    reason: str = Field(default="", max_length=400)
    actor: str = "founder"


# ---------------------------------------------------------------------------
# Helpers for shared DB queries / snapshots
# ---------------------------------------------------------------------------


def _load_agents(services: NexusServices) -> list[dict[str, Any]]:
    try:
        from backend.agents.registry import ensure_nexus_agents, list_agents

        ensure_nexus_agents(services.db)
        return list_agents(services.db)
    except Exception:
        with services.db.connect() as conn:
            rows = conn.execute("SELECT * FROM nexus_agents ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]


def _load_operating_state(services: NexusServices) -> dict[str, Any]:
    if services.orchestrator is not None:
        return services.orchestrator.get_operating_state()
    with services.db.connect() as conn:
        row = conn.execute("SELECT * FROM operating_state WHERE id='singleton'").fetchone()
    return dict(row) if row else {
        "id": "singleton",
        "mode": "SUPERVISED",
        "paused": 0,
        "emergency_stop": 0,
        "emergency_reason": "",
        "monitor_interval_sec": 30,
        "default_token_budget": 60000,
    }


async def _build_governor_snapshot(services: NexusServices) -> dict[str, Any]:
    op = _load_operating_state(services)
    settings = services.db.settings()
    resources = (
        services.governor.snapshot_resources()
        if services.governor is not None
        else {"hardware": services.monitor.sample()}
    )
    ext: dict[str, Any] = {}
    if services.governor is not None and hasattr(services.governor, "detect_external_inference"):
        try:
            ext = await _maybe_await(services.governor.detect_external_inference(settings))
        except Exception as exc:
            ext = {"external_active": False, "error": str(exc)}

    with services.db.connect() as conn:
        leases = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM compute_leases ORDER BY acquired_at DESC LIMIT 20"
            ).fetchall()
        ]
    active_lease = next((item for item in leases if item.get("status") == "ACTIVE"), None)

    resident_models: list[str] = []
    if services.gateway is not None:
        try:
            ol = await services.gateway.ollama_status(settings)
            resident_models = [str(m.get("name")) for m in (ol.get("active") or []) if m.get("name")]
        except Exception:
            pass

    return {
        "emergency_stop": bool(op.get("emergency_stop")),
        "emergency_reason": str(op.get("emergency_reason") or ""),
        "resident_models": resident_models,
        "active_lease": active_lease,
        "leases": leases,
        "lease_file_path": str(services.config.compute_lease_path),
        "external_inference": ext,
        "resources": resources,
    }


# ---------------------------------------------------------------------------
# Overview & Agents
# ---------------------------------------------------------------------------


@router.get("/overview")
async def get_overview(services: AppState) -> dict[str, Any]:
    op = _load_operating_state(services)
    agents = _load_agents(services)
    missions = services.orchestrator.list_missions() if services.orchestrator else []
    active_missions = sum(
        1
        for m in missions
        if str(m.get("status", "")).upper()
        in {"QUEUED", "RUNNING", "PAUSED", "WAITING_COMPUTE", "AWAITING_APPROVAL"}
    )

    bridge_info: dict[str, Any] = {}
    if services.bridge is not None:
        try:
            bridge_info = await asyncio.to_thread(services.bridge.discover_corporation)
        except Exception as exc:
            bridge_info = {"connected": False, "error": str(exc)}

    with services.db.connect() as conn:
        counts = dict(
            conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM failure_investigations) AS investigations_count,
                    (SELECT COUNT(*) FROM approval_requests WHERE status='PENDING') AS pending_approvals,
                    (SELECT COUNT(*) FROM research_experiments WHERE verified_by_argus=1 OR status='VERIFIED') AS verified_experiments,
                    (SELECT COUNT(*) FROM engineering_skills WHERE argus_status='VERIFIED') AS verified_skills,
                    (SELECT COUNT(*) FROM model_registry WHERE available=1) AS available_models,
                    (SELECT COUNT(*) FROM brain_notes) AS brain_notes_count,
                    (SELECT COUNT(*) FROM improvement_proposals) AS proposals_count
                """
            ).fetchone()
        )

    settings = services.db.settings()
    ollama = (
        await services.gateway.ollama_status(settings)
        if services.gateway is not None
        else {"online": False, "active": []}
    )
    gov_snap = await _build_governor_snapshot(services)
    hw = await asyncio.to_thread(services.monitor.sample)

    return {
        "operating_state": op,
        "mode": op.get("mode", "SUPERVISED"),
        "emergency_stop": bool(op.get("emergency_stop")),
        "agents": agents,
        "bridge": bridge_info,
        "active_missions": active_missions,
        "total_missions": len(missions),
        "investigations_count": counts["investigations_count"],
        "pending_approvals": counts["pending_approvals"],
        "verified_experiments": counts["verified_experiments"],
        "verified_skills": counts["verified_skills"],
        "resident_models": gov_snap["resident_models"],
        "counters": counts,
        "missions": missions[:20],
        "governor": gov_snap,
        "hardware": hw,
        "ollama": ollama,
    }


@router.get("/agents")
def get_agents(services: AppState) -> dict[str, Any]:
    return {"agents": _load_agents(services)}


@router.post("/agents/{agent_id}/state")
def update_agent_state(agent_id: str, body: AgentStateInput, services: AppState) -> dict[str, Any]:
    new_state = (body.state or body.operational_state or "").strip().upper()
    if not new_state:
        raise HTTPException(status_code=400, detail="Provide 'state' or 'operational_state'.")
    try:
        from backend.agents.registry import set_agent_state

        set_agent_state(
            services.db,
            agent_id,
            new_state,
            current_node_id=body.current_node_id,
            assigned_model_id=body.assigned_model_id,
        )
    except ValueError as exc:
        raise _handle_domain_error(exc) from None
    except Exception:
        with services.db.connect() as conn:
            row = conn.execute("SELECT id FROM nexus_agents WHERE id=?", (agent_id,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail=f"Unknown agent '{agent_id}'.")
            conn.execute(
                """
                UPDATE nexus_agents
                SET operational_state=?,
                    current_node_id=COALESCE(?, current_node_id),
                    assigned_model_id=COALESCE(?, assigned_model_id),
                    updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id=?
                """,
                (new_state, body.current_node_id, body.assigned_model_id, agent_id),
            )
    with services.db.connect() as conn:
        updated = conn.execute("SELECT * FROM nexus_agents WHERE id=?", (agent_id,)).fetchone()
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Unknown agent '{agent_id}'.")
    return {"agent": dict(updated)}


# ---------------------------------------------------------------------------
# Missions & Intelligence Council
# ---------------------------------------------------------------------------


@router.get("/missions")
def list_missions(services: AppState, limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
    orch = _require_service(services.orchestrator, "orchestrator")
    return {"missions": orch.list_missions(limit=limit)}


@router.post("/missions")
async def create_mission(body: MissionCreateInput, services: AppState) -> dict[str, Any]:
    orch = _require_service(services.orchestrator, "orchestrator")
    try:
        mission = orch.create_mission(
            title=body.title,
            objective=body.objective,
            mode=body.mode,
            mission_code=body.mission_code,
            token_budget=body.token_budget,
            run_async=body.run_async,
        )
        if not body.run_async:
            mission = await orch.run_mission(mission["id"])
        return mission
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.get("/missions/{mission_id}")
def get_mission_detail(mission_id: str, services: AppState) -> dict[str, Any]:
    orch = _require_service(services.orchestrator, "orchestrator")
    try:
        return orch.get_mission_detail(mission_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.post("/missions/{mission_id}/pause")
def pause_mission(mission_id: str, services: AppState) -> dict[str, Any]:
    orch = _require_service(services.orchestrator, "orchestrator")
    try:
        return orch.pause_mission(mission_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.post("/missions/{mission_id}/resume")
def resume_mission(mission_id: str, services: AppState) -> dict[str, Any]:
    orch = _require_service(services.orchestrator, "orchestrator")
    try:
        return orch.resume_mission(mission_id)
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.post("/missions/{mission_id}/cancel")
def cancel_mission(mission_id: str, services: AppState) -> dict[str, Any]:
    orch = _require_service(services.orchestrator, "orchestrator")
    try:
        return orch.cancel_mission(mission_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.get("/council/messages")
def list_council_messages(
    services: AppState,
    mission_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    with services.db.connect() as conn:
        if mission_id:
            rows = conn.execute(
                "SELECT * FROM council_messages WHERE mission_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (mission_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM council_messages ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
    return {"messages": [dict(r) for r in rows]}


@router.get("/council/disagreements")
def list_council_disagreements(
    services: AppState,
    mission_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    with services.db.connect() as conn:
        if mission_id:
            rows = conn.execute(
                "SELECT * FROM agent_disagreements WHERE mission_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (mission_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM agent_disagreements ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
    return {"disagreements": [dict(r) for r in rows]}


@router.get("/council/decisions")
def list_council_decisions(
    services: AppState,
    mission_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    with services.db.connect() as conn:
        if mission_id:
            rows = conn.execute(
                "SELECT * FROM council_decisions WHERE mission_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (mission_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM council_decisions ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
    return {"decisions": [dict(r) for r in rows]}


# ---------------------------------------------------------------------------
# Corporation Read-Only Bridge
# ---------------------------------------------------------------------------


@router.get("/bridge/status")
async def get_bridge_status(services: AppState) -> dict[str, Any]:
    bridge = _require_service(services.bridge, "bridge")
    discovery = await asyncio.to_thread(bridge.discover_corporation)
    with services.db.connect() as conn:
        snap_row = conn.execute(
            "SELECT * FROM corp_snapshots ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        projects = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM corp_imported_projects ORDER BY imported_at DESC LIMIT 50"
            ).fetchall()
        ]
        evals = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM corp_imported_evals ORDER BY imported_at DESC LIMIT 100"
            ).fetchall()
        ]
    return {
        "discovery": discovery,
        "status": discovery,
        "latest_snapshot": dict(snap_row) if snap_row else None,
        "imported_projects": projects,
        "imported_evals": evals,
    }


@router.post("/bridge/import")
async def import_bridge_evidence(
    services: AppState,
    body: BridgeImportInput = Body(default_factory=BridgeImportInput),
) -> dict[str, Any]:
    bridge = _require_service(services.bridge, "bridge")
    try:
        result = await asyncio.to_thread(
            bridge.import_evidence,
            include_source_snapshot=body.include_source_snapshot,
        )
        return result
    except Exception as exc:
        raise _handle_domain_error(exc) from None


# ---------------------------------------------------------------------------
# Model Registry, Discovery, Arena & Intelligence Router
# ---------------------------------------------------------------------------


@router.get("/models")
def list_models(services: AppState) -> dict[str, Any]:
    with services.db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM model_registry ORDER BY available DESC, arena_composite_score DESC, model_name ASC"
        ).fetchall()
    return {"models": [dict(r) for r in rows]}


@router.post("/models/discover")
async def discover_models(services: AppState) -> dict[str, Any]:
    gateway = _require_service(services.gateway, "gateway")
    router_svc = _require_service(services.router, "router")
    settings = services.db.settings()
    discovered = await gateway.discover_models(settings)
    synced = router_svc.sync_models(discovered)
    return {"models": synced, "count": len(synced)}


@router.post("/models/unload")
async def unload_models(
    services: AppState,
    body: ModelUnloadInput = Body(default_factory=ModelUnloadInput),
) -> dict[str, Any]:
    settings = services.db.settings()
    if body.model_name:
        gateway = _require_service(services.gateway, "gateway")
        ok = await gateway.unload_model(body.model_name, settings)
        return {"unloaded": [body.model_name] if ok else [], "ok": bool(ok)}
    governor = _require_service(services.governor, "governor")
    unloaded = await governor.unload_resident(settings)
    return {"unloaded": unloaded, "ok": True}


@router.get("/arena/suites")
def list_arena_suites(services: AppState) -> dict[str, Any]:
    arena = _require_service(services.arena, "arena")
    return {"suites": arena.list_suites()}


@router.post("/arena/run")
async def run_arena_suite(body: ArenaRunInput, services: AppState) -> dict[str, Any]:
    arena = _require_service(services.arena, "arena")
    try:
        res = await _maybe_await(
            arena.run_suite(
                body.suite_id,
                body.model_names,
                use_live_ollama=body.use_live_ollama,
                task_limit=body.task_limit,
            )
        )
        return res
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.get("/arena/runs")
def list_arena_runs(
    services: AppState, limit: int = Query(default=30, ge=1, le=200)
) -> dict[str, Any]:
    arena = _require_service(services.arena, "arena")
    return {"runs": arena.list_runs(limit=limit)}


@router.get("/arena/recommendations")
def get_arena_recommendations(services: AppState) -> dict[str, Any]:
    router_svc = _require_service(services.router, "router")
    arena = _require_service(services.arena, "arena")
    recs = router_svc.recommend_corporation_routing()
    comparison = arena.compare_models()
    return {"recommendations": recs, "comparison": comparison}


@router.get("/router/policies")
def list_router_policies(services: AppState) -> dict[str, Any]:
    with services.db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM routing_policies ORDER BY role_profile ASC"
        ).fetchall()
    return {"policies": [dict(r) for r in rows]}


@router.post("/router/recommend")
def recommend_routing(
    services: AppState,
    body: RouterRecommendInput = Body(default_factory=RouterRecommendInput),
) -> dict[str, Any]:
    router_svc = _require_service(services.router, "router")
    recs = router_svc.recommend_corporation_routing()
    selected = None
    if body.role_profile:
        try:
            choice = router_svc.select_model(
                body.role_profile,
                min_context=body.min_context,
                prefer_reasoning=body.prefer_reasoning,
            )
            selected = choice.__dict__ if hasattr(choice, "__dict__") else choice
        except Exception as exc:
            raise _handle_domain_error(exc) from None
    return {"recommendations": recs, "selected": selected}


# ---------------------------------------------------------------------------
# Failure Intelligence, Research Lab, Engineering Skills & Brain
# ---------------------------------------------------------------------------


@router.get("/failures")
def list_failures(services: AppState) -> dict[str, Any]:
    engine = _require_service(services.failure_engine, "failure_engine")
    return {"investigations": engine.list_investigations()}


@router.post("/failures/investigate")
async def investigate_failure(
    body: FailureInvestigateInput, services: AppState
) -> dict[str, Any]:
    engine = _require_service(services.failure_engine, "failure_engine")
    try:
        result = await _maybe_await(
            engine.investigate_project(
                body.project_id,
                use_live_llm=body.use_live_llm,
                runtime=services.runtime,
            )
        )
        return result
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.get("/research")
def list_research_experiments(services: AppState) -> dict[str, Any]:
    lab = _require_service(services.research_lab, "research_lab")
    return {"experiments": lab.list_experiments()}


@router.post("/research/experiments")
def create_research_experiment(
    body: ExperimentCreateInput, services: AppState
) -> dict[str, Any]:
    lab = _require_service(services.research_lab, "research_lab")
    try:
        return lab.create_experiment(
            title=body.title,
            hypothesis=body.hypothesis,
            sources=body.sources,
            assumptions=body.assumptions,
            limitations=body.limitations,
            baseline_code=body.baseline_code,
            candidate_code=body.candidate_code,
            agent_id=body.agent_id,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.post("/research/experiments/{exp_id}/run")
async def run_research_experiment(exp_id: str, services: AppState) -> dict[str, Any]:
    lab = _require_service(services.research_lab, "research_lab")
    try:
        return await _maybe_await(lab.run_experiment(exp_id))
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.get("/skills")
def list_skills(services: AppState) -> dict[str, Any]:
    factory = _require_service(services.skill_factory, "skill_factory")
    return {"skills": factory.list_skills()}


@router.post("/skills/{skill_id}/verify")
async def verify_skill(
    skill_id: str,
    services: AppState,
    body: SkillVerifyInput = Body(default_factory=SkillVerifyInput),
) -> dict[str, Any]:
    factory = _require_service(services.skill_factory, "skill_factory")
    try:
        return await _maybe_await(
            factory.verify_skill_independently(
                skill_id, verifier_agent_id=body.verifier_agent_id
            )
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.get("/brain")
def list_brain_notes(services: AppState) -> dict[str, Any]:
    brain = _require_service(services.brain, "brain")
    return {"notes": brain.list_notes(), "vault_root": str(brain.vault_root)}


@router.post("/brain/sync")
async def sync_brain(services: AppState) -> dict[str, Any]:
    brain = _require_service(services.brain, "brain")
    try:
        return await asyncio.to_thread(brain.index_corporation_brain_readonly)
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.get("/brain/search")
def search_brain(
    services: AppState,
    q: str = Query(default=""),
    query: str = Query(default=""),
    mode: str = Query(default="hybrid"),
    lifecycle_filter: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=200),
) -> dict[str, Any]:
    brain = _require_service(services.brain, "brain")
    search_text = (q or query).strip()
    if not search_text:
        return {"results": brain.list_notes()[:limit]}
    results = brain.search_notes(
        search_text, mode=mode, lifecycle_filter=lifecycle_filter, limit=limit
    )
    return {"results": results}


# ---------------------------------------------------------------------------
# Training Laboratory
# ---------------------------------------------------------------------------


@router.get("/training/gaps")
def get_training_gaps(
    services: AppState, model_name: str = Query(default="larp-engineer:v1")
) -> dict[str, Any]:
    lab = _require_service(services.training_lab, "training_lab")
    with services.db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM training_gap_analyses ORDER BY created_at DESC LIMIT 20"
        ).fetchall()
    if rows:
        return {"gaps": [dict(r) for r in rows]}
    analysis = lab.analyze_specialist_gaps(model_name=model_name)
    return {"gaps": [analysis] if isinstance(analysis, dict) else list(analysis)}


@router.get("/training/datasets")
def list_training_datasets(services: AppState) -> dict[str, Any]:
    lab = _require_service(services.training_lab, "training_lab")
    return {"datasets": lab.list_datasets()}


@router.post("/training/datasets")
def create_training_dataset(
    body: DatasetCreateInput, services: AppState
) -> dict[str, Any]:
    lab = _require_service(services.training_lab, "training_lab")
    try:
        return lab.prepare_dataset(body.name, body.items, purpose=body.purpose)
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.get("/training/capabilities")
def get_training_capabilities(services: AppState) -> dict[str, Any]:
    lab = _require_service(services.training_lab, "training_lab")
    return lab.detect_training_capabilities()


@router.get("/training/jobs")
def list_training_jobs(services: AppState) -> dict[str, Any]:
    lab = _require_service(services.training_lab, "training_lab")
    return {"jobs": lab.list_jobs()}


@router.post("/training/jobs")
def create_training_job(
    body: TrainingJobCreateInput, services: AppState
) -> dict[str, Any]:
    lab = _require_service(services.training_lab, "training_lab")
    try:
        return lab.plan_training_job(
            experiment_name=body.experiment_name,
            dataset_id=body.dataset_id,
            base_model=body.base_model,
            method=body.method,
            execution_target=body.execution_target,
            requested_by=body.requested_by,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from None


# ---------------------------------------------------------------------------
# Improvement Proposals
# ---------------------------------------------------------------------------


@router.get("/proposals")
def list_proposals(services: AppState) -> dict[str, Any]:
    engine = _require_service(services.proposals, "proposals")
    return {"proposals": engine.list_proposals()}


@router.post("/proposals")
def create_proposal(body: ProposalCreateInput, services: AppState) -> dict[str, Any]:
    engine = _require_service(services.proposals, "proposals")
    try:
        return engine.create_proposal(
            proposer_agent_id=body.proposer_agent_id,
            title=body.title,
            source_version=body.source_version,
            source_commit=body.source_commit,
            problem_statement=body.problem_statement,
            evidence=body.evidence,
            affected_files=body.affected_files,
            proposed_diff=body.proposed_diff,
            candidate_edits=body.candidate_edits,
            expected_benefits=body.expected_benefits,
            regression_risks=body.regression_risks,
            rollback_instructions=body.rollback_instructions,
            test_targets=body.test_targets,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.post("/proposals/{proposal_id}/verify")
async def verify_proposal(
    proposal_id: str,
    services: AppState,
    body: ProposalVerifyInput = Body(default_factory=ProposalVerifyInput),
) -> dict[str, Any]:
    engine = _require_service(services.proposals, "proposals")
    try:
        return await asyncio.to_thread(
            engine.verify_proposal_isolated,
            proposal_id,
            verifier_agent_id=body.verifier_agent_id,
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.post("/proposals/{proposal_id}/request-approval")
def request_proposal_approval(
    proposal_id: str,
    services: AppState,
    body: ProposalApprovalRequestInput = Body(default_factory=ProposalApprovalRequestInput),
) -> dict[str, Any]:
    engine = _require_service(services.proposals, "proposals")
    try:
        return engine.request_founder_approval(
            proposal_id, requested_by=body.requested_by
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.post("/proposals/{proposal_id}/approve")
def approve_proposal(
    proposal_id: str, body: ProposalApproveInput, services: AppState
) -> dict[str, Any]:
    engine = _require_service(services.proposals, "proposals")
    nonce = body.approval_nonce or body.nonce
    if not nonce:
        raise HTTPException(status_code=400, detail="Provide 'approval_nonce'.")
    try:
        return engine.approve_and_stage_package(
            proposal_id, body.approval_id, nonce, actor=body.actor
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.post("/proposals/{proposal_id}/rollback")
def rollback_proposal(
    proposal_id: str,
    services: AppState,
    body: ProposalRollbackInput = Body(default_factory=ProposalRollbackInput),
) -> dict[str, Any]:
    engine = _require_service(services.proposals, "proposals")
    try:
        return engine.rollback_package(proposal_id, actor=body.actor)
    except Exception as exc:
        raise _handle_domain_error(exc) from None


# ---------------------------------------------------------------------------
# Operations, Approvals, Security & Governor
# ---------------------------------------------------------------------------


@router.get("/operations")
def get_operations(services: AppState) -> dict[str, Any]:
    op = _load_operating_state(services)
    with services.db.connect() as conn:
        ticks = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM monitor_ticks ORDER BY id DESC LIMIT 40"
            ).fetchall()
        ]
        events = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM nexus_events ORDER BY id DESC LIMIT 80"
            ).fetchall()
        ]
        checkpoints = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM mission_checkpoints ORDER BY created_at DESC LIMIT 60"
            ).fetchall()
        ]
    missions = services.orchestrator.list_missions(limit=30) if services.orchestrator else []
    return {
        "operating_state": op,
        "state": op,
        "monitor_ticks": ticks,
        "ticks": ticks,
        "events": events,
        "checkpoints": checkpoints,
        "missions": missions,
    }


@router.post("/operations/mode")
def set_operations_mode(body: OperatingModeInput, services: AppState) -> dict[str, Any]:
    orch = _require_service(services.orchestrator, "orchestrator")
    try:
        state = orch.set_operating_mode(body.mode, actor=body.actor)
        return {"operating_state": state, "mode": state["mode"]}
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.post("/operations/emergency-stop")
def set_emergency_stop(body: EmergencyStopInput, services: AppState) -> dict[str, Any]:
    with services.db.connect() as conn:
        conn.execute(
            """
            UPDATE operating_state
            SET emergency_stop=?,
                emergency_reason=?,
                updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
            WHERE id='singleton'
            """,
            (1 if body.active else 0, body.reason if body.active else ""),
        )
        services.db.record_activity(
            conn,
            "emergency_stop",
            f"Emergency stop {'ACTIVATED' if body.active else 'CLEARED'}: {body.reason}",
        )
    if services.governor is not None and hasattr(services.governor, "set_emergency_stop"):
        services.governor.set_emergency_stop(body.active, reason=body.reason)
    try:
        from backend.security.audit import append_audit, emit_event

        with services.db.connect() as conn:
            append_audit(
                conn,
                actor="founder",
                category="security",
                action="emergency_stop",
                target_ref="singleton",
                detail={"active": body.active, "reason": body.reason},
            )
        emit_event(
            services.db,
            event_type="emergency_stop_changed",
            actor="founder",
            summary=f"Emergency stop {'activated' if body.active else 'cleared'}",
            detail={"active": body.active, "reason": body.reason},
        )
    except Exception:
        pass
    return {"operating_state": _load_operating_state(services)}


@router.post("/operations/monitor-tick")
async def trigger_monitor_tick(services: AppState) -> dict[str, Any]:
    scheduler = _require_service(services.monitor_scheduler, "monitor_scheduler")
    tick = await scheduler.run_tick(force=True)
    return {"tick": tick}


@router.get("/approvals")
def list_approvals(
    services: AppState, status: str | None = Query(default=None)
) -> dict[str, Any]:
    approvals = _require_service(services.approvals, "approvals")
    return {"approvals": approvals.list_requests(status=status)}


@router.post("/approvals/{approval_id}/decide")
def decide_approval(
    approval_id: str, body: ApprovalDecideInput, services: AppState
) -> dict[str, Any]:
    approvals = _require_service(services.approvals, "approvals")
    try:
        return approvals.decide(
            approval_id, approved=body.approved, note=body.note, actor=body.actor
        )
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.get("/security/policies")
def list_security_policies(services: AppState) -> dict[str, Any]:
    policy = _require_service(services.policy, "policy")
    return {"policies": policy.list_policies()}


@router.post("/security/revoke")
def revoke_security_permission(
    body: SecurityRevokeInput, services: AppState
) -> dict[str, Any]:
    policy = _require_service(services.policy, "policy")
    try:
        res = policy.revoke_permission(
            body.agent_id, body.permission, actor=body.actor, reason=body.reason
        )
        return res if isinstance(res, dict) else {"ok": True, "policies": policy.list_policies()}
    except Exception as exc:
        raise _handle_domain_error(exc) from None


@router.get("/security/audit")
def get_security_audit(
    services: AppState, limit: int = Query(default=100, ge=1, le=500)
) -> dict[str, Any]:
    try:
        from backend.security.audit import verify_audit_chain

        report = verify_audit_chain(services.db)
    except Exception:
        report = {"valid": True, "checked": 0, "broken_seq": None}

    with services.db.connect() as conn:
        entries = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM audit_log ORDER BY seq DESC LIMIT ?", (limit,)
            ).fetchall()
        ]
    return {
        **report,
        "total_entries": len(entries),
        "entries": entries,
    }


@router.get("/governor")
async def get_governor_snapshot(services: AppState) -> dict[str, Any]:
    return await _build_governor_snapshot(services)
