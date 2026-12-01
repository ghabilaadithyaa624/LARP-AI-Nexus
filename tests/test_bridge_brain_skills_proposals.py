from __future__ import annotations

from pathlib import Path
import sqlite3

import pytest

from backend.agents.registry import ensure_nexus_agents
from backend.brain.obsidian import LIFECYCLE_STATES, NEXUS_BRAIN_FOLDERS, NexusBrain
from backend.bridge.corporation import CorporationBridge
from backend.intelligence.failure_engine import FAILURE_CLASSES, FailureIntelligenceEngine
from backend.intelligence.proposals import ProposalEngine
from backend.intelligence.research_lab import ResearchLaboratory
from backend.intelligence.skill_factory import INITIAL_16_SKILLS, SkillFactory
from backend.intelligence.training_lab import TrainingLaboratory
from backend.security.policy import ApprovalEngine, LeastPrivilegePolicy
from backend.security.sandbox import PolicyDeniedError


def test_corporation_readonly_bridge_and_controlled_export(nexus_config, nexus_db, temp_nexus_dirs) -> None:
    ensure_nexus_agents(nexus_db)
    bridge = CorporationBridge(nexus_db, nexus_config)
    disc = bridge.discover_corporation()
    assert disc["corp_db_exists"] is True
    assert disc["corp_db_user_version"] == 10

    imp = bridge.import_evidence(include_source_snapshot=False)
    assert imp["projects_imported"] == 1
    assert imp["evals_imported"] >= 1

    # Verify Corp DB was NOT modified
    ro = sqlite3.connect(temp_nexus_dirs["corp_data"].joinpath("workspace.sqlite3").as_uri() + "?mode=ro", uri=True)
    assert ro.execute("SELECT status FROM projects WHERE id='proj_b9cd9918bf'").fetchone()[0] == "FAILED"
    ro.close()

    # Controlled export requires Founder approval nonce
    approvals = ApprovalEngine(nexus_db)
    req = approvals.create_request(
        requested_by="agent_athena",
        action_type="export_package",
        title="Export lessons package",
        description="Controlled export bundle",
        payload={"skill_count": 16},
    )
    dec = approvals.decide(req["id"], approved=True, note="Approved")
    exported = bridge.export_package(
        "skill_bundle",
        {"skill_count": 16},
        req["id"],
        dec["nonce"],
    )
    assert Path(exported["json_path"]).is_file()
    assert Path(exported["markdown_path"]).is_file()


def test_obsidian_brain_11_folders_lifecycle_and_no_weight_claim(nexus_config, nexus_db) -> None:
    brain = NexusBrain(nexus_db, nexus_config)
    for folder in NEXUS_BRAIN_FOLDERS:
        assert (brain.vault_root / folder).is_dir()

    sync_res = brain.index_corporation_brain_readonly()
    assert sync_res["indexed"] == 2
    assert sync_res["flagged_disputed"] == 1
    assert sync_res["approved_indexed"] == 1

    note = brain.write_note(
        "50_Verified_Solutions",
        "json-dup-key-hook",
        "Use object_pairs_hook for Duplicate JSON Keys",
        "Always pass object_pairs_hook to json.loads; see [[ADR-001]].",
        lifecycle_state="Candidate",
        provenance="mission:NEXUS-001",
        modifies_model_weights=False,
    )
    assert note["modifies_model_weights"] is False
    assert note["lifecycle_state"] == "Candidate"
    note_md = (brain.vault_root / note["rel_path"]).read_text(encoding="utf-8")
    assert "modifies_model_weights: false" in note_md
    assert "[[ADR-001]]" in note_md

    # Lifecycle transition across required states
    for st in ("Review required", "Verified", "Approved"):
        assert st in LIFECYCLE_STATES
        updated = brain.transition_state(note["id"], st, actor="agent_argus", reason="Checked")
        assert updated["lifecycle_state"] == st

    # Disputed notes excluded from default retrieval unless explicitly requested
    default_hits = brain.search_notes("core-only pytest", mode="fts")
    assert all(h["lifecycle_state"] != "Disputed" for h in default_hits)
    all_hits = brain.search_notes("core-only pytest", mode="fts", lifecycle_filter="ALL")
    assert any(h["lifecycle_state"] == "Disputed" for h in all_hits)


