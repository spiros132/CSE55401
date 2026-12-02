"""Job handlers. Each runs in a worker thread with its own connections."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from thinkshelf import paths
from thinkshelf.core import db, embed, graph, jobs, records, sources
from thinkshelf.core.config import NotConfigured, load_settings
from thinkshelf.core.extract import EXTRACTOR_VERSION, extract
from thinkshelf.core.llm import LLMError, ModelClient
from thinkshelf.core.models import utcnow
from thinkshelf.wire import SourceOut

IMPORT = "import_source"
TRANSFORM = "transform_source"
EMBED = "embed_source"


def _fail(conn: sqlite3.Connection, source_id: str, exc: Exception) -> None:
    sources.set_source_status(conn, source_id, "failed", error=str(exc)[:500])


def _source(conn: sqlite3.Connection, payload: dict[str, Any]) -> SourceOut | None:
    return sources.get_source(conn, str(payload["source_id"]))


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
            previous = [
                row["id"]
                for row in conn.execute("SELECT id FROM record WHERE source_id = ?", (source_id,))
            ]
            embed.delete_vectors(conn, previous)
            records.delete_records(conn, source_id)

            built, rejected = records.build_records(conn, client, source_id)
            records.store_records(conn, source_id, built)
            graph.reindex(conn, source_id)
        except (LLMError, RuntimeError) as exc:
            _fail(conn, source_id, exc)
            raise

        if rejected:
            sources.set_source_status(
                conn,
                source_id,
                "partial",
                error=f"{len(rejected)} section(s) produced no valid record",
                section_count=None,
            )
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

        role = load_settings(app).embedding
        if role is None:
            sources.set_source_status(conn, source_id, "indexed", error=None)
            return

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

        settled = "partial" if source["status"] == "partial" else "indexed"
        sources.set_source_status(conn, source_id, settled, error=source["error"])
    finally:
        conn.close()
        app.close()


HANDLERS = {IMPORT: run_import, TRANSFORM: run_transform, EMBED: run_embed}


def run(job: dict[str, Any]) -> None:
    """Dispatch one claimed job. Payload shape is per-kind."""
    HANDLERS[str(job["kind"])](str(job["project_id"]), json.loads(str(job["payload"])))
