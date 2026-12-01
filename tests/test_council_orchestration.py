from __future__ import annotations

import asyncio
import json
import pytest

from backend.agents.registry import CANONICAL_AGENT_IDS, ensure_nexus_agents
from backend.brain.obsidian import NexusBrain
from backend.engine.monitor_daemon import MonitorScheduler
from backend.engine.task_graph import TaskGraphOrchestrator
from backend.security.policy import ApprovalEngine, LeastPrivilegePolicy


class ScriptedCouncilRuntime:
    """Deterministic multi-agent turn simulator verifying DAG, disagreements, revisions, and CoT stripping."""

    def __init__(self, *, reject_first_argus: bool = True) -> None:
        self.reject_first_argus = reject_first_argus
        self.argus_calls = 0
        self.calls: list[str] = []

    async def run_agent_turn(
        self,
        *,
        agent_id: str,
        role_profile: str,
        system_prompt: str,
        user_prompt: str,
        mission_id: str | None = None,
        node_id: str | None = None,
        task_signature: str = "",
        max_tokens: int = 1200,
        require_json: bool = False,
        cancel_event=None,
    ) -> dict:
        self.calls.append(f"{agent_id}:{task_signature}")
        if agent_id == "agent_argus":
            self.argus_calls += 1
            if self.reject_first_argus and self.argus_calls == 1:
                payload = {
                    "approved": False,
                    "target_node_key": "hephaestus_experiment",
                    "challenge": "Missing isolated reproduction artifact checksum.",
                    "evidence_basis": "Independent audit requires sandbox proof",
                    "summary": "ARGUS challenged HEPHAESTUS submission for missing proof.",
                }
            else:
                payload = {
                    "approved": True,
                    "target_node_key": "hephaestus_experiment",
                    "challenge": "",
                    "evidence_basis": "Sandbox proof and diffs verified",
                    "summary": "ARGUS verified revised evidence package.",
                }
            return {
                "output": json.dumps(payload),
                "parsed_json": payload,
                "model_id": "ollama:qwen2.5:3b",
                "tokens_used": 140,
            }
        return {
            "output": f"<think>private scratchpad hidden</think>{agent_id} verified summary for {task_signature}.",
            "parsed_json": None,
            "model_id": "ollama:qwen3.5:4b",
            "tokens_used": 110,
        }


def test_five_persistent_agents_seeded_idempotently(nexus_db) -> None:
    agents = ensure_nexus_agents(nexus_db)
    assert len(agents) == 5
    assert {a["id"] for a in agents} == set(CANONICAL_AGENT_IDS)
    callsigns = {a["callsign"] for a in agents}
    assert callsigns == {"ATHENA", "PROMETHEUS", "HEPHAESTUS", "ARGUS", "MNEMOS"}
    athena = next(a for a in agents if a["callsign"] == "ATHENA")
    mnemos = next(a for a in agents if a["callsign"] == "MNEMOS")
    assert int(athena["tier"]) > int(mnemos["tier"])


def test_council_dag_disagreement_revision_cot_strip_and_brain(nexus_config, nexus_db) -> None:
    ensure_nexus_agents(nexus_db)
    policy = LeastPrivilegePolicy(nexus_db)
    approvals = ApprovalEngine(nexus_db)
    brain = NexusBrain(nexus_db, nexus_config)
    runtime = ScriptedCouncilRuntime(reject_first_argus=True)

    orch = TaskGraphOrchestrator(
        nexus_config,
        nexus_db,
        runtime=runtime,
        brain=brain,
        approvals=approvals,
        policy=policy,
    )
    mission = orch.create_mission(
        title="Council Improvement Test",
        objective="Investigate Corporation proposal and verify patch rollback safety.",
        mode="SUPERVISED",
        mission_code="NEXUS-TEST-01",
        run_async=False,
    )
    detail = asyncio.run(orch.run_mission(mission["id"]))
    assert detail["status"] == "COMPLETED"
    assert runtime.argus_calls == 2

    # Disagreement raised and resolved after bounded revision
    disagreements = detail["disagreements"]
    assert len(disagreements) == 1
    assert disagreements[0]["resolution_status"] == "RESOLVED_REVISED"

    # Private <think> chain-of-thought stripped from stored summaries
    for node in detail["nodes"]:
        assert "<think>" not in node["output_summary"]
        assert "private scratchpad" not in node["output_summary"]

    # Approval queued because objective concerns Corporation proposal/patch
    assert len(detail["decisions"]) == 1
    assert detail["decisions"][0]["requires_founder_approval"] == 1
    assert detail["decisions"][0]["approval_id"]

    # MNEMOS persisted note into LARP-Nexus-Brain with modifies_model_weights=False
    notes = brain.list_notes()
    assert len(notes) == 1
    assert notes[0]["modifies_model_weights"] is False


def test_mission_pause_resume_cancel_and_startup_recovery(nexus_config, nexus_db) -> None:
    ensure_nexus_agents(nexus_db)
    orch = TaskGraphOrchestrator(nexus_config, nexus_db)
    mission = orch.create_mission(
        title="Pause Cancel Recovery",
        objective="Test durable checkpoint pause, cancel, and startup recovery.",
        mode="RESEARCH",
        run_async=False,
    )
    paused = orch.pause_mission(mission["id"])
    assert paused["status"] == "PAUSED"

    resumed = orch.resume_mission(mission["id"])
    assert resumed["status"] in {"QUEUED", "RUNNING"}

    cancelled = orch.cancel_mission(mission["id"])
    assert cancelled["status"] == "CANCELLED"

    # Simulate an interrupted RUNNING mission left across crash/restart
    m2 = orch.create_mission(
        title="Interrupted Mission",
        objective="Simulate unclean shutdown mid-flight",
        mode="SUPERVISED",
        run_async=False,
    )
    with nexus_db.connect() as conn:
        conn.execute("UPDATE research_missions SET status='RUNNING' WHERE id=?", (m2["id"],))
        conn.execute(
            "UPDATE mission_nodes SET status='RUNNING' WHERE mission_id=? AND node_key='athena_assess'",
            (m2["id"],),
        )
    recovery = orch.recover_interrupted_missions()
    assert recovery["recovered_count"] >= 1
    recovered_m2 = orch.get_mission_detail(m2["id"])
    assert recovered_m2["status"] == "PAUSED"


def test_monitor_mode_lightweight_tick_without_gpu(nexus_config, nexus_db, hardware_monitor) -> None:
    from backend.bridge.corporation import CorporationBridge
    from backend.inference.governor import SharedComputeGovernor
    from backend.inference.ollama_gateway import OllamaGateway
    import httpx

    async def _run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"models": []}))
        ) as client:
            gw = OllamaGateway(client)
            gov = SharedComputeGovernor(nexus_db, hardware_monitor, gw, nexus_config.data_dir)
            bridge = CorporationBridge(nexus_db, nexus_config)
            scheduler = MonitorScheduler(nexus_db, nexus_config, gov, bridge=bridge)

            tick1 = await scheduler.run_tick(force=True)
            assert tick1["findings_count"] >= 1  # Detects proj_b9cd9918bf failure in synthetic Corp DB
            assert "recommend" in str(tick1["actions_taken_json"])
            # Second tick deduplicates already-known failed project without spamming
            tick2 = await scheduler.run_tick(force=True)
            assert tick2["findings_count"] == 0

    asyncio.run(_run())
