"""Training Laboratory: gap-driven analysis, PII-clean deduplicated datasets, capability probe, and approval-gated jobs."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from typing import Any
import uuid

from backend.core.config import NexusConfig
from backend.core.database import NexusDatabase
from backend.security.audit import append_audit, emit_event
from backend.security.policy import (
    ApprovalEngine,
    LeastPrivilegePolicy,
    scan_sensitive_content,
    validate_corp_target_protection,
)
from backend.security.sandbox import PolicyDeniedError

_BENCHMARK_LEAKAGE_MARKERS: tuple[str, ...] = (
    "def clamp_range(",
    "def safe_div(",
    "rollup_csv",
    "validate_ini_text",
    "parse_semver",
    "resolve_highest",
    "class ExpenseTracker",
    "class FileOrganizer",
    "parse_toml_subset",
)


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).casefold()


def _token_set(text: str) -> set[str]:
    norm = re.sub(r"['\"][^'\"]+['\"]", " <STR> ", (text or "").casefold())
    norm = re.sub(r"\b\d+\b", " <NUM> ", norm)
    return set(re.findall(r"[a-z0-9_<>]{2,}", norm))


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class TrainingLaboratory:
    """Gap-first specialist model analysis, leakage-free dataset curator, and training planner."""

    def __init__(
        self,
        db: NexusDatabase,
        config: NexusConfig,
        approvals: ApprovalEngine,
        policy: LeastPrivilegePolicy,
    ) -> None:
        self.db = db
        self.config = config
        self.approvals = approvals
        self.policy = policy

    def analyze_specialist_gaps(self, model_name: str = "larp-engineer:v1") -> dict[str, Any]:
        """Inspect imported Corporation evals + Arena results + failure investigations before planning training."""
        weak_caps: list[dict[str, Any]] = []
        failure_patterns: list[str] = []
        arena_run_id = ""

        with self.db.connect() as conn:
            eval_rows = conn.execute(
                "SELECT * FROM corp_imported_evals ORDER BY imported_at DESC"
            ).fetchall()
            arena_rows = conn.execute(
                "SELECT id, model_name, composite_score, capability_scores_json "
                "FROM arena_runs WHERE status='COMPLETED' ORDER BY created_at DESC LIMIT 20"
            ).fetchall()
            inv_rows = conn.execute(
                "SELECT source_project_id, primary_class, root_cause FROM failure_investigations ORDER BY created_at DESC LIMIT 20"
            ).fetchall()

        per_cat_seen: dict[str, float] = {}
        for er in eval_rows:
            det = json.loads(er["details_json"] or "{}")
            mref = str(er["model_ref"] or "")
            if model_name in mref or er["corp_eval_id"] in ("eval_dfffe66dd1ca", "artifact:v130_v2_experiment.json", "artifact:v121_project_benchmark.json"):
                per_cat = det.get("per_category") or {}
                for cat, stats in per_cat.items():
                    if isinstance(stats, dict):
                        pr = float(stats.get("pass_rate") or 0.0)
                        if pr < 0.85:
                            per_cat_seen[cat] = min(per_cat_seen.get(cat, 1.0), pr)
                if er["corp_eval_id"] == "artifact:v130_v2_experiment.json":
                    comp_v1 = det.get("comparison_v2_vs_v1") or {}
                    for r in comp_v1.get("blocking_reasons") or []:
                        failure_patterns.append(f"v2_regression: {r}")
                if er["corp_eval_id"] == "artifact:v121_project_benchmark.json":
                    summary = det.get("summary") or {}
                    solo = summary.get("arm_b_v1_solo") or {}
                    if solo and int(solo.get("completed") or 0) == 0:
                        failure_patterns.append(
                            f"v1_non_template_solo_gap: completed={solo.get('completed', 0)}/{solo.get('trials', 3)}"
                        )

        if not per_cat_seen and self.config.corp_db_path.is_file():
            conn_ro = sqlite3.connect(
                self.config.corp_db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5.0
            )
            conn_ro.row_factory = sqlite3.Row
            try:
                rows = conn_ro.execute(
                    "SELECT id, model_ref, details_json FROM model_eval_runs WHERE model_ref=? OR id='eval_dfffe66dd1ca'",
                    (model_name,),
                ).fetchall()
                for r in rows:
                    det = json.loads(r["details_json"] or "{}")
                    for cat, stats in (det.get("per_category") or {}).items():
                        if isinstance(stats, dict) and float(stats.get("pass_rate") or 0.0) < 0.85:
                            per_cat_seen[cat] = float(stats.get("pass_rate") or 0.0)
            except sqlite3.OperationalError:
                pass
            finally:
                conn_ro.close()

        for ar in arena_rows:
            if not arena_run_id and (model_name in str(ar["model_name"]) or not arena_run_id):
                arena_run_id = str(ar["id"])
            cap_scores = json.loads(ar["capability_scores_json"] or "{}")
            for cap, score in cap_scores.items():
                if isinstance(score, (int, float)) and float(score) < 0.75:
                    per_cat_seen[f"arena:{cap}"] = min(per_cat_seen.get(f"arena:{cap}", 1.0), float(score))

        for inv in inv_rows:
            failure_patterns.append(f"{inv['source_project_id']}:{inv['primary_class']}: {str(inv['root_cause'])[:140]}")

        weak_caps = [
            {"capability": k, "pass_rate": round(v, 4)}
            for k, v in sorted(per_cat_seen.items(), key=lambda kv: kv[1])
        ]
        if not weak_caps:
            weak_caps = [
                {"capability": "multi_file_non_template_synthesis", "pass_rate": 0.0},
                {"capability": "cli_contract_alignment", "pass_rate": 0.5},
            ]

        recommended_method = "DPO" if any("regression" in fp or "APPLICATION_DEFECTS" in fp for fp in failure_patterns) else "QLoRA"
        recommended_size = max(120, len(weak_caps) * 60)
        summary = (
            f"Gap analysis for {model_name}: {len(weak_caps)} weak capabilities, "
            f"{len(failure_patterns)} observed failure patterns; recommended {recommended_method} (~{recommended_size} examples)."
        )

        gap_id = f"gap_{uuid.uuid4().hex[:12]}"
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO training_gap_analyses(
                    id, target_model, arena_run_id, weak_capabilities_json,
                    failure_patterns_json, recommended_method, recommended_dataset_size, summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    gap_id,
                    model_name,
                    arena_run_id,
                    json.dumps(weak_caps, ensure_ascii=False),
                    json.dumps(failure_patterns[:25], ensure_ascii=False),
                    recommended_method,
                    recommended_size,
                    summary,
                ),
            )
            append_audit(
                conn,
                actor="agent_prometheus",
                category="training",
                action="analyze_specialist_gaps",
                target_ref=gap_id,
                detail={"target_model": model_name, "weak_count": len(weak_caps)},
            )
        emit_event(
            self.db,
            event_type="training_gaps_analyzed",
            actor="agent_prometheus",
            summary=summary,
            detail={"gap_id": gap_id, "target_model": model_name},
        )
        return {
            "id": gap_id,
            "target_model": model_name,
            "arena_run_id": arena_run_id,
            "weak_capabilities": weak_caps,
            "failure_patterns": failure_patterns,
            "recommended_method": recommended_method,
            "recommended_dataset_size": recommended_size,
            "summary": summary,
        }

    def prepare_dataset(
        self,
        name: str,
        items: list[dict[str, Any]],
        *,
        purpose: str = "sft",
    ) -> dict[str, Any]:
        """Scan every item for secrets/PII/Corp private paths, deduplicate, and write strictly disjoint splits."""
        if not (name or "").strip():
            raise ValueError("Dataset name must be non-empty")
        if not items:
            raise ValueError("Dataset items must be non-empty")

        ds_id = f"ds_{uuid.uuid4().hex[:12]}"
        sensitive_hits: list[str] = []
        leakage_hits: list[str] = []

        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                raise ValueError(f"Dataset item {idx} must be a dict")
            combined = "\n".join(
                str(item.get(k) or "")
                for k in ("instruction", "prompt", "input", "output", "response", "chosen", "rejected")
            )
            scan = scan_sensitive_content(combined)
            if not scan["clean"]:
                sensitive_hits.append(f"item[{idx}]:{','.join(scan['findings'])}")
            lower = combined.casefold()
            for marker in _BENCHMARK_LEAKAGE_MARKERS:
                if marker.casefold() in lower:
                    leakage_hits.append(f"item[{idx}]:{marker}")

        if sensitive_hits or leakage_hits:
            with self.db.connect() as conn:
                conn.execute(
                    """INSERT INTO training_datasets(
                        id, name, purpose, classification, example_count,
                        pii_scan_clean, validation_passed, metadata_json
                    ) VALUES (?, ?, ?, 'REJECTED_SENSITIVE', 0, 0, 0, ?)""",
                    (
                        ds_id,
                        name.strip(),
                        purpose,
                        json.dumps({"sensitive_hits": sensitive_hits, "leakage_hits": leakage_hits}),
                    ),
                )
                append_audit(
                    conn,
                    actor="agent_mnemos",
                    category="training",
                    action="reject_sensitive_dataset",
                    target_ref=ds_id,
                    detail={"sensitive_hits": sensitive_hits[:10], "leakage_hits": leakage_hits[:10]},
                )
            raise PolicyDeniedError(
                f"Dataset rejected due to sensitive/private data or benchmark leakage: {sensitive_hits or leakage_hits}"
            )

        # Exact + normalized + semantic Jaccard deduplication
        deduped: list[dict[str, Any]] = []
        seen_exact: set[str] = set()
        seen_norm_prompt: set[str] = set()
        kept_token_sets: list[set[str]] = []
        duplicates_removed = 0

        for item in items:
            prompt_text = str(item.get("instruction") or item.get("prompt") or "")
            input_text = str(item.get("input") or "")
            output_text = str(item.get("output") or item.get("response") or item.get("chosen") or "")
            exact_key = hashlib.sha256(
                f"{_normalize_text(prompt_text)}|{_normalize_text(input_text)}|{_normalize_text(output_text)}".encode("utf-8")
            ).hexdigest()
            norm_prompt_key = hashlib.sha256(
                f"{_normalize_text(prompt_text)}|{_normalize_text(input_text)}".encode("utf-8")
            ).hexdigest()
            tset = _token_set(f"{prompt_text} {input_text}")

            is_dup = exact_key in seen_exact or norm_prompt_key in seen_norm_prompt
            if not is_dup and tset:
                for prev_tset in kept_token_sets:
                    if _jaccard(tset, prev_tset) >= 0.85:
                        is_dup = True
                        break
            if is_dup:
                duplicates_removed += 1
                continue

            seen_exact.add(exact_key)
            seen_norm_prompt.add(norm_prompt_key)
            kept_token_sets.append(tset)
            clean_item = dict(item)
            clean_item["_prompt_key"] = norm_prompt_key
            clean_item["_family_key"] = str(
                item.get("family") or item.get("repo") or item.get("domain") or norm_prompt_key[:12]
            )
            deduped.append(clean_item)

        if len(deduped) < 3:
            raise ValueError(
                f"Need at least 3 unique clean items to build disjoint train/val/test splits (got {len(deduped)})"
            )

        # Group by family/repo to guarantee 0 family/repo/prompt overlap across splits.
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in deduped:
            groups[row["_family_key"]].append(row)
        ordered_groups = sorted(groups.values(), key=lambda g: g[0]["_prompt_key"])

        train_items: list[dict[str, Any]] = []
        val_items: list[dict[str, Any]] = []
        test_items: list[dict[str, Any]] = []

        if len(ordered_groups) >= 3:
            for idx, grp in enumerate(ordered_groups):
                if idx == 0:
                    val_items.extend(grp)
                elif idx == 1:
                    test_items.extend(grp)
                elif idx % 6 == 4:
                    val_items.extend(grp)
                elif idx % 6 == 5:
                    test_items.extend(grp)
                else:
                    train_items.extend(grp)
        else:
            # Fewer than 3 explicit families -> split unique prompts disjointly by prompt key.
            for idx, row in enumerate(deduped):
                if idx == 0:
                    val_items.append(row)
                elif idx == 1:
                    test_items.append(row)
                else:
                    train_items.append(row)

        def _strip_internal(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]

        prompt_sets = {
            "train": {r["_prompt_key"] for r in train_items},
            "val": {r["_prompt_key"] for r in val_items},
            "test": {r["_prompt_key"] for r in test_items},
        }
        overlap_count = (
            len(prompt_sets["train"] & prompt_sets["val"])
            + len(prompt_sets["train"] & prompt_sets["test"])
            + len(prompt_sets["val"] & prompt_sets["test"])
        )
        if overlap_count != 0:
            raise ValueError(f"Split overlap invariant violated: overlap_count={overlap_count}")

        clean_train = _strip_internal(train_items)
        clean_val = _strip_internal(val_items)
        clean_test = _strip_internal(test_items)

        ds_dir = (self.config.data_dir / "datasets" / ds_id).resolve()
        validate_corp_target_protection(ds_dir)
        ds_dir.mkdir(parents=True, exist_ok=True)

        train_path = ds_dir / "train.jsonl"
        val_path = ds_dir / "val.jsonl"
        test_path = ds_dir / "test.jsonl"

        def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> str:
            content = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
            path.write_text(content, encoding="utf-8")
            return content

        all_serialized = (
            _write_jsonl(train_path, clean_train)
            + _write_jsonl(val_path, clean_val)
            + _write_jsonl(test_path, clean_test)
        )
        dataset_sha256 = hashlib.sha256(all_serialized.encode("utf-8")).hexdigest()
        total_count = len(clean_train) + len(clean_val) + len(clean_test)

        meta = {
            "train_count": len(clean_train),
            "val_count": len(clean_val),
            "test_count": len(clean_test),
            "duplicates_removed": duplicates_removed,
            "overlap_count": overlap_count,
            "test_path": str(test_path),
        }
        (ds_dir / "manifest.json").write_text(
            json.dumps({"id": ds_id, "name": name, "sha256": dataset_sha256, **meta}, indent=2),
            encoding="utf-8",
        )

        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO training_datasets(
                    id, name, purpose, classification, example_count, pii_scan_clean,
                    validation_passed, dataset_sha256, local_path, train_path, val_path, metadata_json
                ) VALUES (?, ?, ?, 'VERIFIED_NON_SENSITIVE', ?, 1, 1, ?, ?, ?, ?, ?)""",
                (
                    ds_id,
                    name.strip(),
                    purpose,
                    total_count,
                    dataset_sha256,
                    str(ds_dir),
                    str(train_path),
                    str(val_path),
                    json.dumps(meta, ensure_ascii=False),
                ),
            )
            append_audit(
                conn,
                actor="agent_mnemos",
                category="training",
                action="prepare_dataset",
                target_ref=ds_id,
                detail={"name": name, "example_count": total_count, "sha256": dataset_sha256, **meta},
            )
        emit_event(
            self.db,
            event_type="training_dataset_prepared",
            actor="agent_mnemos",
            summary=f"Prepared clean disjoint dataset {ds_id} ({total_count} examples, 0 overlap)",
            detail={"dataset_id": ds_id, **meta},
        )
        return self.get_dataset(ds_id)

    def detect_training_capabilities(self) -> dict[str, Any]:
        """Probe GPU VRAM, read-only Corporation training_env, and optional Colab CLI."""
        gpu_name = ""
        vram_total_mb = 0
        vram_free_mb = 0
        cuda_detected = False

        nvidia_smi = shutil.which("nvidia-smi")
        if not nvidia_smi and os.name == "nt":
            pf = os.environ.get("ProgramFiles")
            if pf:
                cand = Path(pf) / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe"
                if cand.is_file():
                    nvidia_smi = str(cand)
        if nvidia_smi:
            try:
                res = subprocess.run(
                    [nvidia_smi, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=3,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if res.returncode == 0 and res.stdout.strip():
                    parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
                    if len(parts) >= 3:
                        gpu_name = parts[0]
                        vram_total_mb = int(float(parts[1]))
                        vram_free_mb = int(float(parts[2]))
                        cuda_detected = True
            except (OSError, subprocess.SubprocessError, ValueError):
                pass

        corp_env_dir = self.config.corp_training_env_dir
        corp_py = corp_env_dir / "Scripts" / "python.exe"
        corp_env_info: dict[str, Any] = {
            "path": str(corp_env_dir),
            "python_exists": corp_py.is_file(),
            "packages": {},
            "torch_cuda_available": False,
        }
        if corp_py.is_file():
            cache_file = corp_env_dir / ".larp_probe_cache.json"
            cache_loaded = False
            if cache_file.is_file():
                try:
                    cached = json.loads(cache_file.read_text(encoding="utf-8"))
                    fp = cached.get("fingerprint") or {}
                    iso = cached.get("iso_pkgs") or {}
                    if (
                        str(fp.get("python_path") or "") == str(corp_py)
                        and int(fp.get("py_mtime") or 0) == corp_py.stat().st_mtime_ns
                    ):
                        corp_env_info["packages"] = {
                            k: bool(iso.get(k))
                            for k in ("torch", "peft", "bitsandbytes", "transformers", "accelerate", "gguf", "safetensors")
                        }
                        corp_env_info["torch_cuda_available"] = bool(iso.get("cuda_available"))
                        corp_env_info["torch_version"] = str(iso.get("torch_version") or "")
                        corp_env_info["ready_for_qlora"] = bool(iso.get("ready_for_qlora"))
                        cache_loaded = True
                except (OSError, ValueError, TypeError):
                    cache_loaded = False
            if not cache_loaded:
                probe_code = (
                    "import importlib.util, json\n"
                    "mods = ['torch','peft','bitsandbytes','transformers','trl','accelerate']\n"
                    "pkgs = {m: importlib.util.find_spec(m) is not None for m in mods}\n"
                    "cuda = False\n"
                    "if pkgs['torch']:\n"
                    "    import torch\n"
                    "    cuda = bool(torch.cuda.is_available())\n"
                    "print(json.dumps({'packages': pkgs, 'cuda': cuda}))\n"
                )
                try:
                    pres = subprocess.run(
                        [str(corp_py), "-c", probe_code],
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=True,
                        timeout=25,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    if pres.returncode == 0 and pres.stdout.strip():
                        parsed = json.loads(pres.stdout.strip().splitlines()[-1])
                        corp_env_info["packages"] = parsed.get("packages", {})
                        corp_env_info["torch_cuda_available"] = bool(parsed.get("cuda"))
                except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
                    pass

        colab_cli = shutil.which("colab")
        disk_probe = self.config.data_dir
        while not disk_probe.exists() and disk_probe != disk_probe.parent:
            disk_probe = disk_probe.parent
        free_disk_gb = round(shutil.disk_usage(disk_probe).free / (1024**3), 2)

        return {
            "gpu_detected": cuda_detected,
            "gpu_name": gpu_name,
            "vram_total_mb": vram_total_mb,
            "vram_free_mb": vram_free_mb,
            "corp_training_env_readonly": corp_env_info,
            "colab_cli_available": bool(colab_cli),
            "colab_cli_path": colab_cli or "",
            "free_disk_gb": free_disk_gb,
            "supported_methods": ["SFT", "LoRA", "QLoRA", "DPO"],
        }

    def plan_training_job(
        self,
        *,
        experiment_name: str,
        dataset_id: str,
        base_model: str,
        method: str,
        execution_target: str = "local_isolated",
        requested_by: str = "agent_prometheus",
    ) -> dict[str, Any]:
        """Plan an approval-gated SFT/LoRA/QLoRA/DPO training job strictly after gap analysis & clean dataset checks."""
        self.policy.require_permission(requested_by, "training.plan")
        if method not in ("QLoRA", "LoRA", "DPO", "SFT"):
            raise ValueError(f"Unsupported training method '{method}'; expected QLoRA, LoRA, DPO, or SFT")
        if execution_target not in ("local_isolated", "colab_t4", "colab_cpu"):
            raise ValueError(f"Unsupported execution_target '{execution_target}'")

        with self.db.connect() as conn:
            gap = conn.execute(
                "SELECT id, target_model FROM training_gap_analyses ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
        if not gap:
            raise ValueError("Run analyze_specialist_gaps() before planning any training job.")

        ds = self.get_dataset(dataset_id)
        if not ds["pii_scan_clean"] or not ds["validation_passed"]:
            raise PolicyDeniedError(f"Dataset '{dataset_id}' failed PII or validation checks")
        if int((ds.get("metadata") or {}).get("overlap_count", 1)) != 0:
            raise PolicyDeniedError(f"Dataset '{dataset_id}' has non-zero split overlap")

        est_vram = 4600 if method in ("QLoRA", "DPO") else (5400 if method == "LoRA" else 5800)
        est_resources = {
            "estimated_vram_mb": est_vram,
            "estimated_ram_mb": 6144,
            "execution_target": execution_target,
            "requires_cloud_approval": execution_target != "local_isolated",
        }
        job_config = {
            "gap_analysis_id": str(gap["id"]),
            "method": method,
            "base_model": base_model,
            "dataset_id": dataset_id,
            "dataset_sha256": ds["dataset_sha256"],
            "lora_r": 16 if method in ("QLoRA", "LoRA", "DPO") else 0,
            "max_seq_len": 1024,
        }

        job_id = f"job_{uuid.uuid4().hex[:12]}"
        adapter_dir = (self.config.data_dir / "adapters" / job_id).resolve()
        validate_corp_target_protection(adapter_dir)

        apr = self.approvals.create_request(
            requested_by=requested_by,
            action_type="training_job",
            title=f"Authorize {method} Training Job: {experiment_name}",
            description=f"Base={base_model}, Dataset={dataset_id}, Target={execution_target}",
            payload={
                "job_id": job_id,
                "dataset_id": dataset_id,
                "base_model": base_model,
                "method": method,
                "execution_target": execution_target,
            },
        )

        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO training_jobs(
                    id, experiment_name, dataset_id, base_model, method, execution_target,
                    requested_by, approval_id, config_json, estimated_resources_json, status, adapter_dir
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING_APPROVAL', ?)""",
                (
                    job_id,
                    experiment_name.strip()[:200],
                    dataset_id,
                    base_model,
                    method,
                    execution_target,
                    requested_by,
                    apr["id"],
                    json.dumps(job_config, ensure_ascii=False),
                    json.dumps(est_resources, ensure_ascii=False),
                    str(adapter_dir),
                ),
            )
            append_audit(
                conn,
                actor=requested_by,
                category="training",
                action="plan_training_job",
                target_ref=job_id,
                detail={"method": method, "dataset_id": dataset_id, "approval_id": apr["id"]},
            )
        emit_event(
            self.db,
            event_type="training_job_planned",
            actor=requested_by,
            summary=f"Planned {method} job {job_id} awaiting Founder approval",
            detail={"job_id": job_id, "approval_id": apr["id"]},
        )
        job = self.get_job(job_id)
        job["approval"] = apr
        return job

    def rollback_adapter(self, adapter_id: str, actor: str = "founder") -> dict[str, Any]:
        """Mark a registered adapter as ROLLED_BACK in adapter_registry with audit trail."""
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM adapter_registry WHERE id=?", (adapter_id,)).fetchone()
            if not row:
                raise ValueError(f"Unknown adapter: {adapter_id}")
            conn.execute(
                "UPDATE adapter_registry SET status='ROLLED_BACK', updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                (adapter_id,),
            )
            append_audit(
                conn,
                actor=actor,
                category="training",
                action="rollback_adapter",
                target_ref=adapter_id,
                detail={"previous_status": row["status"]},
            )
        emit_event(
            self.db,
            event_type="adapter_rolled_back",
            actor=actor,
            summary=f"Rolled back adapter {adapter_id}",
            detail={"adapter_id": adapter_id},
        )
        with self.db.connect() as conn:
            updated = dict(conn.execute("SELECT * FROM adapter_registry WHERE id=?", (adapter_id,)).fetchone())
        return updated

    @staticmethod
    def _dataset_row_to_dict(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["pii_scan_clean"] = bool(item.get("pii_scan_clean"))
        item["validation_passed"] = bool(item.get("validation_passed"))
        item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
        return item

    @staticmethod
    def _job_row_to_dict(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["config"] = json.loads(item.pop("config_json") or "{}")
        item["estimated_resources"] = json.loads(item.pop("estimated_resources_json") or "{}")
        item["metrics"] = json.loads(item.pop("metrics_json") or "{}")
        return item

    def get_dataset(self, dataset_id: str) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM training_datasets WHERE id=?", (dataset_id,)).fetchone()
        if not row:
            raise ValueError(f"Unknown training dataset: {dataset_id}")
        return self._dataset_row_to_dict(row)

    def list_datasets(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM training_datasets ORDER BY created_at DESC LIMIT 100"
            ).fetchall()
        return [self._dataset_row_to_dict(r) for r in rows]

    def get_job(self, job_id: str) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM training_jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise ValueError(f"Unknown training job: {job_id}")
        return self._job_row_to_dict(row)

    def list_jobs(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM training_jobs ORDER BY created_at DESC LIMIT 100"
            ).fetchall()
        return [self._job_row_to_dict(r) for r in rows]
