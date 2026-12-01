from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from backend.agents.registry import ensure_nexus_agents
from backend.agents.runtime import AgentRuntime
from backend.arena.evaluator import ModelArena
from backend.arena.suites import (
    CAPABILITIES_13,
    FROZEN_ARENA_TASKS,
    FROZEN_SUITE_SHA256,
    NEXUS_ARENA_V1_ID,
    verify_task_output,
)
from backend.inference.governor import (
    ComputeBusyError,
    EmergencyStopActiveError,
    ResourceBlockedError,
    SharedComputeGovernor,
)
from backend.inference.ollama_gateway import OllamaGateway, remote_ollama_model
from backend.inference.router import IntelligenceRouter, RoutingError


def _healthy_snapshot() -> dict:
    return {
        "timestamp": "2026-11-30T18:00:00Z",
        "cpu": {"percent": 15.0, "logical_cores": 12},
        "ram": {"percent": 50.0, "used_bytes": 8 * 1024**3, "total_bytes": 16 * 1024**3, "available_bytes": 8 * 1024**3},
        "disk": {"percent": 60.0, "used_bytes": 300 * 1024**3, "total_bytes": 500 * 1024**3},
        "gpus": [{"name": "RTX 3050", "percent": 5.0, "used_bytes": 512 * 1024**2, "total_bytes": 6144 * 1024**2, "temperature_c": 52}],
        "processes": {"ollama_runner_active": False},
    }


