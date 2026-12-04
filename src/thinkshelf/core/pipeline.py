"""Job handlers. Each runs in a worker thread with its own connections."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from thinkshelf import paths
from thinkshelf.core import db, embed, graph, jobs, records, relationships, sources
from thinkshelf.core.config import NotConfigured, load_settings
from thinkshelf.core.extract import EXTRACTOR_VERSION, extract
from thinkshelf.core.llm import LLMError, ModelClient
from thinkshelf.core.models import utcnow
from thinkshelf.wire import SourceOut

IMPORT = "import_source"
TRANSFORM = "transform_source"
EMBED = "embed_source"

# One local embedding server is the bottleneck: concurrent embed jobs race on the
# model-changed drop/re-embed and overload the endpoint, so they run one at a time.
_EMBED_LOCK = threading.Lock()


def _fail(conn: sqlite3.Connection, source_id: str, exc: Exception) -> None:
    sources.set_source_status(conn, source_id, "failed", error=str(exc)[:500])


def _source(conn: sqlite3.Connection, payload: dict[str, Any]) -> SourceOut | None:
    return sources.get_source(conn, str(payload["source_id"]))


def _settle(conn: sqlite3.Connection, source: SourceOut) -> None:
    """Finish a source without hiding a worse status or error the transform step recorded (FR-9)."""
    status = source["status"]
    settled = status if status in ("partial", "failed") else "indexed"
    sources.set_source_status(conn, source["id"], settled, error=source["error"])


def _fail_unexpected(project_id: str, payload: dict[str, Any], exc: Exception) -> None:
    """Expected failures set their own status; anything else must not leave a source 'processing'."""
    if "source_id" not in payload or not paths.project_dir(project_id).is_dir():
        return
    conn = db.open_index_db(project_id)
    try:
        sources.set_source_status(conn, str(payload["source_id"]), "failed", error=str(exc)[:500])
    finally:
        conn.close()


def run_import(project_id: str, payload: dict[str, Any]) -> None:
    """Extract one source into sections, then hand it to the transform step."""
    source_id = str(payload["source_id"])
    if not paths.project_dir(project_id).is_dir():
        return  # project deleted while this job was queued
    conn = db.open_index_db(project_id)
    app = db.open_app_db()
    try:
        source = _source(conn, payload)
        if source is None:
            raise ValueError(f"source {source_id} no longer exists")

        path = Path(source["path"])
        if not path.is_file():
            sources.set_source_status(conn, source_id, "missing", error=f"file not found: {path}")
            return

        sources.set_source_status(conn, source_id, "processing")
        try:
            # Clear derived rows before replacing sections: deleting sections cascades
            # records, but FTS5/sqlite-vec rows do not have foreign keys to cascade.
            previous = [
                row["id"]
                for row in conn.execute("SELECT id FROM record WHERE source_id = ?", (source_id,))
            ]
            embed.delete_vectors(conn, previous)
            records.delete_records(conn, source_id)
            graph.prune(conn)
            sections = extract(path)
            sources.replace_sections(conn, source_id, sections)
            with db.transaction(conn):
                conn.execute(
                    "UPDATE source SET extractor_version = ?, imported_at = ? WHERE id = ?",
                    (EXTRACTOR_VERSION, utcnow(), source_id),
                )
            sources.set_source_status(conn, source_id, "processing", section_count=len(sections))
        except Exception as exc:
            _fail(conn, source_id, exc)
            raise

        jobs.enqueue(app, project_id, TRANSFORM, {"source_id": source_id})
    finally:
        conn.close()
        app.close()


def run_transform(project_id: str, payload: dict[str, Any]) -> None:
    """Sections -> validated records, then hand it to the embedding step (FR-6, FR-22)."""
    source_id = str(payload["source_id"])
    if not paths.project_dir(project_id).is_dir():
        return
    conn = db.open_index_db(project_id)
    app = db.open_app_db()
    try:
        source = _source(conn, payload)
        if source is None:
            raise ValueError(f"source {source_id} no longer exists")

        role = load_settings(app).small
        if role is None:
            _fail(
                conn,
                source_id,
                NotConfigured("no small model configured; set the three model roles in Settings"),
            )
            return

        client = ModelClient(role)
        try:
            built, rejected = records.build_records(conn, client, source_id)
            previous = [
                row["id"]
                for row in conn.execute("SELECT id FROM record WHERE source_id = ?", (source_id,))
            ]
            # Replace the old records only once a replacement exists, so a retry during a
            # model outage keeps what the project already had.
            replaced = bool(built) or not previous
            if replaced:
                embed.delete_vectors(conn, previous)
                records.delete_records(conn, source_id)
                graph.prune(conn)
                records.store_records(conn, source_id, built)
                relationships.extract_source(conn, client, source_id)
        except (LLMError, RuntimeError) as exc:
            _fail(conn, source_id, exc)
            raise

        if not replaced:
            sources.set_source_status(
                conn,
                source_id,
                "partial",
                error=f"retry failed; kept {len(previous)} existing records",
            )
        elif rejected:
            # FR-9's "partial" means some records exist; none at all is a failure.
            sources.set_source_status(
                conn,
                source_id,
                "partial" if built else "failed",
                error=f"{len(rejected)} section(s) produced no valid record",
                section_count=None,
            )
        if replaced:
            jobs.enqueue(app, project_id, EMBED, {"source_id": source_id})
    finally:
        conn.close()
        app.close()


def run_embed(project_id: str, payload: dict[str, Any]) -> None:
    """Embed records and finish the source. Without an embedding role the index stays lexical."""
    source_id = str(payload["source_id"])
    if not paths.project_dir(project_id).is_dir():
        return
    conn = db.open_index_db(project_id)
    app = db.open_app_db()
    try:
        source = _source(conn, payload)
        if source is None:
            raise ValueError(f"source {source_id} no longer exists")

        with _EMBED_LOCK:
            role = load_settings(app).embedding
            if role is None:
                _settle(conn, source)
                return

            if embed.model_changed(conn, role.model):
                # Vectors from another model cannot be mixed in; put_settings queued every source again.
                embed.drop_all(conn)
            rows = [
                {"id": row["id"], "summary": row["summary"], "text": row["text"]}
                for row in conn.execute(
                    "SELECT id, summary, text FROM record WHERE source_id = ? ORDER BY ordinal",
                    (source_id,),
                )
            ]
            try:
                embed.store_embeddings(conn, ModelClient(role), rows)
            except (LLMError, RuntimeError) as exc:
                sources.set_source_status(conn, source_id, "partial", error=str(exc)[:500])
                return

            _settle(conn, source)
    finally:
        conn.close()
        app.close()


HANDLERS = {IMPORT: run_import, TRANSFORM: run_transform, EMBED: run_embed}


def enqueue_embed_all(app_conn: sqlite3.Connection, project_id: str) -> None:
    """Queue an embed job for every source that has records, after the embedding model changed."""
    if not paths.project_dir(project_id).is_dir():
        return
    conn = db.open_index_db(project_id)
    try:
        for row in conn.execute("SELECT DISTINCT source_id FROM record"):
            jobs.enqueue(app_conn, project_id, EMBED, {"source_id": row["source_id"]})
    finally:
        conn.close()


def run(job: dict[str, Any]) -> None:
    """Dispatch one claimed job. Payload shape is per-kind."""
    project_id, payload = str(job["project_id"]), json.loads(str(job["payload"]))
    try:
        HANDLERS[str(job["kind"])](project_id, payload)
    except Exception as exc:
        _fail_unexpected(project_id, payload, exc)
        raise
