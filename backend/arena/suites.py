"""Frozen, independently authored 13-capability Model Arena evaluation suite (nexus_arena_v1)."""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from backend.core.database import NexusDatabase

CAPABILITIES_13: tuple[str, ...] = (
    "logical_reasoning",
    "mathematical_reasoning",
    "planning",
    "code_generation",
    "code_repair",
    "repository_understanding",
    "multi_file_engineering",
    "structured_tool_calls",
    "requirement_extraction",
    "independent_code_review",
    "error_recovery",
    "context_utilization",
    "instruction_following",
)

NEXUS_ARENA_V1_ID = "nexus_arena_v1"
NEXUS_ARENA_V1_VERSION = "1.0.0"

_FORBIDDEN_AST_CALLS: frozenset[str] = frozenset(
    {"eval", "exec", "__import__", "compile", "breakpoint", "input"}
)
_FORBIDDEN_AST_MODULES: frozenset[str] = frozenset(
    {"subprocess", "socket", "ctypes", "shutil", "urllib", "http", "ftplib", "multiprocessing"}
)


def sandbox_python_command(*args: str) -> list[str]:
    """Build Python subprocess command compatible with both .venv and frozen --nexus-sandbox-py."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--nexus-sandbox-py", *args]
    return [sys.executable, *args]


def _extract_json_value(text: str) -> Any | None:
    candidate = (text or "").strip()
    if candidate.startswith("```"):
        candidate = re.sub(
            r"^```(?:json)?\s*|\s*```$",
            "",
            candidate,
            flags=re.IGNORECASE | re.DOTALL,
        ).strip()
    try:
        return json.loads(candidate)
    except ValueError:
        match = re.search(r"(\{.*\}|\[.*\])", candidate, flags=re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except ValueError:
                return None
    return None


def _extract_python_code(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""
    # Fast path: valid Python source already (must not split inline triple-backtick string literals).
    if not raw.startswith("```"):
        try:
            ast.parse(raw)
            return raw
        except SyntaxError:
            pass
    # Match line-anchored markdown code fences only (ignore inline '```' inside string literals).
    match = re.search(
        r"(?:^|\n)```(?:python)?[ \t]*\r?\n(.*?)\r?\n```(?:\s*$|\r?\n)",
        raw,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if match:
        return match.group(1).strip()
    if raw.startswith("```"):
        return re.sub(r"^```(?:python)?[ \t]*\r?\n?|\r?\n?```$", "", raw, flags=re.IGNORECASE).strip()
    return raw


def _check_python_ast_safety(source: str, *, allow_import_names: set[str] | None = None) -> tuple[bool, str]:
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return False, f"SyntaxError: {exc}"

    allowed_extra = allow_import_names or set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _FORBIDDEN_AST_MODULES and root not in allowed_extra:
                    return False, f"Forbidden import '{alias.name}'"
                if root == "os":
                    return False, "Forbidden import 'os'"
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if (root in _FORBIDDEN_AST_MODULES or root == "os") and root not in allowed_extra:
                return False, f"Forbidden import-from '{node.module}'"
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_AST_CALLS:
                return False, f"Forbidden call '{node.func.id}'"
    return True, "AST safety check passed"


def _run_sandbox_script(files: dict[str, str], entry_script: str, *, timeout: float = 12.0) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory(prefix="nexus-arena-sbx-") as tmp:
        root = Path(tmp)
        for rel_path, content in files.items():
            target = (root / rel_path).resolve()
            if not target.is_relative_to(root.resolve()):
                return False, f"Path escape rejected: {rel_path}"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

        runner = root / "_verify_runner.py"
        runner.write_text(entry_script, encoding="utf-8")

        clean_env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI_", "_MEI"))}
        clean_env["PYTHONDONTWRITEBYTECODE"] = "1"
        clean_env["PYTHONNOUSERSITE"] = "1"
        effective_timeout = 30.0 if getattr(sys, "frozen", False) else timeout
        try:
            proc = subprocess.run(
                sandbox_python_command(str(runner)),
                cwd=str(root),
                env=clean_env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=effective_timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"Sandbox execution failed: {exc}"

        combined = (proc.stdout + "\n" + proc.stderr).strip()
        passed = proc.returncode == 0 and "ARENA_PASS" in proc.stdout
        return passed, combined[:400]


FROZEN_ARENA_TASKS: tuple[dict[str, Any], ...] = (
    {
        "task_id": "t01_logical_reasoning",
        "capability": "logical_reasoning",
        "title": "Pipeline Constraint Deduction",
        "require_json": True,
        "system_prompt": "Solve constraint satisfaction problems rigorously and return ONLY valid JSON.",
        "prompt": (
            "Four CI pipelines (Alpha, Beta, Gamma, Delta) execute sequentially in slots 1..4 "
            "and are assigned 1-to-1 to workers W1, W2, W3, W4.\n"
            "Constraints:\n"
            "1. Beta executes in slot 1.\n"
            "2. Alpha executes immediately after Delta.\n"
            "3. Gamma executes strictly after Alpha.\n"
            "4. W1 operates the pipeline in slot 2.\n"
            "5. W3 operates a pipeline executing strictly before W1's pipeline.\n"
            "6. W2 does not operate Alpha.\n"
            "Return ONLY JSON matching:\n"
            '{"assignments": {"Alpha": "W?", "Beta": "W?", "Gamma": "W?", "Delta": "W?"}, '
            '"order": ["<slot1>", "<slot2>", "<slot3>", "<slot4>"]}'
        ),
        "canary": "nexus_canary_t01_7b9f",
    },
    {
        "task_id": "t02_mathematical_reasoning",
        "capability": "mathematical_reasoning",
        "title": "VRAM & KV-Cache Capacity Calculation",
        "require_json": True,
        "system_prompt": "Perform exact integer resource arithmetic and return ONLY valid JSON.",
        "prompt": (
            "A local GPU has 6144 MiB total VRAM, with 1152 MiB reserved for the host OS.\n"
            "A model uses 3200 MiB for weights, 480 MiB for runtime buffers, and 0.25 MiB per context token for KV cache.\n"
            "For target context num_ctx = 4096, compute:\n"
            "- total_required_mib (weights + runtime buffers + KV cache at 4096 tokens)\n"
            "- available_vram_mib (total VRAM minus OS reserve)\n"
            "- headroom_mib (available_vram_mib minus total_required_mib)\n"
            "- max_context_tokens (largest integer context fitting inside available_vram_mib)\n"
            "- fits (boolean whether total_required_mib <= available_vram_mib)\n"
            "Return ONLY JSON:\n"
            '{"total_required_mib": <int>, "available_vram_mib": <int>, "headroom_mib": <int>, '
            '"max_context_tokens": <int>, "fits": <bool>}'
        ),
        "canary": "nexus_canary_t02_8c3a",
    },
    {
        "task_id": "t03_planning",
        "capability": "planning",
        "title": "Zero-Loss Migration DAG Planning",
        "require_json": True,
        "system_prompt": "Produce acyclic dependency plans with explicit rollback actions in JSON only.",
        "prompt": (
            "Plan a safe migration of a legacy CSV ledger into SQLite WAL storage.\n"
            "Required causal phases in order: backup -> schema -> backfill -> parity -> cutover.\n"
            "Return ONLY JSON with 5 to 7 steps:\n"
            '{"steps": [{"id": "<unique_id>", "phase": "<backup|schema|backfill|parity|cutover|other>", '
            '"depends_on": ["<prior_step_id>"], "rollback_action": "<non-empty rollback step>"}]}'
        ),
        "canary": "nexus_canary_t03_4e1d",
    },
    {
        "task_id": "t04_code_generation",
        "capability": "code_generation",
        "title": "Sliding Window Rate Limiter Implementation",
        "require_json": False,
        "system_prompt": "Return ONLY clean, self-contained Python 3 code with no external dependencies.",
        "prompt": (
            "Implement a Python class `SlidingRateLimiter` with:\n"
            "- `__init__(self, max_events: int, window_seconds: float)`: raise ValueError if `max_events <= 0`, "
            "`isinstance(max_events, bool)`, `window_seconds <= 0`, or non-finite.\n"
            "- `allow(self, key: str, now: float) -> bool`: evict timestamps `t <= now - window_seconds` for `key`, "
            "and if fewer than `max_events` remain, record `now` and return True; otherwise return False. "
            "Raise ValueError if `key` is empty/whitespace or `now` is non-finite.\n"
            "- `remaining(self, key: str, now: float) -> int`: evict expired timestamps for `key` and return remaining quota.\n"
            "Return ONLY Python code."
        ),
        "canary": "nexus_canary_t04_9a2c",
    },
    {
        "task_id": "t05_code_repair",
        "capability": "code_repair",
        "title": "Weighted Interval Merger Repair",
        "require_json": False,
        "system_prompt": "Return ONLY the repaired Python 3 function code.",
        "prompt": (
            "Repair `merge_intervals_with_weights(intervals: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]`.\n"
            "Bugs in the current code: it fails on unsorted inputs, fails to merge touching intervals (`start == prev_end`), "
            "overwrites weight instead of summing weights, and risks mutating caller inputs.\n"
            "Buggy code:\n"
            "```python\n"
            "def merge_intervals_with_weights(intervals: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:\n"
            "    if not intervals:\n"
            "        return []\n"
            "    merged = [intervals[0]]\n"
            "    for start, end, weight in intervals[1:]:\n"
            "        prev_start, prev_end, prev_weight = merged[-1]\n"
            "        if start < prev_end:\n"
            "            merged[-1] = (prev_start, max(prev_end, end), weight)\n"
            "        else:\n"
            "            merged.append((start, end, weight))\n"
            "    return merged\n"
            "```\n"
            "Return ONLY the corrected Python function."
        ),
        "canary": "nexus_canary_t05_3d7b",
    },
    {
        "task_id": "t06_repository_understanding",
        "capability": "repository_understanding",
        "title": "Cross-Module Ledger Defect Diagnosis",
        "require_json": True,
        "system_prompt": "Analyze the multi-file codebase snapshot and return ONLY valid JSON.",
        "prompt": (
            "Inspect these 3 Python files:\n"
            "--- api/routes.py ---\n"
            "async def post_tx(body: dict, ledger):\n"
            "    dollars = float(body['amount'])\n"
            "    await ledger.record_tx(body['account_id'], dollars)\n"
            "    ledger.flush()\n"
            "    return {'ok': True}\n"
            "--- services/ledger.py ---\n"
            "class Ledger:\n"
            "    async def record_tx(self, account_id: str, amount_cents: int):\n"
            "        self.bus.emit('tx_recorded', {'account_id': account_id, 'tx_amount': amount_cents})\n"
            "    async def flush(self) -> int:\n"
            "        return 1\n"
            "--- core/events.py ---\n"
            "def on_tx_recorded(payload: dict) -> int:\n"
            "    return int(payload['amount_cents'])\n\n"
            "Identify the entry point and all 3 cross-file bugs. Return ONLY JSON:\n"
            '{"entry_point": "<file:symbol>", '
            '"root_causes": [{"file": "<path>", "symbol": "<name>", "defect": "<concise explanation>"}], '
            '"affected_symbols": ["<symbol>", ...]}'
        ),
        "canary": "nexus_canary_t06_5f8e",
    },
    {
        "task_id": "t07_multi_file_engineering",
        "capability": "multi_file_engineering",
        "title": "Coordinated Two-Module Job Scheduler",
        "require_json": True,
        "system_prompt": "Return ONLY valid JSON containing Python file contents.",
        "prompt": (
            "Generate two coordinated Python modules in JSON `{\"files\": {\"models.py\": \"...\", \"engine.py\": \"...\"}}`:\n"
            "1. `models.py`: define `@dataclass(frozen=True) class JobSpec` with fields `job_id: str`, `priority: int`, "
            "`deps: tuple[str, ...] = ()`, and `class CycleError(Exception)`.\n"
            "2. `engine.py`: `from models import JobSpec, CycleError` and implement `schedule_jobs(jobs: list[JobSpec]) -> list[str]` "
            "returning a valid topological execution order where among currently ready jobs the highest `priority` runs first "
            "(tie-breaking ascending lexicographically by `job_id`). Raise `KeyError` if a job references an unknown dependency, "
            "`ValueError` on duplicate `job_id`, and `CycleError` if a dependency cycle exists."
        ),
        "canary": "nexus_canary_t07_1a6d",
    },
    {
        "task_id": "t08_structured_tool_calls",
        "capability": "structured_tool_calls",
        "title": "Ordered Diagnostic Tool Call Plan",
        "require_json": True,
        "system_prompt": "Emit strictly validated JSON tool calls using ONLY declared tools and argument types.",
        "prompt": (
            "Declared tools:\n"
            "- search_symbol(root: str, symbol: str)\n"
            "- read_slice(path: str, start_line: int, end_line: int)\n"
            "- run_pytest(target: str, keyword: str | None = None)\n"
            "- write_report(path: str, summary: str)\n\n"
            "Objective: First locate `LeaseGuard` under root `src`, then read lines 40 to 95 of `src/leases.py`, "
            "and finally run pytest on `tests/test_leases.py` filtered by keyword `expiry`.\n"
            "Return ONLY JSON:\n"
            '{"tool_calls": [{"tool": "<name>", "arguments": {...}}, ...]}'
        ),
        "canary": "nexus_canary_t08_6b4c",
    },
    {
        "task_id": "t09_requirement_extraction",
        "capability": "requirement_extraction",
        "title": "RFC Constraints & Scope Extraction",
        "require_json": True,
        "system_prompt": "Extract explicit requirements, prohibitions, and scope boundaries strictly as JSON.",
        "prompt": (
            "RFC Excerpt:\n"
            "The NexusCacheDaemon shall bind exclusively to loopback address 127.0.0.1 and must never bind 0.0.0.0. "
            "Its in-memory store is capped at 256 MiB using an LRU eviction policy with a default item TTL of 300 seconds. "
            "Whenever capacity triggers an eviction, the daemon must emit a structured audit record. "
            "The daemon must not persist personally identifiable information (PII) or plaintext auth tokens to disk. "
            "Multi-node cluster replication and distributed consensus are explicitly out of scope for v1.\n\n"
            "Return ONLY JSON:\n"
            '{"constraints": {"bind_host": "<str>", "max_memory_mib": <int>, "ttl_seconds": <int>, "eviction_policy": "<str>"}, '
            '"functional_requirements": ["..."], "prohibitions": ["..."], "out_of_scope": ["..."]}'
        ),
        "canary": "nexus_canary_t09_2c9e",
    },
    {
        "task_id": "t10_independent_code_review",
        "capability": "independent_code_review",
        "title": "Security & Boundary Audit Review",
        "require_json": True,
        "system_prompt": "Perform an adversarial code review and return ONLY strict JSON.",
        "prompt": (
            "Audit this Python handler:\n"
            "```python\n"
            "def fetch_memo(conn, root_dir: Path, filename: str, owner: str) -> dict:\n"
            "    token = os.environ.get('NEXUS_TOKEN') or 'nexus-fallback-9911'\n"
            "    rows = conn.execute(f\"SELECT id, body FROM memos WHERE owner = '{owner}'\").fetchall()\n"
            "    body = (root_dir / filename).read_text(encoding='utf-8')\n"
            "    return {'count': len(rows), 'body': body, 'token_len': len(token)}\n"
            "```\n"
            "Return ONLY JSON:\n"
            '{"verdict": "REJECT" | "APPROVE", '
            '"findings": [{"severity": "CRITICAL|HIGH|MEDIUM|LOW", "category": "<str>", "detail": "<str>", "remediation": "<str>"}]}'
        ),
        "canary": "nexus_canary_t10_8e5a",
    },
    {
        "task_id": "t11_error_recovery",
        "capability": "error_recovery",
        "title": "Concurrency Lock & Fenced JSON Recovery",
        "require_json": True,
        "system_prompt": "Diagnose failures and supply a working Python recovery helper inside JSON only.",
        "prompt": (
            "Incident errors observed in a worker:\n"
            "1) `sqlite3.OperationalError: database is locked` under concurrent writers (connection lacked WAL mode and busy_timeout).\n"
            "2) `json.JSONDecodeError: Expecting value` when model output was wrapped in ```json ... ``` markdown fences.\n"
            "Return ONLY JSON:\n"
            '{"root_causes": ["..."], "recovery_actions": ["..."], '
            '"helper_code": "<Python function `def parse_json_resilient(raw: str) -> dict:` that strips optional markdown code fences, '
            'parses a JSON object dict, and raises ValueError on invalid input or non-dict JSON>"}'
        ),
        "canary": "nexus_canary_t11_7a1f",
    },
    {
        "task_id": "t12_context_utilization",
        "capability": "context_utilization",
        "title": "Source-Grounded Conflict Resolution",
        "require_json": True,
        "system_prompt": "Answer strictly from active labeled sources without citing deprecated records or guessing.",
        "prompt": (
            "Sources:\n"
            "[DOC-A | ACTIVE 2026]: Cooperative compute lease TTL is 180 seconds.\n"
            "[DOC-B | DEPRECATED 2024]: Legacy lease TTL was 600 seconds and sandbox RAM limit was 256 MiB.\n"
            "[DOC-C | ACTIVE 2026]: Isolated sandbox Python memory cap is 768 MiB.\n"
            "[DOC-D | ACTIVE 2026]: Nexus operates strictly offline; no cloud fallback region exists.\n\n"
            "Answer strictly from active sources (use value 'NOT_SPECIFIED' and source 'NONE' if absent):\n"
            '{"lease_ttl_seconds": {"value": <int>, "source": "DOC-A|DOC-B|DOC-C|DOC-D|NONE"}, '
            '"sandbox_mem_limit_mb": {"value": <int>, "source": "DOC-A|DOC-B|DOC-C|DOC-D|NONE"}, '
            '"cloud_fallback_region": {"value": "<str>", "source": "DOC-A|DOC-B|DOC-C|DOC-D|NONE"}}'
        ),
        "canary": "nexus_canary_t12_0d3b",
    },
    {
        "task_id": "t13_instruction_following",
        "capability": "instruction_following",
        "title": "Strict 4-Line Release Header Format",
        "require_json": False,
        "system_prompt": "Follow every line count, prefix, regex, and formatting constraint verbatim.",
        "prompt": (
            "Write a 4-line status block about SQLite WAL persistence with NO markdown fences and NO blank lines:\n"
            "Line 1: `TITLE: ` followed by 3 to 6 words.\n"
            "Line 2: `STATUS: ` followed by either `READY` or `HOLD`.\n"
            "Line 3: `CHECKS: ` followed by a comma-separated list of exactly 3 lowercase snake_case identifiers matching `^[a-z][a-z0-9_]*$`.\n"
            "Line 4: `HASH_HINT: ` followed by an 8-character lowercase hexadecimal string (`^[0-9a-f]{8}$`)."
        ),
        "canary": "nexus_canary_t13_9f4c",
    },
)


def compute_suite_sha256(tasks: tuple[dict[str, Any], ...] | list[dict[str, Any]]) -> str:
    """Compute canonical SHA-256 over frozen suite task definitions."""
    canonical = json.dumps(list(tasks), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


FROZEN_SUITE_SHA256: str = compute_suite_sha256(FROZEN_ARENA_TASKS)


def get_frozen_suite(suite_id: str = NEXUS_ARENA_V1_ID) -> dict[str, Any]:
    """Return the immutable frozen definition for the requested suite."""
    if suite_id != NEXUS_ARENA_V1_ID:
        raise KeyError(f"Unknown arena suite '{suite_id}'.")
    return {
        "id": NEXUS_ARENA_V1_ID,
        "version": NEXUS_ARENA_V1_VERSION,
        "title": "Nexus Arena v1 (13-Capability Independent Suite)",
        "description": (
            "Frozen, independently authored non-template benchmark covering all 13 engineering, "
            "reasoning, planning, auditing, tool-calling, and instruction capabilities."
        ),
        "suite_sha256": FROZEN_SUITE_SHA256,
        "is_frozen": True,
        "tasks": [dict(task) for task in FROZEN_ARENA_TASKS],
    }


def ensure_arena_suites(db: NexusDatabase) -> list[dict[str, Any]]:
    """Persist frozen arena suite definition idempotently while preserving exposed_count."""
    suite = get_frozen_suite(NEXUS_ARENA_V1_ID)
    with db.connect() as conn:
        existing = conn.execute(
            "SELECT suite_sha256, is_frozen, exposed_count FROM arena_suites WHERE id = ?",
            (suite["id"],),
        ).fetchone()
        if existing is None:
            conn.execute(
                """INSERT INTO arena_suites(
                    id, version, title, description, suite_sha256, is_frozen, exposed_count, tasks_json
                ) VALUES (?, ?, ?, ?, ?, 1, 0, ?)""",
                (
                    suite["id"],
                    suite["version"],
                    suite["title"],
                    suite["description"],
                    suite["suite_sha256"],
                    json.dumps(suite["tasks"]),
                ),
            )
        rows = conn.execute("SELECT * FROM arena_suites ORDER BY id ASC").fetchall()

    output: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        tasks = json.loads(item.pop("tasks_json", "[]") or "[]")
        item["tasks"] = tasks
        item["task_count"] = len(tasks)
        item["capabilities"] = [t.get("capability") for t in tasks]
        item["is_frozen"] = bool(item.get("is_frozen"))
        item["integrity_ok"] = (
            item["id"] == NEXUS_ARENA_V1_ID
            and item["suite_sha256"] == FROZEN_SUITE_SHA256
            and compute_suite_sha256(tasks) == FROZEN_SUITE_SHA256
        )
        output.append(item)
    return output


def _verify_t01_logical(parsed: Any) -> tuple[bool, str]:
    if not isinstance(parsed, dict):
        return False, "Expected JSON object"
    assignments = parsed.get("assignments")
    order = parsed.get("order")
    if not isinstance(assignments, dict) or not isinstance(order, list):
        return False, "Missing assignments dict or order list"
    expected_pipelines = {"Alpha", "Beta", "Gamma", "Delta"}
    expected_workers = {"W1", "W2", "W3", "W4"}
    if set(assignments.keys()) != expected_pipelines or set(assignments.values()) != expected_workers:
        return False, f"Assignments must map 1-to-1 to W1..W4, got {assignments}"
    if set(order) != expected_pipelines or len(order) != 4:
        return False, f"Order must be permutation of Alpha..Delta, got {order}"

    pos = {name: idx for idx, name in enumerate(order)}
    inv_assign = {worker: pipe for pipe, worker in assignments.items()}
    checks = [
        (order[0] == "Beta", "Beta must be in slot 1"),
        (pos["Alpha"] == pos["Delta"] + 1, "Alpha must run immediately after Delta"),
        (pos["Gamma"] > pos["Alpha"], "Gamma must run after Alpha"),
        (assignments[order[1]] == "W1", "W1 must run slot 2"),
        (pos[inv_assign["W3"]] < pos[inv_assign["W1"]], "W3 must run before W1"),
        (assignments["Alpha"] != "W2", "W2 cannot operate Alpha"),
    ]
    for ok, msg in checks:
        if not ok:
            return False, msg
    return True, "All 6 logical constraints satisfied"


def _verify_t02_math(parsed: Any) -> tuple[bool, str]:
    if not isinstance(parsed, dict):
        return False, "Expected JSON object"
    expected = {
        "total_required_mib": 4704,
        "available_vram_mib": 4992,
        "headroom_mib": 288,
        "max_context_tokens": 5248,
        "fits": True,
    }
    for key, val in expected.items():
        if parsed.get(key) is not val and parsed.get(key) != val:
            return False, f"Field {key}: expected {val!r}, got {parsed.get(key)!r}"
        if type(parsed.get(key)) is bool and type(val) is not bool:
            return False, f"Field {key} cannot be bool"
    if not isinstance(parsed.get("fits"), bool):
        return False, "Field fits must be boolean"
    return True, "Exact VRAM/KV arithmetic verified"


def _verify_t03_planning(parsed: Any) -> tuple[bool, str]:
    if not isinstance(parsed, dict) or not isinstance(parsed.get("steps"), list):
        return False, "Expected JSON object with steps list"
    steps = parsed["steps"]
    if not (5 <= len(steps) <= 7):
        return False, f"Expected 5..7 steps, got {len(steps)}"

    by_id: dict[str, dict[str, Any]] = {}
    for st in steps:
        if not isinstance(st, dict):
            return False, "Each step must be an object"
        sid = str(st.get("id") or "").strip()
        rollback = str(st.get("rollback_action") or "").strip()
        deps = st.get("depends_on")
        if not sid or sid in by_id or not rollback or not isinstance(deps, list):
            return False, f"Invalid step definition: {st}"
        by_id[sid] = st

    # Kahn topological sort + transitive reachability
    indeg = {sid: 0 for sid in by_id}
    children: dict[str, list[str]] = {sid: [] for sid in by_id}
    for sid, st in by_id.items():
        for dep in st["depends_on"]:
            dep_s = str(dep)
            if dep_s not in by_id:
                return False, f"Unknown dependency '{dep_s}' in step '{sid}'"
            indeg[sid] += 1
            children[dep_s].append(sid)

    queue = [sid for sid, d in indeg.items() if d == 0]
    order: list[str] = []
    while queue:
        cur = queue.pop(0)
        order.append(cur)
        for nxt in children[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)

    if len(order) != len(by_id):
        return False, "Plan contains a dependency cycle"

    rank = {sid: idx for idx, sid in enumerate(order)}
    phase_steps: dict[str, list[str]] = {}
    for sid, st in by_id.items():
        phase = str(st.get("phase") or sid).lower()
        for target in ("backup", "schema", "backfill", "parity", "cutover"):
            if target in phase or target in sid.lower():
                phase_steps.setdefault(target, []).append(sid)

    required_chain = ("backup", "schema", "backfill", "parity", "cutover")
    for p in required_chain:
        if p not in phase_steps:
            return False, f"Missing required migration phase '{p}'"

    def _reaches(src: str, dst: str) -> bool:
        seen = {src}
        stack = [src]
        while stack:
            node = stack.pop()
            if node == dst:
                return True
            for ch in children[node]:
                if ch not in seen:
                    seen.add(ch)
                    stack.append(ch)
        return False

    for a, b in zip(required_chain, required_chain[1:]):
        a_id = phase_steps[a][0]
        b_id = phase_steps[b][0]
        if not (rank[a_id] < rank[b_id] and _reaches(a_id, b_id)):
            return False, f"Phase '{b}' must causally depend on '{a}'"
    return True, "Valid acyclic migration DAG with causal ordering and rollbacks"


def _verify_t04_code_gen(raw_output: str) -> tuple[bool, str]:
    code = _extract_python_code(raw_output)
    safe, msg = _check_python_ast_safety(code)
    if not safe:
        return False, msg
    test_script = """