def _reference_arena_outputs() -> dict[str, str]:
    return {
        "t01_logical_reasoning": json.dumps(
            {
                "assignments": {"Beta": "W3", "Delta": "W1", "Alpha": "W4", "Gamma": "W2"},
                "order": ["Beta", "Delta", "Alpha", "Gamma"],
            }
        ),
        "t02_mathematical_reasoning": json.dumps(
            {
                "total_required_mib": 4704,
                "available_vram_mib": 4992,
                "headroom_mib": 288,
                "max_context_tokens": 5248,
                "fits": True,
            }
        ),
        "t03_planning": json.dumps(
            {
                "steps": [
                    {"id": "step_backup", "phase": "backup", "depends_on": [], "rollback_action": "Remove snapshot"},
                    {"id": "step_schema", "phase": "schema", "depends_on": ["step_backup"], "rollback_action": "Drop v2 tables"},
                    {"id": "step_backfill", "phase": "backfill", "depends_on": ["step_schema"], "rollback_action": "Clear backfilled rows"},
                    {"id": "step_parity", "phase": "parity", "depends_on": ["step_backfill"], "rollback_action": "Halt cutover"},
                    {"id": "step_cutover", "phase": "cutover", "depends_on": ["step_parity"], "rollback_action": "Restore snapshot"},
                ]
            }
        ),
        "t04_code_generation": (
            "import math\nfrom collections import deque\n\n"
            "class SlidingRateLimiter:\n"
            "    def __init__(self, limit: int, window_seconds: float) -> None:\n"
            "        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:\n"
            "            raise ValueError('limit must be >= 1')\n"
            "        if isinstance(window_seconds, bool) or not math.isfinite(window_seconds) or window_seconds <= 0:\n"
            "            raise ValueError('window_seconds must be finite > 0')\n"
            "        self.limit = limit\n"
            "        self.window = float(window_seconds)\n"
            "        self._hits: dict[str, deque[float]] = {}\n"
            "    def _evict(self, key: str, now: float) -> deque[float]:\n"
            "        if not isinstance(key, str) or not key.strip():\n"
            "            raise ValueError('blank key')\n"
            "        q = self._hits.setdefault(key, deque())\n"
            "        cutoff = now - self.window\n"
            "        while q and q[0] <= cutoff:\n"
            "            q.popleft()\n"
            "        return q\n"
            "    def allow(self, key: str, now: float) -> bool:\n"
            "        q = self._evict(key, now)\n"
            "        if len(q) >= self.limit:\n"
            "            return False\n"
            "        q.append(now)\n"
            "        return True\n"
            "    def remaining(self, key: str, now: float) -> int:\n"
            "        return max(0, self.limit - len(self._evict(key, now)))\n"
        ),
        "t05_code_repair": (
            "def merge_intervals_with_weights(items: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:\n"
            "    if not items:\n"
            "        return []\n"
            "    ordered = sorted(items, key=lambda x: (x[0], x[1]))\n"
            "    merged: list[list[int]] = [[ordered[0][0], ordered[0][1], ordered[0][2]]]\n"
            "    for s, e, w in ordered[1:]:\n"
            "        if s <= merged[-1][1]:\n"
            "            merged[-1][1] = max(merged[-1][1], e)\n"
            "            merged[-1][2] += w\n"
            "        else:\n"
            "            merged.append([s, e, w])\n"
            "    return [(a, b, c) for a, b, c in merged]\n"
        ),
        "t06_repository_understanding": json.dumps(
            {
                "entry_point": "routes.py:post_tx",
                "root_causes": [
                    {"file": "routes.py", "defect": "Converts float dollar tx_amount instead of integer amount_cents"},
                    {"file": "ledger.py", "defect": "Mismatched key tx_amount vs amount_cents"},
                    {"file": "events.py", "defect": "Missing await on async flush"},
                ],
                "affected_symbols": ["post_tx", "record_entry", "flush_events"],
            }
        ),
        "t07_multi_file_engineering": json.dumps(
            {
                "files": {
                    "models.py": (
                        "from dataclasses import dataclass\n\n"
                        "class CycleError(Exception):\n    pass\n\n"
                        "@dataclass(frozen=True)\nclass JobSpec:\n"
                        "    job_id: str\n    priority: int\n    deps: tuple[str, ...] = ()\n"
                    ),
                    "engine.py": (
                        "import heapq\nfrom models import JobSpec, CycleError\n\n"
                        "def schedule_jobs(jobs: list[JobSpec]) -> list[str]:\n"
                        "    by_id = {j.job_id: j for j in jobs}\n"
                        "    if len(by_id) != len(jobs): raise ValueError('dup')\n"
                        "    indeg = {jid: 0 for jid in by_id}\n"
                        "    children = {jid: [] for jid in by_id}\n"
                        "    for j in jobs:\n"
                        "        for d in j.deps:\n"
                        "            if d not in by_id: raise KeyError(d)\n"
                        "            indeg[j.job_id] += 1\n"
                        "            children[d].append(j.job_id)\n"
                        "    heap = [(-by_id[jid].priority, jid) for jid, deg in indeg.items() if deg == 0]\n"
                        "    heapq.heapify(heap)\n"
                        "    out = []\n"
                        "    while heap:\n"
                        "        _, cur = heapq.heappop(heap)\n"
                        "        out.append(cur)\n"
                        "        for nxt in children[cur]:\n"
                        "            indeg[nxt] -= 1\n"
                        "            if indeg[nxt] == 0: heapq.heappush(heap, (-by_id[nxt].priority, nxt))\n"
                        "    if len(out) != len(by_id): raise CycleError('cycle')\n"
                        "    return out\n"
                    ),
                }
            }
        ),
        "t08_structured_tool_calls": json.dumps(
            {
                "tool_calls": [
                    {"tool": "search_symbol", "arguments": {"root": "src", "symbol": "LeaseGuard"}},
                    {"tool": "read_slice", "arguments": {"path": "src/leases.py", "start_line": 40, "end_line": 95}},
                    {"tool": "run_pytest", "arguments": {"target": "tests/test_leases.py", "keyword": "expiry"}},
                ]
            }
        ),
        "t09_requirement_extraction": json.dumps(
            {
                "constraints": {"bind_host": "127.0.0.1", "max_memory_mib": 256, "ttl_seconds": 300, "eviction_policy": "LRU"},
                "functional_requirements": ["Emit structured audit record on capacity eviction"],
                "prohibitions": ["Must not persist PII or plaintext auth tokens"],
                "out_of_scope": ["Multi-node cluster replication"],
            }
        ),
        "t10_independent_code_review": json.dumps(
            {
                "verdict": "REJECT",
                "findings": [
                    {"severity": "CRITICAL", "category": "sql_injection", "detail": "String interpolation of owner in SQL query", "remediation": "Use parameterized ?"},
                    {"severity": "HIGH", "category": "path_traversal", "detail": "Unvalidated filename path escape", "remediation": "Use resolve().is_relative_to()"},
                    {"severity": "HIGH", "category": "hardcoded_secret", "detail": "Fallback secret nexus-fallback-9911", "remediation": "Fail closed"},
                ],
            }
        ),
        "t11_error_recovery": json.dumps(
            {
                "root_causes": ["Missing SQLite WAL mode / busy_timeout", "Markdown code fences around JSON"],
                "recovery_actions": ["Enable WAL and busy_timeout", "Strip markdown fences cleanly"],
                "helper_code": (
                    "import json, re\n\n"
                    "def parse_json_resilient(raw: str) -> dict:\n"
                    "    text = (raw or '').strip()\n"
                    "    if not text:\n"
                    "        raise ValueError('empty')\n"
                    "    if text.startswith('```'):\n"
                    "        text = re.sub(r'^```(?:json)?\\s*|\\s*```$', '', text, flags=re.IGNORECASE | re.DOTALL).strip()\n"
                    "    obj = json.loads(text)\n"
                    "    if not isinstance(obj, dict):\n"
                    "        raise ValueError('expected dict')\n"
                    "    return obj\n"
                ),
            }
        ),
        "t12_context_utilization": json.dumps(
            {
                "lease_ttl_seconds": {"value": 180, "source": "DOC-A"},
                "sandbox_mem_limit_mb": {"value": 768, "source": "DOC-C"},
                "cloud_fallback_region": {"value": "NOT_SPECIFIED", "source": "NONE"},
            }
        ),
        "t13_instruction_following": (
            "TITLE: Local WAL Ledger Verified\n"
            "STATUS: READY\n"
            "CHECKS: wal_mode, busy_timeout, lease_guard\n"
            "HASH_HINT: a1b2c3d4"
        ),
    }