def test_failure_engine_research_lab_and_16_skills(nexus_config, nexus_db) -> None:
    ensure_nexus_agents(nexus_db)
    policy = LeastPrivilegePolicy(nexus_db)

    fe = FailureIntelligenceEngine(nexus_db, nexus_config)
    assert len(FAILURE_CLASSES) == 14
    clf = fe.classify_failure("json.JSONDecodeError truncated output unclosed <think>")
    assert clf["primary_class"] in FAILURE_CLASSES

    # Investigate failed JSON Validator project using isolated reproduction
    inv = fe.investigate_project("proj_b9cd9918bf", use_live_llm=False)
    assert inv["reproduced_in_sandbox"] is True
    assert "object_pairs_hook" in inv["root_cause"]

    # Research Lab rejects failed candidate experiments and never marks them VERIFIED
    lab = ResearchLaboratory(nexus_db, nexus_config)
    bad_exp = lab.create_experiment(
        title="Broken candidate check",
        hypothesis="Failing candidate must not be recorded as VERIFIED",
        sources=["local_test"],
        assumptions=["python 3.12"],
        limitations=["synthetic fixture"],
        baseline_code="print('base ok')",
        candidate_code="raise RuntimeError('broken candidate')",
    )
    bad_res = lab.run_experiment(bad_exp["id"])
    assert bad_res["status"] == "FAILED"
    assert bad_res["verified_by_argus"] is False

    good_exp = lab.create_experiment(
        title="Duplicate key hook verification",
        hypothesis="object_pairs_hook catches duplicate keys whereas json.load overwrites",
        sources=["stdlib json docs"],
        assumptions=["UTF-8 JSON"],
        limitations=["dict keys only"],
        baseline_code="import json\nd = json.loads('{\"a\":1,\"a\":2}')\nassert len(d) == 2  # fails: len==1\n",
        candidate_code="import json\ndef h(p):\n  s=set()\n  for k,_ in p:\n    if k in s: raise ValueError(k)\n    s.add(k)\n  return dict(p)\ntry:\n  json.loads('{\"a\":1,\"a\":2}', object_pairs_hook=h)\n  raise AssertionError('missed')\nexcept ValueError:\n  print('CAUGHT')\n",
    )
    good_res = lab.run_experiment(good_exp["id"])
    assert good_res["status"] == "VERIFIED"
    assert good_res["verified_by_argus"] is True

    # Engineering Skill Factory: 16 categories & ARGUS independent verification
    sf = SkillFactory(nexus_db, nexus_config, policy)
    skills = sf.ensure_seed_skills()
    assert len(skills) == 16
    assert len(INITIAL_16_SKILLS) == 16

    # Non-auditor cannot verify skills
    with pytest.raises(PolicyDeniedError):
        sf.verify_skill_independently(skills[0]["id"], verifier_agent_id="agent_hephaestus")

    ver = sf.verify_skill_independently(skills[0]["id"], verifier_agent_id="agent_argus")
    assert ver["passed"] is True
    assert ver["argus_status"] == "VERIFIED"


