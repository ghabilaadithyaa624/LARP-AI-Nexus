from __future__ import annotations

import asyncio
import os
from pathlib import Path

import httpx
import pytest

from backend.agents.registry import ensure_nexus_agents
from backend.agents.runtime import AgentRuntime
from backend.arena.evaluator import ModelArena
from backend.arena.suites import NEXUS_ARENA_V1_ID
from backend.brain.obsidian import NexusBrain
from backend.bridge.corporation import CorporationBridge
from backend.core.config import NexusConfig, default_corp_data_dir, DEFAULT_CORP_REPO_DIR
from backend.core.database import NexusDatabase
from backend.engine.task_graph import TaskGraphOrchestrator
from backend.hardware.monitor import HardwareMonitor
from backend.inference.governor import SharedComputeGovernor
from backend.inference.ollama_gateway import OllamaGateway
from backend.inference.router import IntelligenceRouter
from backend.intelligence.failure_engine import FailureIntelligenceEngine
from backend.intelligence.proposals import ProposalEngine
from backend.intelligence.research_lab import ResearchLaboratory
from backend.intelligence.skill_factory import SkillFactory
from backend.security.policy import ApprovalEngine, LeastPrivilegePolicy

LIVE_OLLAMA = os.environ.get("NEXUS_LIVE_OLLAMA") == "1"


@pytest.mark.skipif(not LIVE_OLLAMA, reason="Set NEXUS_LIVE_OLLAMA=1 to run live Ollama & Corporation forensic test")
def test_live_ollama_discovery_arena_and_mission_nexus_001(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXUS_ISOLATED_LEASE", "1")
    cfg = NexusConfig(
        data_dir=tmp_path / "LARP AI Nexus",
        token="N" * 48,
        corp_repo_dir=DEFAULT_CORP_REPO_DIR,
        corp_data_dir=default_corp_data_dir(),
    )
    db = NexusDatabase(cfg.db_path)
    monitor = HardwareMonitor(cfg.data_dir)
    policy = LeastPrivilegePolicy(db)
    approvals = ApprovalEngine(db)
    ensure_nexus_agents(db)

    async def _run() -> None:
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=5.0), trust_env=False) as http:
            gw = OllamaGateway(http)
            gov = SharedComputeGovernor(db, monitor, gw, cfg.data_dir)
            router = IntelligenceRouter(db, gov)
            runtime = AgentRuntime(db, gov, router, policy)
            arena = ModelArena(db, gov, router)
            bridge = CorporationBridge(db, cfg)
            brain = NexusBrain(db, cfg, gateway=gw)
            fe = FailureIntelligenceEngine(db, cfg)
            rl = ResearchLaboratory(db, cfg)
            sf = SkillFactory(db, cfg, policy)
            pe = ProposalEngine(db, cfg, policy, approvals)

            discovered = await gw.discover_models(db.settings())
            assert len(discovered) >= 1
            synced = router.sync_models(discovered)
            assert any(m["model_name"] == "larp-engineer:v1" for m in synced)

            imp = bridge.import_evidence()
            assert imp["projects_imported"] >= 4

            arena_res = await arena.run_suite(
                NEXUS_ARENA_V1_ID,
                ["larp-engineer:v1", "qwen2.5:3b"],
                use_live_ollama=True,
                task_limit=3,
            )
            assert len(arena_res["runs"]) == 2

            orch = TaskGraphOrchestrator(
                cfg,
                db,
                gov,
                router,
                runtime,
                agents_bridge=bridge,
                brain=brain,
                failure_engine=fe,
                research_lab=rl,
                skill_factory=sf,
                proposals=pe,
                approvals=approvals,
                policy=policy,
            )
            mission = orch.create_mission(
                title="MISSION NEXUS-001: LARP Engineer v1 vs JSON Validator Investigation",
                objective=(
                    "Investigate why larp-engineer:v1 achieved high synthetic benchmark scores yet failed LARP JSON Validator, "
                    "inspect whether current Corporation fixed it, reproduce defects safely, and propose a general-purpose improvement."
                ),
                mode="SUPERVISED",
                mission_code="NEXUS-001",
                run_async=False,
            )
            detail = await orch.run_mission(mission["id"])
            assert detail["status"] == "COMPLETED"
            assert len(detail["decisions"]) == 1
            assert len(brain.list_notes()) >= 1

    asyncio.run(_run())