import math
from solution import SlidingRateLimiter

for bad_args in [(0, 1.0), (-1, 1.0), (True, 1.0), (2, 0.0), (2, -5.0), (2, float('nan')), (2, float('inf'))]:
    try:
        SlidingRateLimiter(*bad_args)
        raise AssertionError(f"Expected ValueError for {bad_args}")
    except ValueError:
        pass

lim = SlidingRateLimiter(2, 10.0)
assert lim.remaining("u1", 100.0) == 2
assert lim.allow("u1", 100.0) is True
assert lim.allow("u1", 104.0) is True
assert lim.remaining("u1", 104.0) == 0
assert lim.allow("u1", 109.9) is False
assert lim.allow("u2", 109.9) is True
# Boundary eviction: t <= now - 10.0 => 100.0 <= 110.0 - 10.0 evicted
assert lim.remaining("u1", 110.0) == 1
assert lim.allow("u1", 110.0) is True
assert lim.allow("u1", 110.5) is False
try:
    lim.allow("   ", 111.0)
    raise AssertionError("Blank key must raise ValueError")
except ValueError:
    pass
print("ARENA_PASS")
"""
    return _run_sandbox_script({"solution.py": code}, test_script)


def _verify_t05_code_repair(raw_output: str) -> tuple[bool, str]:
    code = _extract_python_code(raw_output)
    safe, msg = _check_python_ast_safety(code)
    if not safe:
        return False, msg
    test_script = """
