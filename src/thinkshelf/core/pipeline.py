"""Job handlers. Each runs in a worker thread with its own connections."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from thinkshelf import paths
from thinkshelf.core import db, embed, graph, jobs, records, relationships, sources, vision
from thinkshelf.core.config import ModelRole, load_settings
from thinkshelf.core.extract import EXTRACTOR_VERSION, Describer, extract
from thinkshelf.core.llm import LLMError, ModelClient
from thinkshelf.core.models import utcnow
from thinkshelf.wire import SourceOut

IMPORT = "import_source"
TRANSFORM = "transform_source"
EMBED = "embed_source"

# One local model server (LM Studio) JIT-loads one model at a time; a vision
# import and an embed job running together cancel each other's model load.
_MODEL_LOCK = threading.Lock()
_EMBED_ATTEMPTS = ((1, 0.0), (2, 2.0), (3, 5.0))


def _fail(conn: sqlite3.Connection, source_id: str, exc: Exception) -> None:
    sources.set_source_status(conn, source_id, "failed", error=str(exc)[:500], note="")


def _source(conn: sqlite3.Connection, payload: dict[str, Any]) -> SourceOut | None:
    return sources.get_source(conn, str(payload["source_id"]))


def _settle(conn: sqlite3.Connection, source: SourceOut) -> None:
    """Finish a source without hiding a worse status or error the transform step recorded (FR-9)."""
    status = source["status"]
    settled = status if status in ("partial", "failed") else "indexed"
    sources.set_source_status(
        conn, source["id"], settled, error=source["error"], note=""
    )


def _fail_unexpected(project_id: str, payload: dict[str, Any], exc: Exception) -> None:
    """Expected failures set their own status; anything else must not leave a source 'processing'."""
    if "source_id" not in payload or not paths.project_dir(project_id).is_dir():
        return
    conn = db.open_index_db(project_id)
    try:
        sources.set_source_status(
            conn, str(payload["source_id"]), "failed", error=str(exc)[:500]
        )
    finally:
        conn.close()


def _describer(
    conn: sqlite3.Connection, role: ModelRole, source_id: str
) -> Describer:
    """A vision describer: persistent per-image cache plus live status notes."""
    client = ModelClient(role)
    cache: dict[str, str] = {
        str(row["digest"]): str(row["description"])
        for row in conn.execute("SELECT digest, description FROM image_description")
    }

    def call(digest: str, image: bytes, mime: str, section_text: str) -> str:
        return vision.describe_image(client, image, mime, section_text)

    def report(count: int) -> None:
        sources.set_source_status(
            conn, source_id, "processing", note=f"describing image {count}"
        )

    return Describer(
        model=role.model,
        call=call,
        cache=cache,
        report=report,
        close=client.close,
    )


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
            sources.set_source_status(
                conn, source_id, "missing", error=f"file not found: {path}"
            )
            return

        sources.set_source_status(conn, source_id, "processing", note="")
        try:
            # Clear derived rows before replacing sections: deleting sections cascades
            # records, but FTS5/sqlite-vec rows do not have foreign keys to cascade.
            previous = [
                row["id"]
                for row in conn.execute(
                    "SELECT id FROM record WHERE source_id = ?", (source_id,)
                )
            ]
            embed.delete_vectors(conn, previous)
            records.delete_records(conn, source_id)
            graph.prune(conn)
            describer: Describer | None = None
            vision_role = load_settings(app).vision
            if vision_role is not None:
                describer = _describer(conn, vision_role, source_id)
            try:
                if describer is not None:
                    # LM Studio JIT-loads one model at a time: a vision import and an
                    # embed job at once cancel each other's model load (HTTP 400).
                    with _MODEL_LOCK:
                        sections = extract(path, describer)
                else:
                    sections = extract(path)
            finally:
                if describer is not None:
                    describer.close()
            if describer is not None and describer.cache:
                with db.transaction(conn):
                    for digest, description in describer.cache.items():
                        conn.execute(
                            "INSERT OR IGNORE INTO image_description "
                            "(digest, description, model, created_at) VALUES (?, ?, ?, ?)",
                            (digest, description, describer.model, utcnow()),
                        )
            sources.replace_sections(conn, source_id, sections)
            with db.transaction(conn):
                conn.execute(
                    "UPDATE source SET extractor_version = ?, imported_at = ? WHERE id = ?",
                    (EXTRACTOR_VERSION, utcnow(), source_id),
                )
            if describer is not None and describer.failures:
                # The usable sections indexed; the undcribed images stay empty (FR-22).
                sources.set_source_status(
                    conn,
                    source_id,
                    "partial",
                    error=(
                        f"{describer.failures} image description(s) failed; "
                        f"first: {describer.first_error}"
                    ),
                    note="",
                )
            else:
                sources.set_source_status(
                    conn,
                    source_id,
                    "processing",
                    section_count=len(sections),
                    note="",
                )
        except Exception as exc:
            _fail(conn, source_id, exc)
            raise

        jobs.enqueue(app, project_id, TRANSFORM, {"source_id": source_id})
    finally:
        conn.close()
        app.close()


def run_transform(project_id: str, payload: dict[str, Any]) -> None:
    """Sections -> records, then hand it to the embedding step (FR-6). Pure code: no model."""
    source_id = str(payload["source_id"])
    if not paths.project_dir(project_id).is_dir():
        return
    conn = db.open_index_db(project_id)
    app = db.open_app_db()
    try:
        source = _source(conn, payload)
        if source is None:
            raise ValueError(f"source {source_id} no longer exists")

        built = records.build_records(conn, source_id)
        previous = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM record WHERE source_id = ?", (source_id,)
            )
        ]
        embed.delete_vectors(conn, previous)
        records.delete_records(conn, source_id)
        graph.prune(conn)
        records.store_records(conn, source_id, built)
        relationships.extract_source(conn, source_id)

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

        with _MODEL_LOCK:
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
                for attempt, delay in _EMBED_ATTEMPTS:
                    if delay:
                        # LM Studio cancels a JIT model load while another model is
                        # active; a short wait lets the swap settle (FR-9).
                        time.sleep(delay)
                    try:
                        embed.store_embeddings(conn, ModelClient(role), rows)
                        break
                    except (LLMError, RuntimeError):
                        if attempt == _EMBED_ATTEMPTS[-1][0]:
                            raise
                else:
                    raise RuntimeError("no embedding attempt ran")
            except (LLMError, RuntimeError) as exc:
                sources.set_source_status(
                    conn, source_id, "partial", error=str(exc)[:500]
                )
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
