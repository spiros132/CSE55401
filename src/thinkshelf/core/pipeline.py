"""Job handlers. Each runs in a worker thread with its own project connection."""

from __future__ import annotations

import json
from pathlib import Path

from thinkshelf import paths
from thinkshelf.core import db, sources
from thinkshelf.core.extract import EXTRACTOR_VERSION, extract
from thinkshelf.core.models import utcnow


def run_import(project_id: str, payload: dict) -> None:
    """Extract one source into sections. Raises so the worker can record the failure."""
    source_id = payload["source_id"]
    if not paths.project_dir(project_id).is_dir():
        return  # project deleted while this job was queued
    conn = db.open_index_db(project_id)
    try:
        source = sources.get_source(conn, source_id)
        if source is None:
            raise ValueError(f"source {source_id} no longer exists")

        path = Path(source["path"])
        if not path.is_file():
            sources.set_source_status(conn, source_id, "missing", error=f"file not found: {path}")
            return

        sources.set_source_status(conn, source_id, "processing")
        try:
            sections = extract(path)
            sources.replace_sections(conn, source_id, sections)
            with db.transaction(conn):
                conn.execute(
                    "UPDATE source SET extractor_version = ?, imported_at = ? WHERE id = ?",
                    (EXTRACTOR_VERSION, utcnow(), source_id),
                )
            sources.set_source_status(conn, source_id, "indexed", section_count=len(sections))
        except Exception as exc:
            sources.set_source_status(conn, source_id, "failed", error=str(exc)[:500])
            raise
    finally:
        conn.close()


HANDLERS = {"import_source": run_import}


def run(job: dict) -> None:
    """Dispatch one claimed job. Payload shape is per-kind."""
    HANDLERS[job["kind"]](job["project_id"], json.loads(job["payload"]))