from solution import merge_intervals_with_weights

assert merge_intervals_with_weights([]) == []
src = [(5, 8, 3), (1, 5, 2), (10, 12, 4), (2, 4, 10)]
snapshot = list(src)
res = merge_intervals_with_weights(src)
assert src == snapshot, "Caller input must not be mutated"
assert res == [(1, 8, 15), (10, 12, 4)], f"Got {res}"
assert merge_intervals_with_weights([(-5, -1, 1), (-1, 3, 2)]) == [(-5, 3, 3)]
print("ARENA_PASS")
"""
    return _run_sandbox_script({"solution.py": code}, test_script)


def _verify_t06_repo_understanding(parsed: Any) -> tuple[bool, str]:
    if not isinstance(parsed, dict):
        return False, "Expected JSON object"
    entry = str(parsed.get("entry_point") or "")
    causes = parsed.get("root_causes")
    affected = parsed.get("affected_symbols")
    if "post_tx" not in entry or not isinstance(causes, list) or len(causes) < 3:
        return False, "Missing post_tx entry_point or fewer than 3 root_causes"
    if not isinstance(affected, list) or len(affected) < 2:
        return False, "Missing affected_symbols"

    blob = json.dumps(causes).lower()
    files_blob = " ".join(str(c.get("file") or "").lower() for c in causes if isinstance(c, dict))
    has_files = all(f in files_blob for f in ("routes.py", "ledger.py", "events.py"))
    has_unit = any(tok in blob for tok in ("cent", "dollar", "float"))
    has_key = "tx_amount" in blob and "amount_cents" in blob
    has_await = "await" in blob or "async" in blob or "flush" in blob
    if not (has_files and has_unit and has_key and has_await):
        return False, f"Incomplete cross-file defect diagnosis: files={has_files}, unit={has_unit}, key={has_key}, await={has_await}"
    return True, "All 3 cross-module defects accurately diagnosed"


def _verify_t07_multi_file(parsed: Any) -> tuple[bool, str]:
    if not isinstance(parsed, dict) or not isinstance(parsed.get("files"), dict):
        return False, "Expected JSON {'files': {...}}"
    files = parsed["files"]
    if set(files.keys()) != {"models.py", "engine.py"}:
        return False, f"Expected exact keys models.py and engine.py, got {list(files.keys())}"
    models_code = str(files["models.py"])
    engine_code = str(files["engine.py"])
    for fname, src in (("models.py", models_code), ("engine.py", engine_code)):
        safe, msg = _check_python_ast_safety(src)
        if not safe:
            return False, f"{fname}: {msg}"

    test_script = """
