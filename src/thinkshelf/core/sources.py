"""Source registry and import bookkeeping (FR-2, FR-3, FR-9)."""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import uuid
from pathlib import Path
from typing import cast

from thinkshelf import paths
from thinkshelf.core import db, embed, graph, jobs, records
from thinkshelf.core.extract import EXTRACTOR_VERSION, SUPPORTED_SUFFIXES
from thinkshelf.core.models import SOURCE_TYPES, Section, utcnow
from thinkshelf.wire import AddSourcesOut, SectionOut, SourceOut

IMPORT_JOB = "import_source"
TRANSFORM_JOB = "transform_source"
# shortcut: only dot-folders and node_modules are skipped, extend when a real folder needs it
SKIPPED_DIRS = {"node_modules"}


def _is_junk(name: str) -> bool:
    return name.startswith(".") or name in SKIPPED_DIRS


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
                # Tooling folders are never research material, and each file costs model calls.
                if any(
                    _is_junk(part) for part in candidate.relative_to(path).parts[:-1]
                ):
                    continue
                if (
                    candidate.suffix.lower() in SUPPORTED_SUFFIXES
                    and candidate.is_file()
                ):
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
    return list(dict.fromkeys(path.resolve() for path in accepted)), [
        str(item) for item in rejected
    ]


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _copy_into(project_id: str, path: Path, digest: str) -> Path:
    """Copy a source into the project, reusing an identical copy and never overwriting."""
    folder = paths.project_dir(project_id) / "sources"
    folder.mkdir(parents=True, exist_ok=True)
    candidate = folder / path.name
    number = 1
    while candidate.exists():
        if _sha256(candidate) == digest:
            return candidate
        number += 1
        candidate = folder / f"{path.stem}-{number}{path.suffix}"
    shutil.copy2(path, candidate)
    return candidate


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
    copy: bool = False,
) -> AddSourcesOut:
    if source_type not in SOURCE_TYPES:
        raise ValueError(f"unknown source type: {source_type}")

    accepted, rejected = expand_paths(raw_paths)
    added: list[SourceOut] = []
    skipped: list[SourceOut] = []
    seen_targets: set[Path] = set()

    for path in accepted:
        path = path.resolve()
        # shortcut: hashing runs in the request thread; move it into the job if large files stall add.
        digest = _sha256(path)
        target = _copy_into(project_id, path, digest) if copy else path
        if target in seen_targets:
            continue
        seen_targets.add(target)
        stat = target.stat()
        existing = index_conn.execute(
            "SELECT * FROM source WHERE path = ?", (str(target),)
        ).fetchone()

        # FR-8: an unchanged source is not re-extracted.
        if (
            existing
            and existing["sha256"] == digest
            and existing["extractor_version"] == EXTRACTOR_VERSION
            and existing["status"] in ("indexed", "partial")
        ):
            row = dict(existing)
            if row["source_type"] != source_type:
                # Re-adding under another classification only relabels; records need no rebuild.
                with db.transaction(index_conn):
                    index_conn.execute(
                        "UPDATE source SET source_type = ? WHERE id = ?",
                        (source_type, row["id"]),
                    )
                row["source_type"] = source_type
            skipped.append(cast(SourceOut, row))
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
                        str(target),
                        target.name,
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


def delete_source(
    app_conn: sqlite3.Connection,
    index_conn: sqlite3.Connection,
    project_id: str,
    source_id: str,
) -> bool:
    """Remove a source and everything derived from it, plus a copy made inside the project."""
    source = get_source(index_conn, source_id)
    if source is None:
        return False

    record_ids = [
        row["id"]
        for row in index_conn.execute(
            "SELECT id FROM record WHERE source_id = ?", (source_id,)
        )
    ]
    # FTS5 and sqlite-vec have no foreign keys, so clear them before the source cascades.
    embed.delete_vectors(index_conn, record_ids)
    records.delete_records(index_conn, source_id)
    with db.transaction(index_conn):
        index_conn.execute("DELETE FROM source WHERE id = ?", (source_id,))
    graph.prune(index_conn)
    jobs.cancel_pending(app_conn, project_id, source_id)

    path = Path(source["path"])
    if path.is_relative_to(paths.project_dir(project_id)):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass  # the rows are gone; a locked file is the user's to remove
    return True


def retry_source(
    app_conn: sqlite3.Connection,
    index_conn: sqlite3.Connection,
    project_id: str,
    source_id: str,
) -> SourceOut | None:
    source = get_source(index_conn, source_id)
    if source is None:
        return None
    with db.transaction(index_conn):
        index_conn.execute(
            "UPDATE source SET status = 'pending', error = NULL, note = '' WHERE id = ?",
            (source_id,),
        )
    # Current sections need no second extraction: re-extracting deletes the records before the
    # model is asked, so an outage during the retry would leave the source with nothing.
    extracted = (
        source["section_count"] > 0
        and source["extractor_version"] == EXTRACTOR_VERSION
        and Path(source["path"]).is_file()
    )
    jobs.enqueue(
        app_conn,
        project_id,
        TRANSFORM_JOB if extracted else IMPORT_JOB,
        {"source_id": source_id},
    )
    return get_source(index_conn, source_id)


def set_source_status(
    conn: sqlite3.Connection,
    source_id: str,
    status: str,
    *,
    error: str | None = None,
    note: str | None = None,
    section_count: int | None = None,
) -> None:
    with db.transaction(conn):
        conn.execute(
            "UPDATE source SET status = ?, error = ?, "
            "note = COALESCE(?, note), "
            "section_count = COALESCE(?, section_count) WHERE id = ?",
            (status, error, note, section_count, source_id),
        )


def replace_sections(
    conn: sqlite3.Connection, source_id: str, sections: list[Section]
) -> None:
    with db.transaction(conn):
        conn.execute("DELETE FROM section WHERE source_id = ?", (source_id,))
        conn.executemany(
            "INSERT INTO section (source_id, ordinal, kind, title, page_no, text, has_text, "
            "image_path, model) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                    section.model,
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
