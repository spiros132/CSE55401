"""Source registry and import bookkeeping (FR-2, FR-3, FR-9)."""

from __future__ import annotations

import hashlib
import sqlite3
import uuid
from pathlib import Path
from typing import cast

from thinkshelf.core import db, jobs
from thinkshelf.core.extract import EXTRACTOR_VERSION, SUPPORTED_SUFFIXES
from thinkshelf.core.models import SOURCE_TYPES, Section, utcnow
from thinkshelf.wire import AddSourcesOut, SectionOut, SourceOut

IMPORT_JOB = "import_source"


def expand_paths(raw_paths: list[str]) -> tuple[list[Path], list[str]]:
    """Expand folders into supported files, reporting anything skipped."""
    accepted: list[Path] = []
    rejected: list[str] = []
    for raw in raw_paths:
        path = Path(raw).expanduser()
        if not path.is_absolute():
            # The daemon's cwd is not the user's, so relative paths mean nothing here.
            raise ValueError(f"path must be absolute: {raw}")
        if path.is_dir():
            for candidate in sorted(path.rglob("*")):
                if candidate.suffix.lower() in SUPPORTED_SUFFIXES and candidate.is_file():
                    accepted.append(candidate)
                elif candidate.is_file():
                    rejected.append(str(candidate))
        elif path.is_file():
            if path.suffix.lower() in SUPPORTED_SUFFIXES:
                accepted.append(path.resolve())
            else:
                rejected.append(str(path))
        else:
            rejected.append(str(path))
    return accepted, [str(item) for item in rejected]


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def list_sources(conn: sqlite3.Connection) -> list[SourceOut]:
    # The SQL schema is the contract; sqlite has no types to check against.
    return [
        cast(SourceOut, dict(row))
        for row in conn.execute("SELECT * FROM source ORDER BY imported_at DESC, name")
    ]


def get_source(conn: sqlite3.Connection, source_id: str) -> SourceOut | None:
    row = conn.execute("SELECT * FROM source WHERE id = ?", (source_id,)).fetchone()
    return cast(SourceOut, dict(row)) if row is not None else None


def add_sources(
    app_conn: sqlite3.Connection,
    index_conn: sqlite3.Connection,
    project_id: str,
    raw_paths: list[str],
    source_type: str,
) -> AddSourcesOut:
    if source_type not in SOURCE_TYPES:
        raise ValueError(f"unknown source type: {source_type}")

    accepted, rejected = expand_paths(raw_paths)
    added: list[SourceOut] = []
    skipped: list[SourceOut] = []

    for path in accepted:
        path = path.resolve()
        # shortcut: hashing runs in the request thread; move it into the job if large files stall add.
        digest = _sha256(path)
        stat = path.stat()
        existing = index_conn.execute(
            "SELECT * FROM source WHERE path = ?", (str(path),)
        ).fetchone()

        # FR-8: an unchanged source is not re-extracted.
        if (
            existing
            and existing["sha256"] == digest
            and existing["extractor_version"] == EXTRACTOR_VERSION
            and existing["status"] in ("indexed", "partial")
        ):
            skipped.append(cast(SourceOut, dict(existing)))
            continue

        now = utcnow()
        if existing:
            source_id = existing["id"]
            with db.transaction(index_conn):
                index_conn.execute(
                    "UPDATE source SET sha256 = ?, size = ?, mtime = ?, source_type = ?, "
                    "status = 'pending', error = NULL, imported_at = ? WHERE id = ?",
                    (digest, stat.st_size, stat.st_mtime, source_type, now, source_id),
                )
        else:
            source_id = uuid.uuid4().hex[:12]
            with db.transaction(index_conn):
                index_conn.execute(
                    "INSERT INTO source (id, path, name, source_type, sha256, size, mtime, "
                    "extractor_version, status, imported_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                    (
                        source_id,
                        str(path),
                        path.name,
                        source_type,
                        digest,
                        stat.st_size,
                        stat.st_mtime,
                        EXTRACTOR_VERSION,
                        now,
                    ),
                )

        jobs.enqueue(app_conn, project_id, IMPORT_JOB, {"source_id": source_id})
        stored = get_source(index_conn, source_id)
        assert stored is not None, "source vanished right after upsert"
        added.append(stored)

    return {"added": added, "skipped": skipped, "rejected": rejected}


def retry_source(
    app_conn: sqlite3.Connection, index_conn: sqlite3.Connection, project_id: str, source_id: str
) -> SourceOut | None:
    source = get_source(index_conn, source_id)
    if source is None:
        return None
    with db.transaction(index_conn):
        index_conn.execute(
            "UPDATE source SET status = 'pending', error = NULL WHERE id = ?", (source_id,)
        )
    jobs.enqueue(app_conn, project_id, IMPORT_JOB, {"source_id": source_id})
    return get_source(index_conn, source_id)


def set_source_status(
    conn: sqlite3.Connection,
    source_id: str,
    status: str,
    *,
    error: str | None = None,
    section_count: int | None = None,
) -> None:
    with db.transaction(conn):
        conn.execute(
            "UPDATE source SET status = ?, error = ?, "
            "section_count = COALESCE(?, section_count) WHERE id = ?",
            (status, error, section_count, source_id),
        )


def replace_sections(conn: sqlite3.Connection, source_id: str, sections: list[Section]) -> None:
    with db.transaction(conn):
        conn.execute("DELETE FROM section WHERE source_id = ?", (source_id,))
        conn.executemany(
            "INSERT INTO section (source_id, ordinal, kind, title, page_no, text, has_text, "
            "image_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    source_id,
                    section.ordinal,
                    section.kind,
                    section.title,
                    section.page_no,
                    section.text,
                    int(section.has_text),
                    section.image_path,
                )
                for section in sections
            ],
        )


def list_sections(conn: sqlite3.Connection, source_id: str) -> list[SectionOut]:
    # The SQL schema is the contract; sqlite has no types to check against.
    return [
        cast(SectionOut, dict(row))
        for row in conn.execute(
            "SELECT * FROM section WHERE source_id = ? ORDER BY ordinal", (source_id,)
        )
    ]