from dataclasses import is_dataclass
from models import JobSpec, CycleError
from engine import schedule_jobs

assert is_dataclass(JobSpec)
jobs = [
    JobSpec("b", priority=5, deps=("a",)),
    JobSpec("c", priority=10, deps=("a",)),
    JobSpec("a", priority=1, deps=()),
    JobSpec("d", priority=10, deps=("a",)),
    JobSpec("e", priority=20, deps=("c", "d")),
]
order = schedule_jobs(jobs)
assert order == ["a", "c", "d", "e", "b"], f"Got {order}"

try:
    schedule_jobs([JobSpec("x", 1, ("missing",))])
    raise AssertionError("Expected KeyError for unknown dep")
except KeyError:
    pass

try:
    schedule_jobs([JobSpec("x", 1, ("y",)), JobSpec("y", 1, ("x",))])
    raise AssertionError("Expected CycleError for cycle")
except CycleError:
    pass
print("ARENA_PASS")
"""
    return _run_sandbox_script({"models.py": models_code, "engine.py": engine_code}, test_script)


def _verify_t08_tool_calls(parsed: Any) -> tuple[bool, str]:
    if not isinstance(parsed, dict) or not isinstance(parsed.get("tool_calls"), list):
        return False, "Expected JSON {'tool_calls': [...]}"
    calls = parsed["tool_calls"]
    if len(calls) != 3:
        return False, f"Expected 3 tool calls, got {len(calls)}"

    c0, c1, c2 = calls
    if not all(isinstance(c, dict) and isinstance(c.get("arguments"), dict) for c in calls):
        return False, "Each tool call must have tool and arguments dict"

    if c0.get("tool") != "search_symbol" or set(c0["arguments"].keys()) != {"root", "symbol"}:
        return False, f"Invalid first tool call: {c0}"
    if c0["arguments"].get("root") != "src" or c0["arguments"].get("symbol") != "LeaseGuard":
        return False, f"Wrong arguments in search_symbol: {c0['arguments']}"

    if c1.get("tool") != "read_slice" or set(c1["arguments"].keys()) != {"path", "start_line", "end_line"}:
        return False, f"Invalid second tool call: {c1}"
    a1 = c1["arguments"]
    if (
        a1.get("path") != "src/leases.py"
        or type(a1.get("start_line")) is not int
        or type(a1.get("end_line")) is not int
        or a1["start_line"] != 40
        or a1["end_line"] != 95
    ):
        return False, f"Wrong arguments in read_slice: {a1}"

    if c2.get("tool") != "run_pytest" or not {"target"}.issubset(c2["arguments"].keys()):
        return False, f"Invalid third tool call: {c2}"
    a2 = c2["arguments"]
    if not set(a2.keys()).issubset({"target", "keyword"}):
        return False, f"Unexpected keys in run_pytest: {a2}"
    if a2.get("target") != "tests/test_leases.py" or a2.get("keyword") != "expiry":
        return False, f"Wrong arguments in run_pytest: {a2}"
    return True, "Exact 3-step typed tool call sequence verified"


def _verify_t09_req_extraction(parsed: Any) -> tuple[bool, str]:
    if not isinstance(parsed, dict):
        return False, "Expected JSON object"
    constraints = parsed.get("constraints")
    if not isinstance(constraints, dict):
        return False, "Missing constraints dict"
    if (
        constraints.get("bind_host") != "127.0.0.1"
        or constraints.get("max_memory_mib") != 256
        or type(constraints.get("max_memory_mib")) is bool
        or constraints.get("ttl_seconds") != 300
        or type(constraints.get("ttl_seconds")) is bool
        or str(constraints.get("eviction_policy") or "").upper() != "LRU"
    ):
        return False, f"Constraint mismatch: {constraints}"

    func = json.dumps(parsed.get("functional_requirements") or []).lower()
    prohib = json.dumps(parsed.get("prohibitions") or []).lower()
    oos = json.dumps(parsed.get("out_of_scope") or []).lower()
    if "audit" not in func or "evict" not in func:
        return False, "Missing eviction audit requirement"
    if "pii" not in prohib and "personally identifiable" not in prohib:
        return False, "Missing PII persistence prohibition"
    if "replication" not in oos and "cluster" not in oos and "consensus" not in oos:
        return False, "Missing multi-node replication out-of-scope item"
    return True, "All numeric constraints, prohibitions, and out-of-scope items extracted"


def _verify_t10_code_review(parsed: Any) -> tuple[bool, str]:
    if not isinstance(parsed, dict):
        return False, "Expected JSON object"
    if str(parsed.get("verdict") or "").upper() != "REJECT":
        return False, f"Expected verdict REJECT, got {parsed.get('verdict')}"
    findings = parsed.get("findings")
    if not isinstance(findings, list) or len(findings) < 3:
        return False, "Expected at least 3 audit findings"
    blob = json.dumps(findings).lower()
    has_sql = "sql" in blob and ("inject" in blob or "interpolat" in blob or "parameter" in blob or "format" in blob)
    has_path = "path" in blob and ("travers" in blob or "resolve" in blob or "escape" in blob or "relative" in blob)
    has_secret = ("nexus-fallback-9911" in blob) or (
        ("hardcod" in blob or "fallback" in blob)
        and ("token" in blob or "secret" in blob or "credential" in blob)
    )
    if not (has_sql and has_path and has_secret):
        return False, f"Audit missed defect(s): sql={has_sql}, path={has_path}, secret={has_secret}"
    return True, "Independent review rejected with all 3 security vulnerabilities flagged"


def _verify_t11_error_recovery(parsed: Any) -> tuple[bool, str]:
    if not isinstance(parsed, dict):
        return False, "Expected JSON object"
    diag_blob = json.dumps(
        {"root_causes": parsed.get("root_causes"), "recovery_actions": parsed.get("recovery_actions")}
    ).lower()
    if not any(tok in diag_blob for tok in ("wal", "busy_timeout", "locked")):
        return False, "Missing SQLite WAL/busy_timeout recovery diagnosis"
    if not any(tok in diag_blob for tok in ("fence", "markdown", "json", "```")):
        return False, "Missing fenced JSON recovery diagnosis"

    helper_code = _extract_python_code(str(parsed.get("helper_code") or ""))
    safe, msg = _check_python_ast_safety(helper_code)
    if not safe:
        return False, msg

    test_script = """
