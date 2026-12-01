"""FastAPI dependency container and bearer/origin authentication guards."""
from __future__ import annotations

import hmac
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, HTTPException, Request

from backend.core.config import NexusConfig
from backend.core.database import NexusDatabase
from backend.hardware.monitor import HardwareMonitor

if TYPE_CHECKING:
    from backend.agents.runtime import AgentRuntime
    from backend.arena.evaluator import ModelArena
    from backend.brain.obsidian import NexusBrain
    from backend.bridge.corporation import CorporationBridge
    from backend.engine.monitor_daemon import MonitorScheduler
    from backend.engine.task_graph import TaskGraphOrchestrator
    from backend.inference.governor import SharedComputeGovernor
    from backend.inference.ollama_gateway import OllamaGateway
    from backend.inference.router import IntelligenceRouter
    from backend.intelligence.failure_engine import FailureIntelligenceEngine
    from backend.intelligence.proposals import ProposalEngine
    from backend.intelligence.research_lab import ResearchLaboratory
    from backend.intelligence.skill_factory import SkillFactory
    from backend.intelligence.training_lab import TrainingLaboratory
    from backend.security.policy import ApprovalEngine, LeastPrivilegePolicy
    from backend.security.vault import Vault


@dataclass
class NexusServices:
    """Shared runtime service container stored on ``app.state.services``."""

    config: NexusConfig
    db: NexusDatabase
    monitor: HardwareMonitor
    vault: Vault | None = None
    gateway: OllamaGateway | None = None
    governor: SharedComputeGovernor | None = None
    router: IntelligenceRouter | None = None
    runtime: AgentRuntime | None = None
    orchestrator: TaskGraphOrchestrator | None = None
    arena: ModelArena | None = None
    bridge: CorporationBridge | None = None
    brain: NexusBrain | None = None
    failure_engine: FailureIntelligenceEngine | None = None
    research_lab: ResearchLaboratory | None = None
    skill_factory: SkillFactory | None = None
    proposals: ProposalEngine | None = None
    training_lab: TrainingLaboratory | None = None
    policy: LeastPrivilegePolicy | None = None
    approvals: ApprovalEngine | None = None
    monitor_scheduler: MonitorScheduler | None = None
    active_turns: set[int | str] = field(default_factory=set)


def state(request: Request) -> NexusServices:
    return request.app.state.services


AppState = Annotated[NexusServices, Depends(state)]


def authorized(header: str, token: str) -> bool:
    return bool(header) and bool(token) and header.isascii() and hmac.compare_digest(
        header, f"Bearer {token}"
    )


def api_access(request: Request, services: AppState) -> None:
    origin = request.headers.get("origin")
    if origin and origin not in services.config.origins:
        raise HTTPException(status_code=403, detail="Origin is not allowed.")
    if not authorized(request.headers.get("authorization", ""), services.config.token):
        raise HTTPException(
            status_code=401,
            detail="The local session has expired. Relaunch the application.",
        )