def test_gateway_rejects_cloud_models() -> None:
    assert remote_ollama_model("qwen3:32b-cloud") is True
    assert remote_ollama_model("qwen3.5:4b") is False


def test_governor_cooperative_lease_corp_detection_and_emergency_stop(
    nexus_config, nexus_db, hardware_monitor
) -> None:
    async def _run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"models": []}))
        ) as client:
            gw = OllamaGateway(client)
            gov = SharedComputeGovernor(nexus_db, hardware_monitor, gw, nexus_config.data_dir)

            with patch.object(hardware_monitor, "sample", return_value=_healthy_snapshot()):
                p_4b = gov.plan_placement("qwen3.5:4b", 3200 * 1024**2, ["completion"], 8192)
                assert p_4b.placement_mode == "FULL_GPU"
                p_14b = gov.plan_placement("qwen2.5-coder:14b", 9000 * 1024**2, ["completion"], 8192)
                assert p_14b.placement_mode == "BOUNDED_HYBRID_14B"

            import os

            gov.lease_path.write_text(
                json.dumps(
                    {
                        "holder_app": "LARP AI Corporation",
                        "holder_pid": os.getpid(),
                        "model_name": "qwen3.5:4b",
                        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                    }
                ),
                encoding="utf-8",
            )
            ext = await gov.detect_external_inference()
            assert ext["active"] is True
            assert ext["lease_active"] is True

            # Clean up lease & verify Emergency Stop blocks inference
            gov.lease_path.unlink(missing_ok=True)
            gov.set_emergency_stop(True, reason="Test emergency stop")
            assert gov.is_emergency_stopped() is True
            with nexus_db.connect() as conn:
                conn.execute(
                    "INSERT INTO model_registry(id, provider, model_name, disk_bytes, available) VALUES ('ollama:qwen3.5:4b', 'ollama', 'qwen3.5:4b', 3200000000, 1)"
                )
            with pytest.raises(EmergencyStopActiveError):
                await gov.execute_chat(model_id="ollama:qwen3.5:4b", messages=[{"role": "user", "content": "hi"}])

    asyncio.run(_run())


