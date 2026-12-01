"""Forward-only SQLite schema and migration runner for LARP AI NEXUS v1.0.0."""
from __future__ import annotations

import hashlib
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

MIGRATION_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    sha256 TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
"""

MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "0001_nexus_core_schema",
        """
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            summary TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_activity_created ON activity(id DESC);

        CREATE TABLE IF NOT EXISTS operating_state (
            id TEXT PRIMARY KEY CHECK(id = 'singleton'),
            mode TEXT NOT NULL DEFAULT 'SUPERVISED' CHECK(mode IN (
                'MANUAL','SUPERVISED','RESEARCH','MONITOR','IMPROVEMENT'
            )),
            paused INTEGER NOT NULL DEFAULT 0 CHECK(paused IN (0,1)),
            emergency_stop INTEGER NOT NULL DEFAULT 0 CHECK(emergency_stop IN (0,1)),
            emergency_reason TEXT NOT NULL DEFAULT '',
            monitor_interval_sec INTEGER NOT NULL DEFAULT 30 CHECK(monitor_interval_sec >= 5),
            default_token_budget INTEGER NOT NULL DEFAULT 60000 CHECK(default_token_budget >= 1000),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        INSERT OR IGNORE INTO operating_state(
            id, mode, paused, emergency_stop, emergency_reason, monitor_interval_sec, default_token_budget
        ) VALUES ('singleton', 'SUPERVISED', 0, 0, '', 30, 60000);

        CREATE TABLE IF NOT EXISTS monitor_ticks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mode TEXT NOT NULL DEFAULT 'SUPERVISED',
            ollama_online INTEGER NOT NULL DEFAULT 0 CHECK(ollama_online IN (0,1)),
            external_inference_active INTEGER NOT NULL DEFAULT 0 CHECK(external_inference_active IN (0,1)),
            corp_status TEXT NOT NULL DEFAULT 'unknown',
            ram_percent REAL,
            vram_percent REAL,
            findings_count INTEGER NOT NULL DEFAULT 0,
            actions_taken_json TEXT NOT NULL DEFAULT '[]',
            summary TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_monitor_ticks_created ON monitor_ticks(id DESC);

        CREATE TABLE IF NOT EXISTS nexus_agents (
            id TEXT PRIMARY KEY,
            callsign TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            authority TEXT NOT NULL DEFAULT '',
            responsibilities_json TEXT NOT NULL DEFAULT '[]',
            charter TEXT NOT NULL DEFAULT '',
            tier TEXT NOT NULL DEFAULT 'SPECIALIST',
            allowed_permissions_json TEXT NOT NULL DEFAULT '[]',
            operational_state TEXT NOT NULL DEFAULT 'IDLE' CHECK(operational_state IN (
                'IDLE','ASSIGNED','WAITING_COMPUTE','REASONING','AWAITING_TOOL',
                'EXECUTING','REVIEWING','ACTIVE','WORKING','COOLDOWN','PAUSED','SUSPENDED','FAULTED'
            )),
            current_node_id TEXT,
            assigned_model_id TEXT,
            tasks_completed INTEGER NOT NULL DEFAULT 0,
            tasks_failed INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_nexus_agents_state ON nexus_agents(operational_state);

        CREATE TABLE IF NOT EXISTS research_missions (
            id TEXT PRIMARY KEY,
            mission_code TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            objective TEXT NOT NULL,
            mode TEXT NOT NULL DEFAULT 'SUPERVISED' CHECK(mode IN (
                'MANUAL','SUPERVISED','RESEARCH','MONITOR','IMPROVEMENT'
            )),
            status TEXT NOT NULL DEFAULT 'QUEUED' CHECK(status IN (
                'QUEUED','RUNNING','PAUSED','WAITING_COMPUTE','AWAITING_APPROVAL',
                'COMPLETED','FAILED','CANCELLED'
            )),
            token_budget INTEGER NOT NULL DEFAULT 60000 CHECK(token_budget >= 0),
            tokens_used INTEGER NOT NULL DEFAULT 0 CHECK(tokens_used >= 0),
            cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0,1)),
            pause_requested INTEGER NOT NULL DEFAULT 0 CHECK(pause_requested IN (0,1)),
            final_decision_id TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            error_detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_research_missions_code
            ON research_missions(mission_code) WHERE mission_code != '';
        CREATE INDEX IF NOT EXISTS idx_research_missions_status
            ON research_missions(status, created_at DESC);

        CREATE TABLE IF NOT EXISTS mission_nodes (
            id TEXT PRIMARY KEY,
            mission_id TEXT NOT NULL REFERENCES research_missions(id) ON DELETE CASCADE,
            node_key TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            agent_id TEXT NOT NULL DEFAULT '',
            task_type TEXT NOT NULL DEFAULT 'analysis',
            status TEXT NOT NULL DEFAULT 'PENDING' CHECK(status IN (
                'PENDING','READY','BLOCKED','WAITING_COMPUTE','RUNNING','IN_REVIEW',
                'REVISION_REQUIRED','APPROVED','COMPLETED','FAILED','CANCELLED','SKIPPED'
            )),
            revision_count INTEGER NOT NULL DEFAULT 0 CHECK(revision_count >= 0),
            max_revisions INTEGER NOT NULL DEFAULT 2 CHECK(max_revisions >= 0),
            dependencies_json TEXT NOT NULL DEFAULT '[]',
            input_payload_json TEXT NOT NULL DEFAULT '{}',
            output_summary TEXT NOT NULL DEFAULT '',
            evidence_refs_json TEXT NOT NULL DEFAULT '[]',
            assigned_model_id TEXT NOT NULL DEFAULT '',
            tokens_used INTEGER NOT NULL DEFAULT 0 CHECK(tokens_used >= 0),
            error_detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            UNIQUE(mission_id, node_key)
        );
        CREATE INDEX IF NOT EXISTS idx_mission_nodes_mission ON mission_nodes(mission_id, status);

        CREATE TABLE IF NOT EXISTS mission_edges (
            id TEXT PRIMARY KEY,
            mission_id TEXT NOT NULL REFERENCES research_missions(id) ON DELETE CASCADE,
            from_node_id TEXT NOT NULL REFERENCES mission_nodes(id) ON DELETE CASCADE,
            to_node_id TEXT NOT NULL REFERENCES mission_nodes(id) ON DELETE CASCADE,
            edge_type TEXT NOT NULL DEFAULT 'depends_on',
            UNIQUE(mission_id, from_node_id, to_node_id, edge_type)
        );
        CREATE INDEX IF NOT EXISTS idx_mission_edges_mission ON mission_edges(mission_id, from_node_id, to_node_id);

        CREATE TABLE IF NOT EXISTS council_messages (
            id TEXT PRIMARY KEY,
            mission_id TEXT REFERENCES research_missions(id) ON DELETE CASCADE,
            node_id TEXT REFERENCES mission_nodes(id) ON DELETE SET NULL,
            sender_id TEXT NOT NULL,
            recipient_id TEXT NOT NULL DEFAULT 'council',
            msg_type TEXT NOT NULL DEFAULT 'ANALYSIS',
            summary TEXT NOT NULL DEFAULT '',
            evidence_refs_json TEXT NOT NULL DEFAULT '[]',
            payload_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_council_messages_mission ON council_messages(mission_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_council_messages_recent ON council_messages(created_at DESC);

        CREATE TABLE IF NOT EXISTS agent_disagreements (
            id TEXT PRIMARY KEY,
            mission_id TEXT REFERENCES research_missions(id) ON DELETE CASCADE,
            node_id TEXT REFERENCES mission_nodes(id) ON DELETE SET NULL,
            challenger_agent_id TEXT NOT NULL,
            target_agent_id TEXT NOT NULL,
            claim_disputed TEXT NOT NULL,
            evidence_basis TEXT NOT NULL DEFAULT '',
            resolution_status TEXT NOT NULL DEFAULT 'OPEN' CHECK(resolution_status IN (
                'OPEN','UNDER_REVIEW','RESOLVED_REVISED','RESOLVED_UPHELD','ESCALATED','DISMISSED'
            )),
            resolved_by TEXT NOT NULL DEFAULT '',
            resolution_summary TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            resolved_at TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_agent_disagreements_mission ON agent_disagreements(mission_id, resolution_status);

        CREATE TABLE IF NOT EXISTS council_decisions (
            id TEXT PRIMARY KEY,
            mission_id TEXT REFERENCES research_missions(id) ON DELETE CASCADE,
            decision_code TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            problem_statement TEXT NOT NULL DEFAULT '',
            evidence_refs_json TEXT NOT NULL DEFAULT '[]',
            alternatives_json TEXT NOT NULL DEFAULT '[]',
            dissent_summary TEXT NOT NULL DEFAULT '',
            selected_option TEXT NOT NULL DEFAULT '',
            rationale TEXT NOT NULL DEFAULT '',
            requires_founder_approval INTEGER NOT NULL DEFAULT 0 CHECK(requires_founder_approval IN (0,1)),
            approval_id TEXT NOT NULL DEFAULT '',
            decided_by TEXT NOT NULL DEFAULT 'agent_athena',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_council_decisions_code
            ON council_decisions(decision_code) WHERE decision_code != '';
        CREATE INDEX IF NOT EXISTS idx_council_decisions_mission ON council_decisions(mission_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS mission_checkpoints (
            id TEXT PRIMARY KEY,
            mission_id TEXT NOT NULL REFERENCES research_missions(id) ON DELETE CASCADE,
            node_id TEXT REFERENCES mission_nodes(id) ON DELETE SET NULL,
            seq INTEGER NOT NULL CHECK(seq >= 0),
            status TEXT NOT NULL,
            state_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            UNIQUE(mission_id, seq)
        );
        CREATE INDEX IF NOT EXISTS idx_mission_checkpoints_mission ON mission_checkpoints(mission_id, seq DESC);

        CREATE TABLE IF NOT EXISTS model_registry (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL DEFAULT 'ollama',
            model_name TEXT NOT NULL,
            family TEXT NOT NULL DEFAULT '',
            parameter_size TEXT NOT NULL DEFAULT '',
            quantization TEXT NOT NULL DEFAULT '',
            disk_bytes INTEGER NOT NULL DEFAULT 0,
            max_context_tokens INTEGER NOT NULL DEFAULT 4096,
            is_embedding INTEGER NOT NULL DEFAULT 0 CHECK(is_embedding IN (0,1)),
            is_vision INTEGER NOT NULL DEFAULT 0 CHECK(is_vision IN (0,1)),
            is_thinking INTEGER NOT NULL DEFAULT 0 CHECK(is_thinking IN (0,1)),
            is_experimental INTEGER NOT NULL DEFAULT 0 CHECK(is_experimental IN (0,1)),
            license_name TEXT NOT NULL DEFAULT 'UNKNOWN',
            license_class TEXT NOT NULL DEFAULT 'UNKNOWN' CHECK(license_class IN (
                'COMMERCIAL_OPEN','CONDITIONAL_COMMERCIAL','NON_COMMERCIAL_RESEARCH','UNKNOWN'
            )),
            commercial_authorized INTEGER NOT NULL DEFAULT 0 CHECK(commercial_authorized IN (0,1)),
            available INTEGER NOT NULL DEFAULT 1 CHECK(available IN (0,1)),
            capabilities_json TEXT NOT NULL DEFAULT '[]',
            arena_composite_score REAL NOT NULL DEFAULT 0.0,
            reasoning_score REAL NOT NULL DEFAULT 0.0,
            coding_score REAL NOT NULL DEFAULT 0.0,
            auditing_score REAL NOT NULL DEFAULT 0.0,
            planning_score REAL NOT NULL DEFAULT 0.0,
            admin_score REAL NOT NULL DEFAULT 0.0,
            avg_tokens_per_sec REAL NOT NULL DEFAULT 0.0,
            avg_latency_ms REAL NOT NULL DEFAULT 0.0,
            peak_vram_mb INTEGER NOT NULL DEFAULT 0,
            peak_ram_mb INTEGER NOT NULL DEFAULT 0,
            failure_rate REAL NOT NULL DEFAULT 0.0,
            last_discovered_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            UNIQUE(provider, model_name)
        );
        CREATE INDEX IF NOT EXISTS idx_model_registry_avail ON model_registry(available, arena_composite_score DESC);

        CREATE TABLE IF NOT EXISTS arena_suites (
            id TEXT PRIMARY KEY,
            version TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            suite_sha256 TEXT NOT NULL DEFAULT '',
            is_frozen INTEGER NOT NULL DEFAULT 1 CHECK(is_frozen IN (0,1)),
            exposed_count INTEGER NOT NULL DEFAULT 0 CHECK(exposed_count >= 0),
            tasks_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );

        CREATE TABLE IF NOT EXISTS arena_runs (
            id TEXT PRIMARY KEY,
            suite_id TEXT NOT NULL REFERENCES arena_suites(id) ON DELETE CASCADE,
            model_name TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'RUNNING' CHECK(status IN (
                'QUEUED','RUNNING','COMPLETED','FAILED','CANCELLED'
            )),
            task_count INTEGER NOT NULL DEFAULT 0,
            passed_count INTEGER NOT NULL DEFAULT 0,
            first_attempt_passes INTEGER NOT NULL DEFAULT 0,
            test_pass_rate REAL NOT NULL DEFAULT 0.0,
            composite_score REAL NOT NULL DEFAULT 0.0,
            total_prompt_tokens INTEGER NOT NULL DEFAULT 0,
            total_eval_tokens INTEGER NOT NULL DEFAULT 0,
            avg_tokens_per_sec REAL NOT NULL DEFAULT 0.0,
            avg_latency_ms REAL NOT NULL DEFAULT 0.0,
            peak_ram_mb INTEGER NOT NULL DEFAULT 0,
            peak_vram_mb INTEGER NOT NULL DEFAULT 0,
            total_wall_ms INTEGER NOT NULL DEFAULT 0,
            failure_frequency REAL NOT NULL DEFAULT 0.0,
            capability_scores_json TEXT NOT NULL DEFAULT '{}',
            contaminated INTEGER NOT NULL DEFAULT 0 CHECK(contaminated IN (0,1)),
            leakage_notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_arena_runs_model ON arena_runs(model_name, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_arena_runs_suite ON arena_runs(suite_id, composite_score DESC);

        CREATE TABLE IF NOT EXISTS arena_results (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES arena_runs(id) ON DELETE CASCADE,
            task_id TEXT NOT NULL,
            capability TEXT NOT NULL,
            passed INTEGER NOT NULL DEFAULT 0 CHECK(passed IN (0,1)),
            first_attempt INTEGER NOT NULL DEFAULT 0 CHECK(first_attempt IN (0,1)),
            prompt_tokens INTEGER NOT NULL DEFAULT 0,
            eval_tokens INTEGER NOT NULL DEFAULT 0,
            latency_ms REAL NOT NULL DEFAULT 0.0,
            tokens_per_sec REAL NOT NULL DEFAULT 0.0,
            failure_reason TEXT NOT NULL DEFAULT '',
            output_excerpt TEXT NOT NULL DEFAULT '',
            verification_detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_arena_results_run ON arena_results(run_id, task_id);

        CREATE TABLE IF NOT EXISTS routing_policies (
            id TEXT PRIMARY KEY,
            role_profile TEXT NOT NULL UNIQUE,
            preferred_model_name TEXT NOT NULL DEFAULT '',
            supervisor_model_name TEXT NOT NULL DEFAULT '',
            min_context INTEGER NOT NULL DEFAULT 2048,
            allow_experimental INTEGER NOT NULL DEFAULT 0 CHECK(allow_experimental IN (0,1)),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );

        CREATE TABLE IF NOT EXISTS failed_strategy_history (
            id TEXT PRIMARY KEY,
            task_signature TEXT NOT NULL,
            model_id TEXT NOT NULL,
            failure_class TEXT NOT NULL DEFAULT '',
            error_excerpt TEXT NOT NULL DEFAULT '',
            attempt_count INTEGER NOT NULL DEFAULT 1,
            blocked_until_strategy_change INTEGER NOT NULL DEFAULT 0 CHECK(blocked_until_strategy_change IN (0,1)),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_failed_strategy_sig ON failed_strategy_history(task_signature, model_id);

        CREATE TABLE IF NOT EXISTS compute_leases (
            id TEXT PRIMARY KEY,
            holder_app TEXT NOT NULL,
            holder_pid INTEGER NOT NULL DEFAULT 0,
            model_name TEXT NOT NULL DEFAULT '',
            workload_kind TEXT NOT NULL DEFAULT 'inference',
            vram_reserved_mb INTEGER NOT NULL DEFAULT 0,
            ram_reserved_mb INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK(status IN (
                'ACTIVE','RELEASED','EXPIRED','PREEMPTED'
            )),
            acquired_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            expires_at TEXT NOT NULL DEFAULT '',
            released_at TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_compute_leases_status ON compute_leases(status, expires_at);

        CREATE TABLE IF NOT EXISTS corp_snapshots (
            id TEXT PRIMARY KEY,
            repo_path TEXT NOT NULL DEFAULT '',
            data_dir TEXT NOT NULL DEFAULT '',
            git_head TEXT NOT NULL DEFAULT '',
            git_branch TEXT NOT NULL DEFAULT '',
            git_dirty INTEGER NOT NULL DEFAULT 0 CHECK(git_dirty IN (0,1)),
            installed_exe_path TEXT NOT NULL DEFAULT '',
            installed_version TEXT NOT NULL DEFAULT '',
            corp_db_user_version INTEGER NOT NULL DEFAULT 0,
            project_count INTEGER NOT NULL DEFAULT 0,
            model_count INTEGER NOT NULL DEFAULT 0,
            eval_count INTEGER NOT NULL DEFAULT 0,
            brain_note_count INTEGER NOT NULL DEFAULT 0,
            source_snapshot_path TEXT NOT NULL DEFAULT '',
            summary_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_corp_snapshots_created ON corp_snapshots(created_at DESC);

        CREATE TABLE IF NOT EXISTS corp_imported_projects (
            id TEXT PRIMARY KEY,
            snapshot_id TEXT REFERENCES corp_snapshots(id) ON DELETE SET NULL,
            corp_project_id TEXT NOT NULL UNIQUE,
            slug TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL,
            objective TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT '',
            execution_profile TEXT NOT NULL DEFAULT '',
            tokens_used INTEGER NOT NULL DEFAULT 0,
            task_count INTEGER NOT NULL DEFAULT 0,
            failed_task_count INTEGER NOT NULL DEFAULT 0,
            final_summary TEXT NOT NULL DEFAULT '',
            error_detail TEXT NOT NULL DEFAULT '',
            failure_evidence_json TEXT NOT NULL DEFAULT '[]',
            raw_metadata_json TEXT NOT NULL DEFAULT '{}',
            corp_created_at TEXT NOT NULL DEFAULT '',
            corp_updated_at TEXT NOT NULL DEFAULT '',
            imported_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_corp_projects_status ON corp_imported_projects(status, imported_at DESC);

        CREATE TABLE IF NOT EXISTS corp_imported_evals (
            id TEXT PRIMARY KEY,
            snapshot_id TEXT REFERENCES corp_snapshots(id) ON DELETE SET NULL,
            corp_eval_id TEXT NOT NULL UNIQUE,
            source_table TEXT NOT NULL DEFAULT '',
            model_ref TEXT NOT NULL DEFAULT '',
            model_role TEXT NOT NULL DEFAULT '',
            suite_version TEXT NOT NULL DEFAULT '',
            composite_score REAL NOT NULL DEFAULT 0.0,
            code_pass_rate REAL NOT NULL DEFAULT 0.0,
            test_pass_rate REAL NOT NULL DEFAULT 0.0,
            avg_latency_ms REAL NOT NULL DEFAULT 0.0,
            tokens_per_sec REAL,
            details_json TEXT NOT NULL DEFAULT '{}',
            corp_created_at TEXT NOT NULL DEFAULT '',
            imported_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_corp_evals_model ON corp_imported_evals(model_ref, imported_at DESC);

        CREATE TABLE IF NOT EXISTS failure_investigations (
            id TEXT PRIMARY KEY,
            source_project_id TEXT NOT NULL,
            source_project_name TEXT NOT NULL DEFAULT '',
            failure_classes_json TEXT NOT NULL DEFAULT '[]',
            primary_class TEXT NOT NULL,
            strategy TEXT NOT NULL DEFAULT '',
            reproduced_in_sandbox INTEGER NOT NULL DEFAULT 0 CHECK(reproduced_in_sandbox IN (0,1)),
            repro_summary TEXT NOT NULL DEFAULT '',
            root_cause TEXT NOT NULL DEFAULT '',
            verification_status TEXT NOT NULL DEFAULT 'OPEN' CHECK(verification_status IN (
                'OPEN','REPRODUCED','ANALYZED','VERIFIED','PROPOSED','RESOLVED','UNREPRODUCIBLE'
            )),
            proposal_id TEXT NOT NULL DEFAULT '',
            lesson_note_id TEXT NOT NULL DEFAULT '',
            evidence_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_failure_inv_proj ON failure_investigations(source_project_id, primary_class);

        CREATE TABLE IF NOT EXISTS research_experiments (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            hypothesis TEXT NOT NULL,
            sources_json TEXT NOT NULL DEFAULT '[]',
            assumptions_json TEXT NOT NULL DEFAULT '[]',
            limitations_json TEXT NOT NULL DEFAULT '[]',
            baseline_code TEXT NOT NULL DEFAULT '',
            candidate_code TEXT NOT NULL DEFAULT '',
            baseline_passed INTEGER NOT NULL DEFAULT 0 CHECK(baseline_passed IN (0,1)),
            candidate_passed INTEGER NOT NULL DEFAULT 0 CHECK(candidate_passed IN (0,1)),
            baseline_output TEXT NOT NULL DEFAULT '',
            candidate_output TEXT NOT NULL DEFAULT '',
            verified_by_argus INTEGER NOT NULL DEFAULT 0 CHECK(verified_by_argus IN (0,1)),
            status TEXT NOT NULL DEFAULT 'DRAFT' CHECK(status IN (
                'DRAFT','RUNNING','PASSED','FAILED','VERIFIED','REJECTED'
            )),
            created_by TEXT NOT NULL DEFAULT 'agent_prometheus',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_research_exp_status ON research_experiments(status, created_at DESC);

        CREATE TABLE IF NOT EXISTS engineering_skills (
            id TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            version TEXT NOT NULL DEFAULT '1.0.0',
            description TEXT NOT NULL DEFAULT '',
            preconditions_json TEXT NOT NULL DEFAULT '[]',
            required_permissions_json TEXT NOT NULL DEFAULT '[]',
            input_contract_json TEXT NOT NULL DEFAULT '{}',
            output_contract_json TEXT NOT NULL DEFAULT '{}',
            executable_procedure TEXT NOT NULL DEFAULT '',
            verification_method TEXT NOT NULL DEFAULT '',
            verification_script TEXT NOT NULL DEFAULT '',
            provenance TEXT NOT NULL DEFAULT '',
            known_limitations_json TEXT NOT NULL DEFAULT '[]',
            performance_history_json TEXT NOT NULL DEFAULT '[]',
            argus_status TEXT NOT NULL DEFAULT 'UNVERIFIED' CHECK(argus_status IN (
                'UNVERIFIED','PENDING','VERIFIED','FAILED','REJECTED','DEPRECATED'
            )),
            recommended_to_corp INTEGER NOT NULL DEFAULT 0 CHECK(recommended_to_corp IN (0,1)),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_eng_skills_cat ON engineering_skills(category, argus_status);

        CREATE TABLE IF NOT EXISTS skill_verifications (
            id TEXT PRIMARY KEY,
            skill_id TEXT NOT NULL REFERENCES engineering_skills(id) ON DELETE CASCADE,
            verifier_agent_id TEXT NOT NULL DEFAULT 'agent_argus',
            passed INTEGER NOT NULL DEFAULT 0 CHECK(passed IN (0,1)),
            output_excerpt TEXT NOT NULL DEFAULT '',
            duration_ms INTEGER NOT NULL DEFAULT 0,
            verified_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_skill_verifications_skill ON skill_verifications(skill_id, verified_at DESC);

        CREATE TABLE IF NOT EXISTS brain_notes (
            id TEXT PRIMARY KEY,
            folder TEXT NOT NULL,
            slug TEXT NOT NULL,
            rel_path TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            lifecycle_state TEXT NOT NULL DEFAULT 'Candidate' CHECK(lifecycle_state IN (
                'Candidate','Review required','Verified','Approved','Disputed','Superseded','Rejected'
            )),
            source_provenance TEXT NOT NULL DEFAULT '',
            modifies_model_weights INTEGER NOT NULL DEFAULT 0 CHECK(modifies_model_weights IN (0,1)),
            links_json TEXT NOT NULL DEFAULT '[]',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            content_sha256 TEXT NOT NULL DEFAULT '',
            embedding_model TEXT NOT NULL DEFAULT '',
            embedding_json TEXT NOT NULL DEFAULT '[]',
            content_excerpt TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_brain_notes_folder ON brain_notes(folder, lifecycle_state);
        CREATE INDEX IF NOT EXISTS idx_brain_notes_slug ON brain_notes(slug);

        CREATE VIRTUAL TABLE IF NOT EXISTS brain_notes_fts USING fts5(
            title,
            folder,
            slug,
            content_excerpt,
            source_provenance,
            content='brain_notes',
            content_rowid='rowid'
        );

        CREATE TRIGGER IF NOT EXISTS brain_notes_ai AFTER INSERT ON brain_notes BEGIN
            INSERT INTO brain_notes_fts(rowid, title, folder, slug, content_excerpt, source_provenance)
            VALUES (new.rowid, new.title, new.folder, new.slug, new.content_excerpt, new.source_provenance);
        END;

        CREATE TRIGGER IF NOT EXISTS brain_notes_ad AFTER DELETE ON brain_notes BEGIN
            INSERT INTO brain_notes_fts(brain_notes_fts, rowid, title, folder, slug, content_excerpt, source_provenance)
            VALUES ('delete', old.rowid, old.title, old.folder, old.slug, old.content_excerpt, old.source_provenance);
        END;

        CREATE TRIGGER IF NOT EXISTS brain_notes_au AFTER UPDATE ON brain_notes BEGIN
            INSERT INTO brain_notes_fts(brain_notes_fts, rowid, title, folder, slug, content_excerpt, source_provenance)
            VALUES ('delete', old.rowid, old.title, old.folder, old.slug, old.content_excerpt, old.source_provenance);
            INSERT INTO brain_notes_fts(rowid, title, folder, slug, content_excerpt, source_provenance)
            VALUES (new.rowid, new.title, new.folder, new.slug, new.content_excerpt, new.source_provenance);
        END;

        CREATE TABLE IF NOT EXISTS brain_links (
            id TEXT PRIMARY KEY,
            source_note_id TEXT NOT NULL REFERENCES brain_notes(id) ON DELETE CASCADE,
            target_slug TEXT NOT NULL,
            target_note_id TEXT REFERENCES brain_notes(id) ON DELETE SET NULL,
            link_type TEXT NOT NULL DEFAULT 'wikilink',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            UNIQUE(source_note_id, target_slug, link_type)
        );
        CREATE INDEX IF NOT EXISTS idx_brain_links_target ON brain_links(target_slug);

        CREATE TABLE IF NOT EXISTS improvement_proposals (
            id TEXT PRIMARY KEY,
            proposer_agent_id TEXT NOT NULL,
            reviewer_agent_id TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            source_version TEXT NOT NULL DEFAULT '',
            source_commit TEXT NOT NULL DEFAULT '',
            problem_statement TEXT NOT NULL DEFAULT '',
            evidence_json TEXT NOT NULL DEFAULT '[]',
            affected_files_json TEXT NOT NULL DEFAULT '[]',
            proposed_diff TEXT NOT NULL DEFAULT '',
            candidate_edits_json TEXT NOT NULL DEFAULT '{}',
            expected_benefits TEXT NOT NULL DEFAULT '',
            regression_risks TEXT NOT NULL DEFAULT '',
            security_implications TEXT NOT NULL DEFAULT '',
            security_review_json TEXT NOT NULL DEFAULT '{}',
            test_results_json TEXT NOT NULL DEFAULT '{}',
            perf_comparison_json TEXT NOT NULL DEFAULT '{}',
            installation_instructions TEXT NOT NULL DEFAULT '',
            rollback_instructions TEXT NOT NULL DEFAULT '',
            worktree_path TEXT NOT NULL DEFAULT '',
            approval_id TEXT NOT NULL DEFAULT '',
            export_package_path TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'DRAFT' CHECK(status IN (
                'DRAFT','VERIFIED_ISOLATED','VERIFICATION_FAILED','PENDING_APPROVAL',
                'APPROVED_STAGED','EXPORTED','REJECTED','ROLLED_BACK'
            )),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_improvement_proposals_status ON improvement_proposals(status, created_at DESC);

        CREATE TABLE IF NOT EXISTS training_gap_analyses (
            id TEXT PRIMARY KEY,
            target_model TEXT NOT NULL,
            arena_run_id TEXT NOT NULL DEFAULT '',
            weak_capabilities_json TEXT NOT NULL DEFAULT '[]',
            failure_patterns_json TEXT NOT NULL DEFAULT '[]',
            recommended_method TEXT NOT NULL DEFAULT 'QLoRA',
            recommended_dataset_size INTEGER NOT NULL DEFAULT 0,
            summary TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_training_gaps_model ON training_gap_analyses(target_model, created_at DESC);

        CREATE TABLE IF NOT EXISTS training_datasets (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            purpose TEXT NOT NULL DEFAULT 'sft',
            classification TEXT NOT NULL DEFAULT 'VERIFIED_NON_SENSITIVE' CHECK(classification IN (
                'VERIFIED_NON_SENSITIVE','PUBLIC_SYNTHETIC','REJECTED_SENSITIVE'
            )),
            example_count INTEGER NOT NULL DEFAULT 0,
            pii_scan_clean INTEGER NOT NULL DEFAULT 0 CHECK(pii_scan_clean IN (0,1)),
            validation_passed INTEGER NOT NULL DEFAULT 0 CHECK(validation_passed IN (0,1)),
            dataset_sha256 TEXT NOT NULL DEFAULT '',
            local_path TEXT NOT NULL DEFAULT '',
            train_path TEXT NOT NULL DEFAULT '',
            val_path TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );

        CREATE TABLE IF NOT EXISTS training_jobs (
            id TEXT PRIMARY KEY,
            experiment_name TEXT NOT NULL,
            dataset_id TEXT NOT NULL REFERENCES training_datasets(id) ON DELETE CASCADE,
            base_model TEXT NOT NULL,
            method TEXT NOT NULL CHECK(method IN ('QLoRA','LoRA','DPO','SFT')),
            execution_target TEXT NOT NULL CHECK(execution_target IN ('local_isolated','colab_t4','colab_cpu')),
            requested_by TEXT NOT NULL DEFAULT 'agent_prometheus',
            approval_id TEXT NOT NULL DEFAULT '',
            config_json TEXT NOT NULL DEFAULT '{}',
            estimated_resources_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'DRAFT' CHECK(status IN (
                'DRAFT','PENDING_APPROVAL','APPROVED','ENV_PREPARING',
                'RUNNING','COMPLETED','FAILED','CANCELLED','RESOURCE_BLOCKED'
            )),
            adapter_dir TEXT NOT NULL DEFAULT '',
            adapter_sha256 TEXT NOT NULL DEFAULT '',
            metrics_json TEXT NOT NULL DEFAULT '{}',
            error_detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_training_jobs_status ON training_jobs(status, created_at DESC);

        CREATE TABLE IF NOT EXISTS adapter_registry (
            id TEXT PRIMARY KEY,
            job_id TEXT REFERENCES training_jobs(id) ON DELETE SET NULL,
            adapter_name TEXT NOT NULL,
            base_model TEXT NOT NULL,
            method TEXT NOT NULL DEFAULT 'QLoRA',
            dataset_id TEXT NOT NULL DEFAULT '',
            adapter_path TEXT NOT NULL DEFAULT '',
            adapter_sha256 TEXT NOT NULL DEFAULT '',
            baseline_score REAL NOT NULL DEFAULT 0.0,
            adapter_score REAL NOT NULL DEFAULT 0.0,
            eval_passed INTEGER NOT NULL DEFAULT 0 CHECK(eval_passed IN (0,1)),
            approval_id TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'CANDIDATE' CHECK(status IN (
                'CANDIDATE','EVALUATED','APPROVED','STAGED_FOR_CORP','ROLLED_BACK','REJECTED'
            )),
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_adapter_registry_status ON adapter_registry(status, created_at DESC);

        CREATE TABLE IF NOT EXISTS approval_requests (
            id TEXT PRIMARY KEY,
            requested_by TEXT NOT NULL,
            action_type TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            payload_json TEXT NOT NULL DEFAULT '{}',
            payload_sha256 TEXT NOT NULL DEFAULT '',
            nonce_hash TEXT NOT NULL DEFAULT '',
            mission_id TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'PENDING' CHECK(status IN (
                'PENDING','APPROVED','DENIED','EXPIRED','CONSUMED'
            )),
            decision_note TEXT NOT NULL DEFAULT '',
            decided_by TEXT NOT NULL DEFAULT '',
            consumed INTEGER NOT NULL DEFAULT 0 CHECK(consumed IN (0,1)),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            decided_at TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_approval_requests_status ON approval_requests(status, created_at DESC);

        CREATE TABLE IF NOT EXISTS permission_grants (
            agent_id TEXT NOT NULL,
            permission TEXT NOT NULL,
            granted INTEGER NOT NULL DEFAULT 1 CHECK(granted IN (0,1)),
            revoked_reason TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            PRIMARY KEY (agent_id, permission)
        );

        CREATE TABLE IF NOT EXISTS audit_log (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL UNIQUE,
            actor TEXT NOT NULL,
            category TEXT NOT NULL,
            action TEXT NOT NULL,
            target_ref TEXT NOT NULL DEFAULT '',
            detail_json TEXT NOT NULL DEFAULT '{}',
            prev_hash TEXT NOT NULL,
            entry_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_audit_log_category ON audit_log(category, seq DESC);

        CREATE TABLE IF NOT EXISTS nexus_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mission_id TEXT,
            node_id TEXT,
            event_type TEXT NOT NULL,
            actor TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            detail_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_nexus_events_mission ON nexus_events(mission_id, id DESC);
        CREATE INDEX IF NOT EXISTS idx_nexus_events_type ON nexus_events(event_type, id DESC);
        """,
    ),
]


def _backup_before_migration(conn: sqlite3.Connection, db_path: Path, target_version: int) -> None:
    if not db_path.exists() or db_path.stat().st_size == 0:
        return
    backups_dir = db_path.parent / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = backups_dir / f"{db_path.stem}-pre-v{target_version}-{stamp}.sqlite3"
    dest = sqlite3.connect(backup_path)
    try:
        conn.backup(dest)
    finally:
        dest.close()


def _split_sql_statements(sql: str) -> list[str]:
    """Split a SQL script into executable statements, preserving triggers and literals."""
    statements: list[str] = []
    buf: list[str] = []
    for line in sql.splitlines(keepends=True):
        buf.append(line)
        candidate = "".join(buf).strip()
        if candidate and sqlite3.complete_statement(candidate):
            statements.append(candidate)
            buf.clear()
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def apply_migrations(
    conn: sqlite3.Connection,
    db_path: Path,
    migrations: list[tuple[int, str, str]] | None = None,
) -> None:
    """Apply pending schema migrations forward-only inside atomic transactions."""
    for stmt in _split_sql_statements(MIGRATION_TABLE_SQL):
        conn.execute(stmt)
    applied = {
        int(row[0]): str(row[1])
        for row in conn.execute("SELECT version, sha256 FROM schema_migrations")
    }
    catalog = MIGRATIONS if migrations is None else migrations
    pending = sorted(((v, name, sql) for v, name, sql in catalog if v not in applied), key=lambda item: item[0])
    if not pending:
        return

    had_existing_tables = bool(
        applied
        or conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='settings'"
        ).fetchone()[0]
    )
    if had_existing_tables:
        try:
            _backup_before_migration(conn, db_path, pending[-1][0])
        except (OSError, sqlite3.Error):
            if db_path.exists() and db_path.stat().st_size > 0:
                backups_dir = db_path.parent / "backups"
                backups_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(db_path, backups_dir / f"{db_path.stem}-pre-v{pending[-1][0]}.sqlite3")

    for version, name, sql in pending:
        digest = hashlib.sha256(sql.strip().encode("utf-8")).hexdigest()
        disable_fk = "-- DISABLE_FK_FOR_ALTER" in sql
        cleaned_sql = "\n".join(
            ln for ln in sql.splitlines() if not ln.strip().startswith("--")
        )
        statements = _split_sql_statements(cleaned_sql)
        if not statements:
            continue
        if conn.in_transaction:
            conn.commit()
        old_isolation = conn.isolation_level
        conn.isolation_level = None
        try:
            if disable_fk:
                conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute("BEGIN IMMEDIATE")
            for stmt in statements:
                conn.execute(stmt)
            conn.execute(
                "INSERT INTO schema_migrations(version, name, sha256) VALUES (?, ?, ?)",
                (version, name, digest),
            )
            conn.execute(f"PRAGMA user_version = {int(version)}")
            conn.execute("COMMIT")
            if disable_fk:
                conn.execute("PRAGMA foreign_keys = ON")
                fk_violations = conn.execute("PRAGMA foreign_key_check").fetchall()
                if fk_violations:
                    raise sqlite3.IntegrityError(
                        f"Foreign key check failed after migration {version}: {fk_violations}"
                    )
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            if disable_fk:
                conn.execute("PRAGMA foreign_keys = ON")
            raise
        finally:
            conn.isolation_level = old_isolation
