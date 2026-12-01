from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.core.config import NexusConfig
from backend.core.database import NexusDatabase
from backend.hardware.monitor import HardwareMonitor
from backend.security.vault import MemoryVault


@pytest.fixture
def temp_nexus_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Create completely isolated temporary directories for Nexus and synthetic Corp fixtures."""
    monkeypatch.setenv("NEXUS_ISOLATED_LEASE", "1")
    data_dir = tmp_path / "LARP AI Nexus"
    corp_repo = tmp_path / "corp_repo_fixture"
    corp_data = tmp_path / "LARP AI OS"
    corp_brain = corp_data / "LARP-Corporation-Brain"

    data_dir.mkdir(parents=True, exist_ok=True)
    corp_repo.mkdir(parents=True, exist_ok=True)
    corp_data.mkdir(parents=True, exist_ok=True)
    corp_brain.mkdir(parents=True, exist_ok=True)

    # Minimal synthetic Corporation SQLite DB fixture
    corp_db = corp_data / "workspace.sqlite3"
    conn = sqlite3.connect(corp_db)
    conn.executescript(
        """
        PRAGMA user_version = 10;
        CREATE TABLE projects (
            id TEXT PRIMARY KEY, slug TEXT, name TEXT, objective TEXT,
            workspace_root TEXT, obsidian_vault_root TEXT, is_commercial INTEGER,
            execution_profile TEXT, status TEXT, token_budget INTEGER, tokens_used INTEGER,
            final_summary TEXT, error_detail TEXT, created_at TEXT, updated_at TEXT
        );
        CREATE TABLE tasks (
            id TEXT PRIMARY KEY, project_id TEXT, title TEXT, description TEXT,
            task_class TEXT, state TEXT, assigned_employee_id TEXT, verifier_employee_id TEXT,
            attempt_count INTEGER, max_attempts INTEGER, assigned_model_id TEXT,
            failure_category TEXT, error_detail TEXT, result_summary TEXT
        );
        CREATE TABLE verification_reviews (
            id TEXT PRIMARY KEY, project_id TEXT, task_id TEXT, author_employee_id TEXT,
            verifier_employee_id TEXT, verdict TEXT, audit_status TEXT, dispute_reason TEXT
        );
        CREATE TABLE model_versions (
            id TEXT PRIMARY KEY, base_model_id TEXT, version_tag TEXT,
            ollama_model_name TEXT, status TEXT, deployment_scope TEXT,
            eval_passed INTEGER, assigned_employee_ids_json TEXT
        );
        CREATE TABLE model_eval_runs (
            id TEXT PRIMARY KEY, model_label TEXT, model_ref TEXT, model_role TEXT,
            benchmark_suite_version TEXT, example_count INTEGER,
            composite_score REAL, code_pass_rate REAL, test_pass_rate REAL,
            avg_latency_ms REAL, tokens_per_sec REAL, details_json TEXT, created_at TEXT
        );
        CREATE TABLE project_quality_reports (
            project_id TEXT PRIMARY KEY, requirement_total INTEGER, requirement_completed INTEGER,
            requirement_verified INTEGER, unit_tests_passed INTEGER, final_delivery_eligible INTEGER,
            failed_acceptance_gates_json TEXT
        );
        CREATE TABLE adaptive_failure_events (
            id TEXT PRIMARY KEY, project_id TEXT, failure_domain TEXT, evidence_summary TEXT
        );
        INSERT INTO projects VALUES (
            'proj_b9cd9918bf', 'larp-json-validator', 'LARP JSON Validator',
            'Build a local Python CLI JSON Validator with duplicate key checks.',
            '', '', 1, 'balanced', 'FAILED', 258712, 240628, '',
            'pytest failed (exit=1): Duplicate key check failed under json.load()',
            '2026-11-30T10:24:30Z', '2026-11-30T12:52:03Z'
        );
        INSERT INTO tasks VALUES (
            'tsk_90adb8bd12', 'proj_b9cd9918bf', 'Implement CLI Entry Point and Unit Tests',
            'Implement CLI JSON validator', 'coding', 'ESCALATED', 'emp_swe', 'emp_qa',
            63, 63, 'ollama:qwen3:8b', 'APPLICATION_DEFECT',
            'pytest failed (exit=1): json.load collapses duplicate keys', ''
        );
        INSERT INTO verification_reviews VALUES (
            'rev_9f9232dfee', 'proj_b9cd9918bf', 'tsk_90adb8bd12', 'emp_swe', 'emp_qa',
            'PASS', 'DISPUTED', 'v1.2.1 audit rejected truncated-JSON QA rubber-stamp'
        );
        INSERT INTO project_quality_reports VALUES (
            'proj_b9cd9918bf', 12, 0, 0, 0, 0, '["UNIT_TEST_SUITE_FAILED", "PROJECT_INCOMPLETE"]'
        );
        INSERT INTO model_eval_runs VALUES (
            'eval_dfffe66dd1ca', 'LARP Engineer v1 (Q8_0)', 'larp-engineer:v1', 'finetuned_specialist',
            'v1.2-heldout', 126, 0.9383, 0.8312, 1.0, 1996.4, 57.46,
            '{"per_category": {"sqlite_persistence": {"passed": 2, "total": 7, "pass_rate": 0.2857}}}',
            '2026-11-30T09:07:15Z'
        );
        """
    )
    conn.commit()
    conn.close()

    # Synthetic Corp brain notes (approved + disputed)
    (corp_brain / "30_Decisions_ADRs").mkdir(parents=True, exist_ok=True)
    (corp_brain / "40_Failures_Solutions").mkdir(parents=True, exist_ok=True)
    (corp_brain / "30_Decisions_ADRs" / "ADR-001.md").write_text(
        "---\ntitle: Approved WAL Standard\nstatus: APPROVED\n---\n\nAlways enable SQLite WAL mode.\n",
        encoding="utf-8",
    )
    (corp_brain / "40_Failures_Solutions" / "disputed_note.md").write_text(
        "---\ntitle: False Positive QA Review\naudit_status: DISPUTED\n---\n\nDo not trust core-only pytest.\n",
        encoding="utf-8",
    )

    # Synthetic Corp failed workspace fixture for isolated reproduction tests
    ws_json = corp_data / "workspaces" / "larp-json-validator"
    (ws_json / "src").mkdir(parents=True, exist_ok=True)
    (ws_json / "tests").mkdir(parents=True, exist_ok=True)
    (ws_json / "src" / "__init__.py").write_text("", encoding="utf-8")
    (ws_json / "src" / "main.py").write_text(
        "import json, sys\n"
        "def check_duplicate_keys(file_obj):\n"
        "    data = json.load(file_obj)\n"
        "    return False\n"
        "def main():\n"
        "    with open(sys.argv[1], 'r', encoding='utf-8') as f:\n"
        "        check_duplicate_keys(f)\n"
        "    print('Valid JSON file')\n",
        encoding="utf-8",
    )
    (ws_json / "tests" / "test_main.py").write_text(
        "import json\n"
        "def test_duplicate_keys_must_fail():\n"
        "    raw = '{\"a\": 1, \"a\": 2}'\n"
        "    parsed = json.loads(raw)\n"
        "    assert False, 'Expected duplicate key detection hook'\n",
        encoding="utf-8",
    )

    return {
        "root": tmp_path,
        "data_dir": data_dir,
        "corp_repo": corp_repo,
        "corp_data": corp_data,
        "corp_brain": corp_brain,
    }


@pytest.fixture
def nexus_config(temp_nexus_dirs: dict[str, Path]) -> NexusConfig:
    return NexusConfig(
        data_dir=temp_nexus_dirs["data_dir"],
        token="N" * 48,
        browser_origin="http://127.0.0.1:1421",
        corp_repo_dir=temp_nexus_dirs["corp_repo"],
        corp_data_dir=temp_nexus_dirs["corp_data"],
    )


@pytest.fixture
def nexus_db(nexus_config: NexusConfig) -> NexusDatabase:
    return NexusDatabase(nexus_config.db_path)


@pytest.fixture
def memory_vault() -> MemoryVault:
    return MemoryVault()


@pytest.fixture
def hardware_monitor(nexus_config: NexusConfig) -> HardwareMonitor:
    return HardwareMonitor(nexus_config.data_dir)