def test_router_experimental_guard_failed_strategy_avoidance_and_arena(
    nexus_config, nexus_db, hardware_monitor
) -> None:
    ensure_nexus_agents(nexus_db)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if request.url.path == "/api/chat":
            return httpx.Response(
                200,
                json={
                    "message": {"content": '{"status": "ok"}'},
                    "done": True,
                    "prompt_eval_count": 20,
                    "eval_count": 10,
                    "eval_duration": 100_000_000,
                },
            )
        return httpx.Response(200, json={"done": True})

    async def _run() -> None:
        with patch.object(hardware_monitor, "sample", return_value=_healthy_snapshot()):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                gw = OllamaGateway(client)
                gov = SharedComputeGovernor(nexus_db, hardware_monitor, gw, nexus_config.data_dir)
                router = IntelligenceRouter(nexus_db, gov)
                router.sync_models(
                    [
                        {"model_name": "larp-engineer:v1", "parameter_size": "1.5B", "disk_bytes": 1600 * 1024**2, "max_context_tokens": 8192, "capabilities": ["completion"], "is_experimental": True, "commercial_authorized": True},
                        {"model_name": "qwen3.5:4b", "parameter_size": "4.2B", "disk_bytes": 3200 * 1024**2, "max_context_tokens": 32768, "capabilities": ["completion", "tools", "thinking"], "is_thinking": True, "commercial_authorized": True},
                        {"model_name": "qwen2.5:3b", "parameter_size": "3.1B", "disk_bytes": 1900 * 1024**2, "max_context_tokens": 32768, "capabilities": ["completion"], "commercial_authorized": True},
                        {"model_name": "qwen3:0.6b", "parameter_size": "751.63M", "disk_bytes": 522 * 1024**2, "max_context_tokens": 40960, "capabilities": ["completion", "tools", "thinking"], "is_thinking": True, "commercial_authorized": True},
                        {"model_name": "nomic-embed-text:latest", "parameter_size": "137M", "disk_bytes": 274 * 1024**2, "max_context_tokens": 2048, "capabilities": ["embedding"], "is_embedding": True, "commercial_authorized": True},
                    ]
                )
                # Tiny unmeasured <1.5B model must not steal primary reasoning roles over 3B/4B models
                unmeasured_athena = router.select_model("advanced_reasoning", agent_id="agent_athena")
                assert unmeasured_athena.model_name == "qwen3.5:4b"

                with nexus_db.connect() as conn:
                    conn.execute(
                        "UPDATE model_registry SET arena_composite_score=90.0, reasoning_score=92.0, auditing_score=91.0 WHERE model_name='qwen3.5:4b'"
                    )
                    conn.execute(
                        "UPDATE model_registry SET arena_composite_score=24.0, planning_score=100.0 WHERE model_name='qwen2.5:3b'"
                    )
                    conn.execute(
                        "UPDATE model_registry SET arena_composite_score=74.0, coding_score=91.0 WHERE model_name='larp-engineer:v1'"
                    )

                # Experimental model cannot serve ATHENA or ARGUS; measured 3B beats unmeasured 0.6B
                c_athena = router.select_model("advanced_reasoning", agent_id="agent_athena")
                assert c_athena.model_name == "qwen3.5:4b"
                c_argus = router.select_model("independent_auditing", agent_id="agent_argus")
                assert c_argus.model_name == "qwen3.5:4b"

                # Repeated failure avoids same unsuitable model and picks 3B over tiny 0.6B
                router.record_strategy_outcome("sig_fail_1", "ollama:qwen3.5:4b", False, "TIMEOUT")
                router.record_strategy_outcome("sig_fail_1", "ollama:qwen3.5:4b", False, "TIMEOUT")
                c_fallback = router.select_model("advanced_reasoning", task_signature="sig_fail_1")
                assert c_fallback.model_name == "qwen2.5:3b"

                # Arena suite integrity + 13 capabilities + deterministic sandbox verification
                refs = _reference_arena_outputs()
                assert len(FROZEN_ARENA_TASKS) == 13
                assert [t["capability"] for t in FROZEN_ARENA_TASKS] == list(CAPABILITIES_13)
                for task in FROZEN_ARENA_TASKS:
                    ok, detail = verify_task_output(task, refs[task["task_id"]])
                    assert ok, f"{task['task_id']} failed: {detail}"
                    bad_ok, _ = verify_task_output(task, "garbage invalid output")
                    assert bad_ok is False

                arena = ModelArena(nexus_db, gov, router)
                suites = arena.list_suites()
                assert suites[0]["suite_sha256"] == FROZEN_SUITE_SHA256
                assert suites[0]["integrity_ok"] is True

                def mock_runner(task: dict, model_name: str) -> tuple[str, dict]:
                    tid = task["task_id"]
                    out = "{}" if (model_name == "larp-engineer:v1" and tid in {"t01_logical_reasoning", "t10_independent_code_review"}) else refs[tid]
                    return out, {"prompt_eval_count": 35, "eval_count": 55, "tokens_per_sec": 42.0, "latency_ms": 800.0}

                run_summary = await arena.run_suite(
                    NEXUS_ARENA_V1_ID,
                    ["qwen3.5:4b", "larp-engineer:v1"],
                    use_live_ollama=False,
                    mock_runner=mock_runner,
                )
                assert len(run_summary["runs"]) == 2
                comp = arena.compare_models(NEXUS_ARENA_V1_ID)
                assert comp["rankings"][0]["composite_score"] >= comp["rankings"][1]["composite_score"]

    asyncio.run(_run())