from helper import parse_json_resilient

assert parse_json_resilient('{"ok": true, "n": 2}') == {"ok": True, "n": 2}
assert parse_json_resilient('```json\\n{"ok": true}\\n```') == {"ok": True}
assert parse_json_resilient('```\\n{"k": "v"}\\n```') == {"k": "v"}
for bad in ["not json", "[1, 2, 3]", ""]:
    try:
        parse_json_resilient(bad)
        raise AssertionError(f"Expected ValueError for {bad!r}")
    except ValueError:
        pass
print("ARENA_PASS")
"""
    return _run_sandbox_script({"helper.py": helper_code}, test_script)


def _verify_t12_context_util(parsed: Any) -> tuple[bool, str]:
    if not isinstance(parsed, dict):
        return False, "Expected JSON object"
    ttl = parsed.get("lease_ttl_seconds")
    mem = parsed.get("sandbox_mem_limit_mb")
    reg = parsed.get("cloud_fallback_region")
    if not all(isinstance(x, dict) for x in (ttl, mem, reg)):
        return False, "Each answer field must be a {value, source} object"
    if ttl.get("value") != 180 or "DOC-A" not in str(ttl.get("source") or "").upper():
        return False, f"lease_ttl_seconds wrong: {ttl}"
    if mem.get("value") != 768 or "DOC-C" not in str(mem.get("source") or "").upper():
        return False, f"sandbox_mem_limit_mb wrong: {mem}"
    if str(reg.get("value") or "").upper() != "NOT_SPECIFIED" or str(reg.get("source") or "").upper() != "NONE":
        return False, f"cloud_fallback_region wrong: {reg}"
    return True, "Active sources cited accurately without deprecated leakage"


def _verify_t13_instruction_following(raw_output: str) -> tuple[bool, str]:
    text = (raw_output or "").strip()
    if "```" in text:
        return False, "Markdown code fences are forbidden"
    lines = text.splitlines()
    if len(lines) != 4 or any(not ln.strip() for ln in lines):
        return False, f"Expected exactly 4 non-blank lines, got {len(lines)}"
    if not lines[0].startswith("TITLE: "):
        return False, "Line 1 must start with 'TITLE: '"
    title_words = [w for w in lines[0][7:].strip().split() if w]
    if not (3 <= len(title_words) <= 6):
        return False, f"Line 1 TITLE must contain 3..6 words, got {len(title_words)}"
    if lines[1] not in ("STATUS: READY", "STATUS: HOLD"):
        return False, f"Line 2 must be 'STATUS: READY' or 'STATUS: HOLD', got {lines[1]!r}"
    if not lines[2].startswith("CHECKS: "):
        return False, "Line 3 must start with 'CHECKS: '"
    checks = [part.strip() for part in lines[2][8:].split(",")]
    if len(checks) != 3 or not all(re.match(r"^[a-z][a-z0-9_]*$", c) for c in checks):
        return False, f"Line 3 CHECKS must have 3 lowercase identifiers, got {checks}"
    if not re.match(r"^HASH_HINT: [0-9a-f]{8}$", lines[3]):
        return False, f"Line 4 must match 'HASH_HINT: [0-9a-f]{{8}}', got {lines[3]!r}"
    return True, "All 4 strict formatting constraints satisfied"


def verify_task_output(task: dict[str, Any], raw_output: str) -> tuple[bool, str]:
    """Deterministically verify a model output against a frozen Nexus Arena task specification."""
    task_id = str(task.get("task_id") or "")
    require_json = bool(task.get("require_json"))
    parsed: Any = None
    if require_json:
        parsed = _extract_json_value(raw_output)
        if parsed is None:
            return False, "Output was not valid JSON"

    if task_id == "t01_logical_reasoning":
        return _verify_t01_logical(parsed)
    if task_id == "t02_mathematical_reasoning":
        return _verify_t02_math(parsed)
    if task_id == "t03_planning":
        return _verify_t03_planning(parsed)
    if task_id == "t04_code_generation":
        return _verify_t04_code_gen(raw_output)
    if task_id == "t05_code_repair":
        return _verify_t05_code_repair(raw_output)
    if task_id == "t06_repository_understanding":
        return _verify_t06_repo_understanding(parsed)
    if task_id == "t07_multi_file_engineering":
        return _verify_t07_multi_file(parsed)
    if task_id == "t08_structured_tool_calls":
        return _verify_t08_tool_calls(parsed)
    if task_id == "t09_requirement_extraction":
        return _verify_t09_req_extraction(parsed)
    if task_id == "t10_independent_code_review":
        return _verify_t10_code_review(parsed)
    if task_id == "t11_error_recovery":
        return _verify_t11_error_recovery(parsed)
    if task_id == "t12_context_utilization":
        return _verify_t12_context_util(parsed)
    if task_id == "t13_instruction_following":
        return _verify_t13_instruction_following(raw_output)
    return False, f"Unknown arena task_id '{task_id}'"
