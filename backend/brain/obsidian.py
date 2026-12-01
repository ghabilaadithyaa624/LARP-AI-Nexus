"""Obsidian knowledge brain (LARP-Nexus-Brain) with strict lifecycle governance and hybrid search."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import inspect
import json
import math
import os
from pathlib import Path
import re
from typing import Any
import uuid

import yaml

from backend.core.config import NexusConfig
from backend.core.database import NexusDatabase
from backend.security.audit import append_audit, emit_event
from backend.security.policy import redact_secrets, sanitize_untrusted_text, validate_corp_target_protection

NEXUS_BRAIN_FOLDERS: tuple[str, ...] = (
    "00_Intelligence_Council",
    "10_Agents",
    "20_Research_Experiments",
    "30_Model_Evaluations",
    "40_Corporation_Investigations",
    "50_Verified_Solutions",
    "60_Engineering_Skills",
    "70_Training_Datasets",
    "80_Improvement_Proposals",
    "90_Decisions_And_Approvals",
    "_system",
)

LIFECYCLE_STATES: tuple[str, ...] = (
    "Candidate",
    "Review required",
    "Verified",
    "Approved",
    "Disputed",
    "Superseded",
    "Rejected",
)

_DEFAULT_EXCLUDED_STATES = frozenset({"Disputed", "Superseded", "Rejected"})
_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:\|[^\]]+)?(?:#[^\]]+)?\]\]")
_EMBED_MODELS = ("nomic-embed-text:latest", "qwen3-embedding:0.6b")


def _atomic_write_text(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, target)


def _split_frontmatter(raw: str) -> tuple[dict[str, Any], str]:
    text = raw or ""
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, text
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            yaml_body = "".join(lines[1:idx])
            rest = "".join(lines[idx + 1 :])
            try:
                parsed = yaml.safe_load(yaml_body) or {}
                return (parsed if isinstance(parsed, dict) else {}), rest
            except yaml.YAMLError:
                return {}, text
    return {}, text


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


class NexusBrain:
    """Manages LARP-Nexus-Brain Obsidian markdown vault, FTS5 index, wikilinks, and optional embeddings."""

    def __init__(self, db: NexusDatabase, config: NexusConfig, gateway: Any = None) -> None:
        self.db = db
        self.config = config
        self.gateway = gateway
        self.vault_root = (self.config.data_dir / "LARP-Nexus-Brain").resolve()
        validate_corp_target_protection(self.vault_root)
        self._ensure_vault_structure()

    def _ensure_vault_structure(self) -> None:
        self.vault_root.mkdir(parents=True, exist_ok=True)
        for folder in NEXUS_BRAIN_FOLDERS:
            (self.vault_root / folder).mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _validate_folder(folder: str) -> str:
        clean = (folder or "").strip().strip("/\\").replace("\\", "/")
        top = clean.split("/", 1)[0]
        if top not in NEXUS_BRAIN_FOLDERS or ".." in clean.split("/"):
            raise ValueError(
                f"Folder '{folder}' must be inside one of the 11 Nexus Brain folders: {NEXUS_BRAIN_FOLDERS}"
            )
        return clean

    @staticmethod
    def _validate_slug(slug: str) -> str:
        clean = re.sub(r"[^a-zA-Z0-9._-]+", "-", (slug or "").strip()).strip("-")
        if not clean:
            clean = f"note-{uuid.uuid4().hex[:8]}"
        if clean.endswith(".md"):
            clean = clean[:-3]
        return clean

    @staticmethod
    def _validate_lifecycle(state: str) -> str:
        if state not in LIFECYCLE_STATES:
            raise ValueError(f"Invalid lifecycle_state '{state}'. Must be one of {LIFECYCLE_STATES}")
        return state

    def _try_embed(self, texts: list[str]) -> tuple[str, list[list[float]]]:
        if self.gateway is None or not texts:
            return "", []
        embed_fn = getattr(self.gateway, "embed_texts", None)
        if embed_fn is None:
            return "", []
        try:
            settings = self.db.settings()
        except Exception:
            settings = {}
        configured = str(settings.get("embedding_model") or "").strip()
        candidates = [configured, *_EMBED_MODELS] if configured else list(_EMBED_MODELS)

        # If a non-async or MockTransport test double is wired into gateway, respect it safely when no loop is running.
        http_client = getattr(self.gateway, "http", None)
        transport = getattr(http_client, "_transport", None)
        is_mock_gateway = transport is not None and type(transport).__name__ != "AsyncHTTPTransport"
        if is_mock_gateway or not inspect.iscoroutinefunction(embed_fn):
            async def _call(model: str) -> list[list[float]]:
                if inspect.iscoroutinefunction(embed_fn):
                    return await embed_fn(model, settings, texts)
                return embed_fn(model, settings, texts)
            try:
                asyncio.get_running_loop()
                return "", []
            except RuntimeError:
                pass
            for model in candidates:
                if not model:
                    continue
                try:
                    vecs = asyncio.run(_call(model))
                    if isinstance(vecs, list) and len(vecs) == len(texts) and vecs[0]:
                        return model, vecs
                except Exception:
                    continue
            return "", []

        # Production local Ollama path: use a thread-local sync httpx.Client so we NEVER touch
        # the main FastAPI AsyncClient across worker threads / closed event loops.
        port = int(settings.get("ollama_port") or 11434)
        endpoint = f"http://127.0.0.1:{port}"
        try:
            import httpx

            with httpx.Client(timeout=httpx.Timeout(12.0, connect=2.0), trust_env=False) as client:
                tags_resp = client.get(f"{endpoint}/api/tags")
                installed: set[str] = set()
                if tags_resp.status_code == 200:
                    for item in (tags_resp.json().get("models") or []):
                        if isinstance(item, dict) and item.get("name"):
                            installed.add(str(item["name"]))
                for model in candidates:
                    if not model:
                        continue
                    if installed and model not in installed:
                        continue
                    all_vecs: list[list[float]] = []
                    ok = True
                    for idx in range(0, len(texts), 24):
                        chunk = texts[idx : idx + 24]
                        resp = client.post(
                            f"{endpoint}/api/embed",
                            json={"model": model, "input": chunk, "keep_alive": "30s"},
                        )
                        if resp.status_code != 200:
                            ok = False
                            break
                        vecs = resp.json().get("embeddings") or []
                        if not isinstance(vecs, list) or len(vecs) != len(chunk):
                            ok = False
                            break
                        all_vecs.extend([[float(x) for x in v] for v in vecs])
                    if ok and len(all_vecs) == len(texts):
                        return model, all_vecs
        except Exception:
            return "", []
        return "", []

    def _render_markdown(
        self,
        *,
        note_id: str,
        title: str,
        lifecycle_state: str,
        provenance: str,
        modifies_model_weights: bool,
        created_at: str,
        body: str,
        links: list[str],
        metadata: dict[str, Any],
    ) -> str:
        frontmatter: dict[str, Any] = {
            "id": note_id,
            "title": title,
            "lifecycle_state": lifecycle_state,
            "source_provenance": provenance,
            "modifies_model_weights": bool(modifies_model_weights),
            "created_at": created_at,
        }
        for k, v in (metadata or {}).items():
            if k not in frontmatter:
                frontmatter[k] = v

        yaml_block = yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True).strip()
        rendered_body = body.strip()
        existing_links = set(_WIKILINK_RE.findall(rendered_body))
        missing_links = [lnk for lnk in links if lnk and lnk not in existing_links]
        if missing_links:
            bullets = "\n".join(f"- [[{lnk}]]" for lnk in missing_links)
            rendered_body = f"{rendered_body}\n\n## Related Notes\n{bullets}"
        return f"---\n{yaml_block}\n---\n\n{rendered_body}\n"

    def _sync_links(self, conn: Any, note_id: str, target_slugs: list[str]) -> None:
        conn.execute("DELETE FROM brain_links WHERE source_note_id=?", (note_id,))
        for raw_target in dict.fromkeys(s.strip() for s in target_slugs if s and s.strip()):
            target_slug = raw_target.rsplit("/", 1)[-1]
            row = conn.execute(
                "SELECT id FROM brain_notes WHERE slug=? OR rel_path LIKE ? LIMIT 1",
                (target_slug, f"%/{target_slug}.md"),
            ).fetchone()
            target_note_id = str(row["id"]) if row else None
            lid = f"blnk_{hashlib.sha256(f'{note_id}:{raw_target}'.encode('utf-8')).hexdigest()[:16]}"
            conn.execute(
                """INSERT OR IGNORE INTO brain_links(id, source_note_id, target_slug, target_note_id, link_type)
                VALUES (?, ?, ?, ?, 'wikilink')""",
                (lid, note_id, raw_target, target_note_id),
            )

    def write_note(
        self,
        folder: str,
        slug: str,
        title: str,
        content: str,
        *,
        lifecycle_state: str = "Candidate",
        provenance: str = "",
        links: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        modifies_model_weights: bool = False,
    ) -> dict[str, Any]:
        """Sanitize, format with frontmatter + wikilinks, atomically write, and index a Nexus Brain note."""
        clean_folder = self._validate_folder(folder)
        clean_slug = self._validate_slug(slug)
        valid_state = self._validate_lifecycle(lifecycle_state)
        rel_path = f"{clean_folder}/{clean_slug}.md"
        target_path = (self.vault_root / rel_path).resolve()
        if not target_path.is_relative_to(self.vault_root):
            raise ValueError(f"Note target escapes vault root: {rel_path}")
        validate_corp_target_protection(target_path)

        sanitized_title, title_flags = sanitize_untrusted_text(title or clean_slug)
        sanitized_body, body_flags = sanitize_untrusted_text(content or "")
        safe_title = redact_secrets(sanitized_title).strip() or clean_slug
        safe_body = redact_secrets(sanitized_body)
        safe_provenance = redact_secrets(provenance or "nexus_internal")

        extracted_links = _WIKILINK_RE.findall(safe_body)
        all_links = list(dict.fromkeys([*(links or []), *extracted_links]))
        note_id = f"note_{hashlib.sha256(rel_path.encode('utf-8')).hexdigest()[:16]}"
        created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        meta = dict(metadata or {})
        if title_flags or body_flags:
            meta["sanitization_flags"] = sorted(set([*title_flags, *body_flags]))

        markdown = self._render_markdown(
            note_id=note_id,
            title=safe_title,
            lifecycle_state=valid_state,
            provenance=safe_provenance,
            modifies_model_weights=modifies_model_weights,
            created_at=created_at,
            body=safe_body,
            links=all_links,
            metadata=meta,
        )
        _atomic_write_text(target_path, markdown)
        content_sha256 = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
        excerpt = safe_body[:4000]

        embed_model, vecs = self._try_embed([f"{safe_title}\n{excerpt[:1500]}"])
        embedding = vecs[0] if vecs else []

        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO brain_notes(
                    id, folder, slug, rel_path, title, lifecycle_state, source_provenance,
                    modifies_model_weights, links_json, metadata_json, content_sha256,
                    embedding_model, embedding_json, content_excerpt, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    title=excluded.title,
                    lifecycle_state=excluded.lifecycle_state,
                    source_provenance=excluded.source_provenance,
                    modifies_model_weights=excluded.modifies_model_weights,
                    links_json=excluded.links_json,
                    metadata_json=excluded.metadata_json,
                    content_sha256=excluded.content_sha256,
                    embedding_model=excluded.embedding_model,
                    embedding_json=excluded.embedding_json,
                    content_excerpt=excluded.content_excerpt,
                    updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')""",
                (
                    note_id,
                    clean_folder,
                    clean_slug,
                    rel_path,
                    safe_title,
                    valid_state,
                    safe_provenance,
                    1 if modifies_model_weights else 0,
                    json.dumps(all_links, ensure_ascii=False),
                    json.dumps(meta, ensure_ascii=False),
                    content_sha256,
                    embed_model,
                    json.dumps(embedding),
                    excerpt,
                    created_at,
                    created_at,
                ),
            )
            self._sync_links(conn, note_id, all_links)
            append_audit(
                conn,
                actor="agent_mnemos",
                category="brain",
                action="write_note",
                target_ref=note_id,
                detail={"rel_path": rel_path, "lifecycle_state": valid_state},
            )

        emit_event(
            self.db,
            event_type="brain_note_written",
            actor="agent_mnemos",
            summary=f"Wrote Obsidian note {rel_path} ({valid_state})",
            detail={"note_id": note_id, "rel_path": rel_path, "lifecycle_state": valid_state},
        )
        return self.get_note(note_id)

    @staticmethod
    def _classify_corp_note_state(frontmatter: dict[str, Any], body: str) -> str:
        fm_status = " ".join(
            str(frontmatter.get(k) or "")
            for k in ("lifecycle_state", "status", "audit_status", "project_status", "verdict")
        ).upper()
        upper_body = (body or "")[:1200].upper()
        if "SUPERSEDED" in fm_status:
            return "Superseded"
        if "DISPUTED" in fm_status or "REJECTED" in fm_status:
            return "Disputed"
        if "FAILED" in fm_status or "RESOLUTION STATUS: UNRESOLVED" in upper_body:
            return "Disputed"
        if any(tok in fm_status for tok in ("APPROVED", "RATIFIED", "VERIFIED", "COMPLETED", "PASSED")):
            return "Approved"
        return "Review required"

    def index_corporation_brain_readonly(self) -> dict[str, Any]:
        """Read LARP-Corporation-Brain strictly read-only, sanitize, flag disputed/superseded, and index into FTS5."""
        corp_brain = self.config.corp_brain_dir
        if not corp_brain.is_dir():
            return {
                "corp_brain_exists": False,
                "indexed": 0,
                "approved_indexed": 0,
                "flagged_disputed": 0,
                "flagged_superseded": 0,
                "sanitized_warnings": 0,
                "embedding_model": "",
            }

        indexed = 0
        approved_indexed = 0
        flagged_disputed = 0
        flagged_superseded = 0
        sanitized_warnings = 0
        embedding_model_used = ""

        md_files = sorted(
            p
            for p in corp_brain.rglob("*.md")
            if ".obsidian" not in p.parts and "_system" not in p.parts
        )
        prepared: list[dict[str, Any]] = []
        for md_path in md_files:
            rel_posix = md_path.relative_to(corp_brain).as_posix()
            raw_text = md_path.read_text(encoding="utf-8", errors="replace")
            fm, raw_body = _split_frontmatter(raw_text)
            state = self._classify_corp_note_state(fm, raw_body)
            if state == "Disputed":
                flagged_disputed += 1
            elif state == "Superseded":
                flagged_superseded += 1
            elif state == "Approved":
                approved_indexed += 1

            clean_body, flags = sanitize_untrusted_text(raw_body)
            if flags:
                sanitized_warnings += 1
            clean_body = redact_secrets(clean_body)

            raw_title = str(fm.get("title") or "").strip()
            if not raw_title:
                m_h1 = re.search(r"(?m)^#\s+(.+)$", clean_body)
                raw_title = m_h1.group(1).strip() if m_h1 else md_path.stem.replace("_", " ")
            safe_title, t_flags = sanitize_untrusted_text(raw_title)
            if t_flags:
                sanitized_warnings += 1
            safe_title = redact_secrets(safe_title)

            links = list(dict.fromkeys(_WIKILINK_RE.findall(clean_body)))
            corp_rel = f"corp_ro/{rel_posix}"
            note_id = f"cnote_{hashlib.sha256(corp_rel.encode('utf-8')).hexdigest()[:16]}"
            folder = rel_posix.split("/", 1)[0] if "/" in rel_posix else "_corp_root"
            slug = md_path.stem
            excerpt = clean_body[:4000]
            content_sha = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
            meta = {
                "corp_readonly": True,
                "corp_rel_path": rel_posix,
                "corp_frontmatter": {k: str(v) for k, v in fm.items() if isinstance(v, (str, int, float, bool))},
                "sanitization_flags": sorted(set([*flags, *t_flags])),
            }
            prepared.append(
                {
                    "note_id": note_id,
                    "folder": folder,
                    "slug": slug,
                    "corp_rel": corp_rel,
                    "rel_posix": rel_posix,
                    "safe_title": safe_title,
                    "state": state,
                    "links": links,
                    "meta": meta,
                    "content_sha": content_sha,
                    "excerpt": excerpt,
                    "embed_text": f"{safe_title}\n{excerpt[:1500]}",
                }
            )

        embed_texts_list = [item["embed_text"] for item in prepared]
        emb_model, batch_vecs = self._try_embed(embed_texts_list)
        if emb_model:
            embedding_model_used = emb_model

        with self.db.connect() as conn:
            for idx, item in enumerate(prepared):
                embedding = batch_vecs[idx] if (emb_model and idx < len(batch_vecs)) else []
                conn.execute(
                    """INSERT INTO brain_notes(
                        id, folder, slug, rel_path, title, lifecycle_state, source_provenance,
                        modifies_model_weights, links_json, metadata_json, content_sha256,
                        embedding_model, embedding_json, content_excerpt
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(rel_path) DO UPDATE SET
                        title=excluded.title,
                        lifecycle_state=excluded.lifecycle_state,
                        links_json=excluded.links_json,
                        metadata_json=excluded.metadata_json,
                        content_sha256=excluded.content_sha256,
                        embedding_model=excluded.embedding_model,
                        embedding_json=excluded.embedding_json,
                        content_excerpt=excluded.content_excerpt,
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')""",
                    (
                        item["note_id"],
                        item["folder"],
                        item["slug"],
                        item["corp_rel"],
                        item["safe_title"],
                        item["state"],
                        f"LARP-Corporation-Brain/{item['rel_posix']}",
                        json.dumps(item["links"], ensure_ascii=False),
                        json.dumps(item["meta"], ensure_ascii=False),
                        item["content_sha"],
                        emb_model,
                        json.dumps(embedding),
                        item["excerpt"],
                    ),
                )
                self._sync_links(conn, item["note_id"], item["links"])
                indexed += 1

        with self.db.connect() as conn:
            append_audit(
                conn,
                actor="agent_mnemos",
                category="brain",
                action="index_corporation_brain_readonly",
                target_ref="LARP-Corporation-Brain",
                detail={
                    "indexed": indexed,
                    "approved_indexed": approved_indexed,
                    "flagged_disputed": flagged_disputed,
                    "flagged_superseded": flagged_superseded,
                },
            )
        emit_event(
            self.db,
            event_type="corp_brain_indexed",
            actor="agent_mnemos",
            summary=f"Indexed {indexed} read-only Corp Brain notes ({flagged_disputed} disputed flagged)",
            detail={"indexed": indexed, "flagged_disputed": flagged_disputed},
        )
        return {
            "corp_brain_exists": True,
            "indexed": indexed,
            "approved_indexed": approved_indexed,
            "flagged_disputed": flagged_disputed,
            "flagged_superseded": flagged_superseded,
            "sanitized_warnings": sanitized_warnings,
            "embedding_model": embedding_model_used,
        }

    @staticmethod
    def _row_to_note(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["modifies_model_weights"] = bool(item.get("modifies_model_weights"))
        item["links"] = json.loads(item.pop("links_json") or "[]")
        item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
        item["has_embedding"] = bool(json.loads(item.pop("embedding_json") or "[]"))
        return item

    def get_note(self, note_id: str) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM brain_notes WHERE id=?", (note_id,)).fetchone()
        if not row:
            raise ValueError(f"Unknown brain note: {note_id}")
        return self._row_to_note(row)

    def list_notes(
        self, folder: str | None = None, lifecycle_state: str | None = None
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if folder:
            clauses.append("folder=?")
            params.append(folder)
        if lifecycle_state:
            clauses.append("lifecycle_state=?")
            params.append(lifecycle_state)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.db.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM brain_notes {where} ORDER BY updated_at DESC LIMIT 500",
                params,
            ).fetchall()
        return [self._row_to_note(r) for r in rows]

    def search_notes(
        self,
        query: str,
        *,
        mode: str = "hybrid",
        lifecycle_filter: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Search Nexus & read-only Corporation notes via FTS5 BM25 + optional cosine vector similarity."""
        safe_limit = max(1, min(int(limit), 100))
        tokens = re.findall(r"[A-Za-z0-9_]+", (query or "").strip())
        if lifecycle_filter and lifecycle_filter.upper() != "ALL":
            allowed_states = {s.strip() for s in lifecycle_filter.split(",") if s.strip()}
        elif lifecycle_filter and lifecycle_filter.upper() == "ALL":
            allowed_states = set(LIFECYCLE_STATES)
        else:
            allowed_states = set(LIFECYCLE_STATES) - _DEFAULT_EXCLUDED_STATES

        lexical_scores: dict[str, float] = {}
        rows_by_id: dict[str, dict[str, Any]] = {}

        with self.db.connect() as conn:
            if tokens and mode in ("hybrid", "fts", "lexical"):
                fts_expr = " OR ".join(f'"{tok}"' for tok in tokens[:16])
                try:
                    fts_rows = conn.execute(
                        """SELECT n.*, bm25(brain_notes_fts) AS rank
                        FROM brain_notes_fts
                        JOIN brain_notes n ON n.rowid = brain_notes_fts.rowid
                        WHERE brain_notes_fts MATCH ?
                        ORDER BY rank ASC
                        LIMIT ?""",
                        (fts_expr, safe_limit * 5),
                    ).fetchall()
                except Exception:
                    fts_rows = []
                for idx, r in enumerate(fts_rows):
                    if str(r["lifecycle_state"]) not in allowed_states:
                        continue
                    nid = str(r["id"])
                    # bm25 returns negative numbers where more negative is better.
                    raw_rank = float(r["rank"]) if r["rank"] is not None else -float(len(fts_rows) - idx)
                    score = 1.0 / (1.0 + math.exp(raw_rank)) if -50 < raw_rank < 50 else (1.0 if raw_rank <= 0 else 0.0)
                    lexical_scores[nid] = max(lexical_scores.get(nid, 0.0), score)
                    rows_by_id[nid] = dict(r)

            if not rows_by_id and (query or "").strip():
                like_term = f"%{(query or '').strip()}%"
                like_rows = conn.execute(
                    """SELECT * FROM brain_notes
                    WHERE title LIKE ? OR content_excerpt LIKE ? OR slug LIKE ?
                    ORDER BY updated_at DESC LIMIT ?""",
                    (like_term, like_term, like_term, safe_limit * 3),
                ).fetchall()
                for r in like_rows:
                    if str(r["lifecycle_state"]) not in allowed_states:
                        continue
                    nid = str(r["id"])
                    lexical_scores[nid] = 0.5
                    rows_by_id[nid] = dict(r)

            query_vec: list[float] = []
            if mode in ("hybrid", "vector") and (query or "").strip():
                _, qvecs = self._try_embed([query])
                if qvecs:
                    query_vec = qvecs[0]

            vector_scores: dict[str, float] = {}
            if query_vec and mode in ("hybrid", "vector"):
                vec_rows = conn.execute(
                    "SELECT * FROM brain_notes WHERE embedding_json != '[]' AND embedding_json != ''"
                ).fetchall()
                for r in vec_rows:
                    if str(r["lifecycle_state"]) not in allowed_states:
                        continue
                    nid = str(r["id"])
                    vec = json.loads(r["embedding_json"] or "[]")
                    sim = _cosine_similarity(query_vec, vec)
                    if sim > 0.0:
                        vector_scores[nid] = sim
                        rows_by_id.setdefault(nid, dict(r))

        if not tokens and not rows_by_id:
            return [
                n
                for n in self.list_notes()
                if n["lifecycle_state"] in allowed_states
            ][:safe_limit]

        scored: list[tuple[float, dict[str, Any]]] = []
        for nid, raw in rows_by_id.items():
            lex = lexical_scores.get(nid, 0.0)
            vec = vector_scores.get(nid, 0.0)
            if mode == "vector" and vector_scores:
                final_score = vec
            elif mode == "hybrid" and vector_scores:
                final_score = 0.55 * lex + 0.45 * vec
            else:
                final_score = lex
            note = self._row_to_note(raw)
            note["score"] = round(float(final_score), 4)
            scored.append((final_score, note))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored[:safe_limit]]

    def transition_state(
        self, note_id: str, new_state: str, actor: str, reason: str = ""
    ) -> dict[str, Any]:
        """Transition a Nexus Brain note across valid lifecycle states with audit trail."""
        valid_state = self._validate_lifecycle(new_state)
        note = self.get_note(note_id)
        prev_state = note["lifecycle_state"]
        rel_path = note["rel_path"]

        if not rel_path.startswith("corp_ro/"):
            disk_path = (self.vault_root / rel_path).resolve()
            if disk_path.is_file() and disk_path.is_relative_to(self.vault_root):
                raw_text = disk_path.read_text(encoding="utf-8", errors="replace")
                fm, body = _split_frontmatter(raw_text)
                fm["lifecycle_state"] = valid_state
                fm["updated_by"] = actor
                if reason:
                    fm["transition_reason"] = reason
                yaml_block = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True).strip()
                _atomic_write_text(disk_path, f"---\n{yaml_block}\n---\n\n{body.lstrip()}")

        with self.db.connect() as conn:
            conn.execute(
                "UPDATE brain_notes SET lifecycle_state=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                (valid_state, note_id),
            )
            append_audit(
                conn,
                actor=actor,
                category="brain",
                action="transition_state",
                target_ref=note_id,
                detail={"from": prev_state, "to": valid_state, "reason": reason},
            )
        emit_event(
            self.db,
            event_type="brain_state_transition",
            actor=actor,
            summary=f"Note {note_id}: {prev_state} -> {valid_state}",
            detail={"note_id": note_id, "from": prev_state, "to": valid_state, "reason": reason},
        )
        return self.get_note(note_id)