def test_proposals_and_training_lab_safety_gates(nexus_config, nexus_db) -> None:
    ensure_nexus_agents(nexus_db)
    policy = LeastPrivilegePolicy(nexus_db)
    approvals = ApprovalEngine(nexus_db)

    pe = ProposalEngine(nexus_db, nexus_config, policy, approvals)
    # Protected governance/security files cannot be modified by proposals
    with pytest.raises(PolicyDeniedError):
        pe.create_proposal(
            proposer_agent_id="agent_hephaestus",
            title="Disable security checks",
            source_version="1.2.1",
            source_commit="HEAD",
            problem_statement="Bypass",
            evidence=["none"],
            affected_files=["backend/lcie/governance.py"],
            proposed_diff="# bypass",
            candidate_edits={},
            expected_benefits="none",
            regression_risks="critical",
            rollback_instructions="revert",
        )

    # Valid proposal verified by ARGUS (non-proposer) in isolated worktree -> Founder approval -> Staged -> Rollback
    prop = pe.create_proposal(
        proposer_agent_id="agent_hephaestus",
        title="Add duplicate key guard helper",
        source_version="1.2.1",
        source_commit="59ba9dc",
        problem_statement="json.load silently collapses duplicate keys",
        evidence=["proj_b9cd9918bf"],
        affected_files=["src/json_guard.py", "tests/test_json_guard.py"],
        proposed_diff="",
        candidate_edits={
            "src/json_guard.py": "import json\ndef parse_strict(s: str):\n    def hook(p):\n        seen = set()\n        for k, _ in p:\n            if k in seen: raise ValueError(k)\n            seen.add(k)\n        return dict(p)\n    return json.loads(s, object_pairs_hook=hook)\n",
            "tests/test_json_guard.py": "import pytest\nfrom src.json_guard import parse_strict\ndef test_dup():\n    with pytest.raises(ValueError): parse_strict('{\"a\":1,\"a\":2}')\n",
        },
        expected_benefits="Deterministic duplicate key rejection",
        regression_risks="Low",
        rollback_instructions="git revert HEAD -- src/json_guard.py tests/test_json_guard.py",
        test_targets=["tests/test_json_guard.py"],
    )
    # Proposer cannot verify own proposal
    with pytest.raises(PolicyDeniedError):
        pe.verify_proposal_isolated(prop["id"], verifier_agent_id="agent_hephaestus")

    verified = pe.verify_proposal_isolated(prop["id"], verifier_agent_id="agent_argus")
    assert verified["status"] == "VERIFIED_ISOLATED"
    assert verified["test_results"]["passed"] is True

    req_res = pe.request_founder_approval(prop["id"], requested_by="agent_athena")
    apr_id = req_res["approval"]["id"]
    dec = approvals.decide(apr_id, approved=True, note="Ship package")
    staged = pe.approve_and_stage_package(prop["id"], apr_id, dec["nonce"], actor="founder")
    assert staged["status"] == "APPROVED_STAGED"
    assert Path(staged["export_package_path"]).is_dir()

    rolled_back = pe.rollback_package(prop["id"], actor="founder")
    assert rolled_back["status"] == "ROLLED_BACK"

    # Training Lab: requires gap analysis before planning, blocks sensitive datasets, enforces disjoint splits
    tl = TrainingLaboratory(nexus_db, nexus_config, approvals, policy)
    with pytest.raises(PolicyDeniedError):
        tl.prepare_dataset(
            "leaked_secret_ds",
            [
                {"instruction": "a", "output": "api_key=sk-live-secret1234567890"},
                {"instruction": "b", "output": "ok"},
                {"instruction": "c", "output": "ok"},
            ],
        )

    ds = tl.prepare_dataset(
        "clean_sft_v1",
        [
            {"family": "json_parsing", "instruction": "Write a strict JSON parser that raises on duplicate keys", "output": "def parse_strict(s): return s"},
            {"family": "cli_errors", "instruction": "Build an argparse CLI entrypoint with stderr exit validation", "output": "def cli_main(argv): return 0"},
            {"family": "sqlite_wal", "instruction": "Implement a SQLite WAL persistence helper with busy timeout", "output": "def open_wal(p): return p"},
            {"family": "json_parsing", "instruction": "Write a strict JSON parser that raises on duplicate keys", "output": "def parse_strict(s): return s"},  # duplicate removed
        ],
    )
    assert ds["example_count"] == 3
    assert ds["metadata"]["overlap_count"] == 0

    with pytest.raises(ValueError):
        tl.plan_training_job(
            experiment_name="too_early",
            dataset_id=ds["id"],
            base_model="larp-engineer:v1",
            method="QLoRA",
        )

    gaps = tl.analyze_specialist_gaps("larp-engineer:v1")
    assert gaps["id"]
    job = tl.plan_training_job(
        experiment_name="targeted_repair_qlora",
        dataset_id=ds["id"],
        base_model="larp-engineer:v1",
        method="QLoRA",
    )
    assert job["status"] == "PENDING_APPROVAL"
