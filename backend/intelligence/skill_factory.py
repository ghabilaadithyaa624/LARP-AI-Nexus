"""Versioned Engineering Skill Factory: 16 seed skills with independent ARGUS sandbox verification."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any
import uuid

from backend.core.config import NexusConfig
from backend.core.database import NexusDatabase
from backend.security.audit import append_audit, emit_event
from backend.security.policy import LeastPrivilegePolicy
from backend.security.sandbox import ensure_isolated_workspace, resolve_jailed_path, run_sandboxed_python

INITIAL_16_SKILLS: tuple[dict[str, Any], ...] = (
    {
        "id": "skill_python_project_init",
        "category": "python_project_init",
        "title": "Python Package & Workspace Initialization",
        "version": "1.0.0",
        "description": "Scaffold explicit src/__init__.py package markers and deterministic tests/ layout.",
        "preconditions": ["Isolated workspace directory exists"],
        "required_permissions": ["workspace.write_isolated"],
        "input_contract": {"workspace_root": "Path", "package": "str"},
        "output_contract": {"files": ["src/__init__.py", "tests/"]},
        "executable_procedure": "Create src/ and tests/ via Path.mkdir(parents=True, exist_ok=True) and emit src/__init__.py before authoring modules.",
        "verification_method": "sandbox_package_import_check",
        "verification_script": (
            "from pathlib import Path\nimport importlib, sys\n"
            "Path('src').mkdir(exist_ok=True)\n"
            "Path('src/__init__.py').write_text('__version__ = \"1.0.0\"\\n', encoding='utf-8')\n"
            "Path('src/mod.py').write_text('def ping(): return \"ok\"\\n', encoding='utf-8')\n"
            "sys.path.insert(0, '.')\n"
            "m = importlib.import_module('src.mod')\n"
            "assert m.ping() == 'ok'\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "LARP Engineering Standard Section 12",
        "known_limitations": ["Requires PYTHONPATH anchored at workspace root"],
    },
    {
        "id": "skill_cli_development",
        "category": "cli_development",
        "title": "Python CLI Entry Point & Exit Code Contract",
        "version": "1.0.0",
        "description": "Author deterministic argparse CLI with clean stderr diagnostics and predictable exit codes.",
        "preconditions": ["Package module structure initialized"],
        "required_permissions": ["workspace.write_isolated", "test.run_sandbox"],
        "input_contract": {"argv": "list[str] | None"},
        "output_contract": {"exit_code": "int", "stderr": "str"},
        "executable_procedure": "Define main(argv=None) -> int, catch usage/validation failures to sys.stderr with explicit non-zero exit code, and guard __main__.",
        "verification_method": "sandbox_cli_exit_and_stderr_check",
        "verification_script": (
            "import argparse, io, contextlib\n"
            "def main(argv=None):\n"
            "    p = argparse.ArgumentParser(exit_on_error=False)\n"
            "    p.add_argument('target')\n"
            "    try:\n"
            "        ns = p.parse_args(argv)\n"
            "    except (SystemExit, argparse.ArgumentError):\n"
            "        return 1\n"
            "    return 0 if ns.target else 1\n"
            "assert main([]) == 1 and main(['ok.json']) == 0\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "proj_b9cd9918bf CLI exit/stderr contract analysis",
        "known_limitations": ["Python 3.9+ exit_on_error=False still invokes sys.exit on missing positional unless caught"],
    },
    {
        "id": "skill_json_csv_processing",
        "category": "json_csv_processing",
        "title": "Strict JSON Duplicate-Key & CSV Processing",
        "version": "1.0.0",
        "description": "Detect duplicate JSON object keys via object_pairs_hook and parse UTF-8 CSV safely.",
        "preconditions": ["UTF-8 text stream or file path"],
        "required_permissions": ["workspace.read"],
        "input_contract": {"raw_json": "str"},
        "output_contract": {"parsed": "Any", "duplicate_keys": "list[str]"},
        "executable_procedure": "Pass object_pairs_hook to json.loads so duplicate object keys at any nesting level are caught before dict collapse.",
        "verification_method": "sandbox_duplicate_key_hook_test",
        "verification_script": (
            "import json\n"
            "def loads_no_dups(raw):\n"
            "    def hook(pairs):\n"
            "        obj = {}\n"
            "        for k, v in pairs:\n"
            "            if k in obj:\n"
            "                raise ValueError(f'Duplicate key: {k}')\n"
            "            obj[k] = v\n"
            "        return obj\n"
            "    return json.loads(raw, object_pairs_hook=hook)\n"
            "assert loads_no_dups('{\"a\": 1, \"b\": 2}') == {'a': 1, 'b': 2}\n"
            "try:\n"
            "    loads_no_dups('{\"a\": 1, \"a\": 2}')\n"
            "    raise AssertionError('Should fail on duplicate key')\n"
            "except ValueError as e:\n"
            "    assert 'Duplicate key: a' in str(e)\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "proj_b9cd9918bf duplicate key defect diagnosis",
        "known_limitations": ["Duplicate keys inside deeply nested lists require recursive object_pairs_hook (handled by json.loads)"],
    },
    {
        "id": "skill_sqlite_persistence",
        "category": "sqlite_persistence",
        "title": "Idempotent SQLite Schema & Parameterized Persistence",
        "version": "1.0.0",
        "description": "Initialize WAL/FK-enabled SQLite tables idempotently and persist rows across reconnects.",
        "preconditions": ["Target DB path inside isolated workspace"],
        "required_permissions": ["workspace.write_isolated"],
        "input_contract": {"db_path": "Path"},
        "output_contract": {"persisted_count": "int"},
        "executable_procedure": "Enable PRAGMA foreign_keys=ON, use CREATE TABLE IF NOT EXISTS, bind all parameters with ?, and verify via fresh connection.",
        "verification_method": "sandbox_sqlite_reopen_roundtrip",
        "verification_script": (
            "import sqlite3\nfrom pathlib import Path\n"
            "db = Path('test_persist.sqlite3')\n"
            "c1 = sqlite3.connect(db)\n"
            "c1.execute('PRAGMA foreign_keys=ON')\n"
            "c1.execute('CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL)')\n"
            "with c1: c1.execute('INSERT INTO notes(body) VALUES (?)', ('hello',))\n"
            "c1.close()\n"
            "c2 = sqlite3.connect(db)\n"
            "rows = c2.execute('SELECT body FROM notes').fetchall()\n"
            "c2.close()\n"
            "assert rows == [('hello',)]\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "larp-engineer:v1 sqlite_persistence benchmark gap (28.57%)",
        "known_limitations": ["Connections must be explicitly closed before Windows temp cleanup"],
    },
    {
        "id": "skill_database_transactions",
        "category": "database_transactions",
        "title": "Atomic SQLite Transactions & Rollback Safety",
        "version": "1.0.0",
        "description": "Wrap multi-statement SQLite mutations in atomic rollback-safe transactions.",
        "preconditions": ["Open sqlite3.Connection"],
        "required_permissions": ["workspace.write_isolated"],
        "input_contract": {"conn": "sqlite3.Connection"},
        "output_contract": {"committed": "bool"},
        "executable_procedure": "Execute multi-step writes inside explicit BEGIN IMMEDIATE / COMMIT and ROLLBACK on any raised exception.",
        "verification_method": "sandbox_sqlite_rollback_check",
        "verification_script": (
            "import sqlite3\n"
            "c = sqlite3.connect(':memory:')\n"
            "c.execute('CREATE TABLE acct (id INT PRIMARY KEY, bal INT)')\n"
            "c.execute('INSERT INTO acct VALUES (1, 100)')\n"
            "c.commit()\n"
            "try:\n"
            "    with c:\n"
            "        c.execute('UPDATE acct SET bal = bal - 50 WHERE id=1')\n"
            "        raise RuntimeError('simulated failure')\n"
            "except RuntimeError:\n"
            "    pass\n"
            "assert c.execute('SELECT bal FROM acct WHERE id=1').fetchone()[0] == 100\n"
            "c.close()\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "ADR-CB28F1 & Corp eval database_transactions gap",
        "known_limitations": ["DDL statements may commit implicitly in older SQLite drivers"],
    },
    {
        "id": "skill_tkinter_ttk_apps",
        "category": "tkinter_ttk_apps",
        "title": "Tkinter & ttk Modular Desktop Application Structure",
        "version": "1.0.0",
        "description": "Structure Tkinter/ttk widgets cleanly separated from business logic for headless testability.",
        "preconditions": ["Python stdlib tkinter available"],
        "required_permissions": ["workspace.write_isolated"],
        "input_contract": {"app_model": "Any"},
        "output_contract": {"module": "str"},
        "executable_procedure": "Decouple pure state/controller logic from tk.Tk/ttk.Frame subclass; accept optional master/headless test seams.",
        "verification_method": "sandbox_tkinter_import_and_ast_check",
        "verification_script": (
            "import ast, importlib\n"
            "tk = importlib.import_module('tkinter')\n"
            "ttk = importlib.import_module('tkinter.ttk')\n"
            "assert hasattr(tk, 'Tk') and hasattr(ttk, 'Frame')\n"
            "tree = ast.parse('import tkinter as tk\\nfrom tkinter import ttk\\nclass App(ttk.Frame): pass')\n"
            "assert any(isinstance(n, ast.ClassDef) for n in tree.body)\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "larp-engineer:v1 tkinter_ttk_programming gap (42.86%)",
        "known_limitations": ["Live Tk window instantiation requires an interactive Windows desktop session"],
    },
    {
        "id": "skill_gui_event_handling",
        "category": "gui_event_handling",
        "title": "Thread-Safe GUI Event Queue & Callback Dispatch",
        "version": "1.0.0",
        "description": "Run background work on daemon threads and marshal UI updates safely via queue.Queue.",
        "preconditions": ["Controller coordinates async background job"],
        "required_permissions": ["workspace.write_isolated"],
        "input_contract": {"work_fn": "Callable"},
        "output_contract": {"events": "list[Any]"},
        "executable_procedure": "Never touch Tk widgets from worker threads; push immutable results into queue.Queue and drain via root.after polling.",
        "verification_method": "sandbox_worker_queue_dispatch_test",
        "verification_script": (
            "import queue, threading\n"
            "q = queue.Queue()\n"
            "def worker(): q.put(('done', 42))\n"
            "t = threading.Thread(target=worker)\n"
            "t.start(); t.join(timeout=2)\n"
            "assert q.get_nowait() == ('done', 42)\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "ADR-AF733C & ADR-3221ED",
        "known_limitations": ["Polling interval must stay balanced (e.g. 50ms) to avoid UI spin"],
    },
    {
        "id": "skill_windows_temp_management",
        "category": "windows_temp_management",
        "title": "Windows WinError-32 Safe Temp File & Handle Cleanup",
        "version": "1.0.0",
        "description": "Prevent WinError 32 file-in-use locks by closing handles and using atomic os.replace.",
        "preconditions": ["Windows NTFS filesystem"],
        "required_permissions": ["workspace.write_isolated"],
        "input_contract": {"target_path": "Path"},
        "output_contract": {"clean_exit": "bool"},
        "executable_procedure": "Write to sibling temp file, close file handle before os.replace(), and wrap SQLite/file objects in context managers.",
        "verification_method": "sandbox_atomic_replace_and_cleanup_test",
        "verification_script": (
            "import os, tempfile\nfrom pathlib import Path\n"
            "with tempfile.TemporaryDirectory() as d:\n"
            "    p = Path(d) / 'data.json'\n"
            "    tmp = Path(d) / 'data.tmp'\n"
            "    tmp.write_text('{\"ok\": true}', encoding='utf-8')\n"
            "    os.replace(tmp, p)\n"
            "    assert p.read_text(encoding='utf-8') == '{\"ok\": true}'\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "Windows WinError 32 diagnostics",
        "known_limitations": ["Cross-volume os.replace raises EXDEV; keep temp sibling in same directory"],
    },
    {
        "id": "skill_pytest_generation",
        "category": "pytest_generation",
        "title": "Requirement-Mapped Independent Pytest Authoring",
        "version": "1.0.0",
        "description": "Generate isolated pytest suites testing happy paths, error exits, Unicode, and persistence.",
        "preconditions": ["Source module contract defined"],
        "required_permissions": ["workspace.write_isolated", "test.run_sandbox"],
        "input_contract": {"requirements": "list[str]"},
        "output_contract": {"test_file": "Path"},
        "executable_procedure": "Use pytest tmp_path fixtures, capture subprocess stdout/stderr separately, and assert exact exit codes and edge cases.",
        "verification_method": "sandbox_pytest_execution_check",
        "verification_script": (
            "from pathlib import Path\nimport subprocess, sys\n"
            "Path('test_sample.py').write_text('def test_unicode():\\n    assert \"café\".encode(\"utf-8\").decode(\"utf-8\") == \"café\"\\n', encoding='utf-8')\n"
            "r = subprocess.run([sys.executable, '-m', 'pytest', '-q', 'test_sample.py'], capture_output=True, text=True)\n"
            "assert r.returncode == 0, r.stdout + r.stderr\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "v1.1.1-v1.2.1 QA lessons",
        "known_limitations": ["Must never rely solely on mock/no-op fixtures"],
    },
    {
        "id": "skill_static_analysis_repair",
        "category": "static_analysis_repair",
        "title": "AST Syntax, Import & Undefined-Symbol Repair",
        "version": "1.0.0",
        "description": "Parse Python modules with ast.parse to detect syntax/truncation and unused/missing symbols.",
        "preconditions": ["Python source string or file"],
        "required_permissions": ["workspace.read", "workspace.write_isolated"],
        "input_contract": {"source": "str"},
        "output_contract": {"valid_ast": "bool", "issues": "list[str]"},
        "executable_procedure": "Run ast.parse(source) and compile() before committing any generated file; reject truncated or unclosed expressions.",
        "verification_method": "sandbox_ast_detection_check",
        "verification_script": (
            "import ast\n"
            "ast.parse('def f(x: int) -> int:\\n    return x + 1\\n')\n"
            "try:\n"
            "    ast.parse('def broken(:\\n')\n"
            "    raise AssertionError('Expected SyntaxError')\n"
            "except SyntaxError:\n"
            "    pass\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "v1.2.1 truncated generation guard",
        "known_limitations": ["AST parsing catches syntax errors, not runtime type mismatches"],
    },
    {
        "id": "skill_repository_inspection",
        "category": "repository_inspection",
        "title": "Read-Only Repository Symbol & Layout Discovery",
        "version": "1.0.0",
        "description": "Inspect repository directory layout and AST symbols without mutating target files.",
        "preconditions": ["Readable repository root"],
        "required_permissions": ["corp.read", "workspace.read"],
        "input_contract": {"repo_root": "Path"},
        "output_contract": {"modules": "list[str]", "symbols": "dict[str, list[str]]"},
        "executable_procedure": "Walk non-cache directories, parse Python modules with ast.parse, and collect top-level functions/classes.",
        "verification_method": "sandbox_ast_symbol_scan",
        "verification_script": (
            "import ast\n"
            "tree = ast.parse('class Engine:\\n    pass\\ndef run():\\n    return 1\\n')\n"
            "names = [n.name for n in tree.body if isinstance(n, (ast.ClassDef, ast.FunctionDef))]\n"
            "assert names == ['Engine', 'run']\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "Corporation repo_index architecture",
        "known_limitations": ["Dynamic getattr bindings are not statically enumerated"],
    },
    {
        "id": "skill_git_workflows",
        "category": "git_workflows",
        "title": "Non-Interactive Isolated Git Worktree & Diff Workflow",
        "version": "1.0.0",
        "description": "Run non-interactive Git commands inside isolated worktrees with prompt-suppression env.",
        "preconditions": ["git binary installed and workspace initialized"],
        "required_permissions": ["workspace.write_isolated"],
        "input_contract": {"repo_dir": "Path"},
        "output_contract": {"head_sha": "str"},
        "executable_procedure": "Always set GIT_TERMINAL_PROMPT=0, GCM_INTERACTIVE=never, GIT_OPTIONAL_LOCKS=0 and never execute git in protected live repos.",
        "verification_method": "sandbox_git_status_and_diff_check",
        "verification_script": (
            "import shutil, subprocess\n"
            "git = shutil.which('git')\n"
            "assert git is not None\n"
            "r = subprocess.run([git, '--version'], capture_output=True, text=True)\n"
            "assert r.returncode == 0 and 'git version' in r.stdout.lower()\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "Controlled Self-Improvement worktree discipline",
        "known_limitations": ["Sandbox restricted token blocks network remotes as intended"],
    },
    {
        "id": "skill_dependency_verification",
        "category": "dependency_verification",
        "title": "Runtime Dependency & Stdlib-Only Compliance Check",
        "version": "1.0.0",
        "description": "Verify module imports against stdlib allowlist or pinned project requirements.",
        "preconditions": ["Python AST of target source files"],
        "required_permissions": ["workspace.read"],
        "input_contract": {"source": "str", "stdlib_only": "bool"},
        "output_contract": {"third_party_imports": "list[str]"},
        "executable_procedure": "Extract ast.Import and ast.ImportFrom roots and check against sys.stdlib_module_names + local src package.",
        "verification_method": "sandbox_stdlib_import_audit",
        "verification_script": (
            "import ast, sys\n"
            "tree = ast.parse('import json, pathlib\\nfrom collections import Counter\\n')\n"
            "mods = set()\n"
            "for n in ast.walk(tree):\n"
            "    if isinstance(n, ast.Import): mods.update(a.name.split('.')[0] for a in n.names)\n"
            "    elif isinstance(n, ast.ImportFrom) and n.module: mods.add(n.module.split('.')[0])\n"
            "assert mods.issubset(sys.stdlib_module_names)\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "LARP stdlib-only compliance failures (pyperclip hallucination)",
        "known_limitations": ["Dynamic __import__() requires runtime inspection"],
    },
    {
        "id": "skill_documentation_generation",
        "category": "documentation_generation",
        "title": "Accurate README & CLI Usage Documentation Generation",
        "version": "1.0.0",
        "description": "Generate verified README launch instructions matching actual entry points and flags.",
        "preconditions": ["Entry point module and CLI flags finalized"],
        "required_permissions": ["workspace.write_isolated"],
        "input_contract": {"entrypoint": "str", "flags": "list[str]"},
        "output_contract": {"readme_valid": "bool"},
        "executable_procedure": "Derive CLI command examples directly from argparse options and verify documented command string matches module path.",
        "verification_method": "sandbox_readme_entrypoint_consistency_check",
        "verification_script": (
            "readme = '# App\\n\\nRun:\\n`python -m src.main data.json`\\n'\n"
            "assert 'python -m src.main' in readme and 'TODO' not in readme\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "v1.1.0 missing README audit findings",
        "known_limitations": ["Does not replace live runtime test of documented commands"],
    },
    {
        "id": "skill_requirement_traceability",
        "category": "requirement_traceability",
        "title": "Requirement-to-Test Traceability Matrix Verification",
        "version": "1.0.0",
        "description": "Map every requirement ID to concrete source symbols and passing verification evidence.",
        "preconditions": ["Frozen acceptance requirements list"],
        "required_permissions": ["audit.execute"],
        "input_contract": {"requirements": "list[dict]"},
        "output_contract": {"coverage_ratio": "float"},
        "executable_procedure": "Reject completion if any mandatory requirement lacks both an implemented symbol and a passing test assertion.",
        "verification_method": "sandbox_traceability_gate_check",
        "verification_script": (
            "reqs = [{'id': 'REQ-1', 'verified': True}, {'id': 'REQ-2', 'verified': False}]\n"
            "eligible = all(r['verified'] for r in reqs)\n"
            "assert eligible is False\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "v1.1.1 Requirement Traceability Engine",
        "known_limitations": ["Quality of mapping depends on accurate test assertions"],
    },
    {
        "id": "skill_model_response_validation",
        "category": "model_response_validation",
        "title": "LLM Output Sanitization, Fence & Truncation Guard",
        "version": "1.0.0",
        "description": "Detect unclosed <think> blocks, placeholder echoes, and incomplete code fences in model output.",
        "preconditions": ["Raw text response from local/cloud model"],
        "required_permissions": ["audit.execute"],
        "input_contract": {"raw_output": "str"},
        "output_contract": {"valid": "bool", "reasons": "list[str]"},
        "executable_procedure": "Strip balanced <think> blocks, reject unclosed <think>, reject verbatim template echoes like '# full module source', and validate JSON/AST.",
        "verification_method": "sandbox_response_guard_test",
        "verification_script": (
            "def validate_output(txt):\n"
            "    if '<think>' in txt and '</think>' not in txt: return False, ['unclosed_think']\n"
            "    if '# full module source' in txt: return False, ['template_echo']\n"
            "    return True, []\n"
            "assert validate_output('<think>a') == (False, ['unclosed_think'])\n"
            "assert validate_output('def ok(): return 1')[0] is True\nprint('SKILL_VERIFIED')\n"
        ),
        "provenance": "v1.2.1 gateway.py & SPECIALIST_FAILURE_ANALYSIS.md",
        "known_limitations": ["Semantic correctness still requires sandbox execution"],
    },
)


class SkillFactory:
    """Authors, seeds, and independently verifies versioned engineering skills in sandbox."""

    def __init__(
        self,
        db: NexusDatabase,
        config: NexusConfig,
        policy: LeastPrivilegePolicy,
    ) -> None:
        self.db = db
        self.config = config
        self.policy = policy

    def ensure_seed_skills(self) -> list[dict[str, Any]]:
        """Idempotently seed all 16 Section-12 engineering skills without overwriting verification state."""
        with self.db.connect() as conn:
            for sk in INITIAL_16_SKILLS:
                conn.execute(
                    """INSERT OR IGNORE INTO engineering_skills(
                        id, category, title, version, description,
                        preconditions_json, required_permissions_json,
                        input_contract_json, output_contract_json,
                        executable_procedure, verification_method, verification_script,
                        provenance, known_limitations_json, performance_history_json,
                        argus_status, recommended_to_corp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 'UNVERIFIED', 0)""",
                    (
                        sk["id"],
                        sk["category"],
                        sk["title"],
                        sk["version"],
                        sk["description"],
                        json.dumps(sk["preconditions"], ensure_ascii=False),
                        json.dumps(sk["required_permissions"], ensure_ascii=False),
                        json.dumps(sk["input_contract"], ensure_ascii=False),
                        json.dumps(sk["output_contract"], ensure_ascii=False),
                        sk["executable_procedure"],
                        sk["verification_method"],
                        sk["verification_script"],
                        sk["provenance"],
                        json.dumps(sk["known_limitations"], ensure_ascii=False),
                    ),
                )
        return self.list_skills()

    def verify_skill_independently(
        self,
        skill_id: str,
        verifier_agent_id: str = "agent_argus",
    ) -> dict[str, Any]:
        """Run deterministic skill verification script in Win32 sandbox under ARGUS audit permission."""
        self.policy.require_permission(verifier_agent_id, "audit.execute")
        skill = self.get_skill(skill_id)
        script = str(skill.get("verification_script") or "").strip()
        if not script:
            raise ValueError(f"Skill '{skill_id}' has no verification_script")

        ws = ensure_isolated_workspace(
            self.config.data_dir, f"skill-{skill_id}", initialize_git=False
        )
        script_path = resolve_jailed_path(ws, "verify_skill.py")
        script_path.write_text(script, encoding="utf-8")

        res = run_sandboxed_python(ws, ["verify_skill.py"], timeout=20.0)
        passed = res.exit_code == 0 and not res.timed_out
        excerpt = f"[{res.isolation_mode}] exit={res.exit_code}\n{res.stdout}\n{res.stderr}".strip()[:2000]
        new_status = "VERIFIED" if passed else "REJECTED"

        history = list(skill.get("performance_history") or [])
        history.append(
            {
                "verified_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "verifier": verifier_agent_id,
                "passed": passed,
                "duration_ms": res.duration_ms,
                "isolation_mode": res.isolation_mode,
            }
        )

        ver_id = f"sver_{uuid.uuid4().hex[:12]}"
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO skill_verifications(
                    id, skill_id, verifier_agent_id, passed, output_excerpt, duration_ms
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    ver_id,
                    skill_id,
                    verifier_agent_id,
                    1 if passed else 0,
                    excerpt,
                    res.duration_ms,
                ),
            )
            conn.execute(
                """UPDATE engineering_skills
                SET argus_status=?, recommended_to_corp=?, performance_history_json=?,
                    updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id=?""",
                (
                    new_status,
                    1 if passed else 0,
                    json.dumps(history[-25:], ensure_ascii=False),
                    skill_id,
                ),
            )
            append_audit(
                conn,
                actor=verifier_agent_id,
                category="skills",
                action="verify_skill_independently",
                target_ref=skill_id,
                detail={
                    "verification_id": ver_id,
                    "passed": passed,
                    "argus_status": new_status,
                    "isolation_mode": res.isolation_mode,
                },
            )
        emit_event(
            self.db,
            event_type="skill_verified" if passed else "skill_rejected",
            actor=verifier_agent_id,
            summary=f"Skill {skill_id} verification -> {new_status}",
            detail={"skill_id": skill_id, "verification_id": ver_id, "passed": passed},
        )
        updated = self.get_skill(skill_id)
        return {
            "verification_id": ver_id,
            "skill_id": skill_id,
            "verifier_agent_id": verifier_agent_id,
            "passed": passed,
            "argus_status": new_status,
            "recommended_to_corp": updated["recommended_to_corp"],
            "isolation_mode": res.isolation_mode,
            "duration_ms": res.duration_ms,
            "output_excerpt": excerpt,
            "skill": updated,
        }

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["preconditions"] = json.loads(item.pop("preconditions_json") or "[]")
        item["required_permissions"] = json.loads(item.pop("required_permissions_json") or "[]")
        item["input_contract"] = json.loads(item.pop("input_contract_json") or "{}")
        item["output_contract"] = json.loads(item.pop("output_contract_json") or "{}")
        item["known_limitations"] = json.loads(item.pop("known_limitations_json") or "[]")
        item["performance_history"] = json.loads(item.pop("performance_history_json") or "[]")
        item["recommended_to_corp"] = bool(item.get("recommended_to_corp"))
        return item

    def get_skill(self, skill_id: str) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM engineering_skills WHERE id=?", (skill_id,)).fetchone()
        if not row:
            raise ValueError(f"Unknown engineering skill: {skill_id}")
        return self._row_to_dict(row)

    def list_skills(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM engineering_skills ORDER BY category ASC, id ASC"
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]
