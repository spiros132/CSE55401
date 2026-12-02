"""SQLite connections and schema migrations."""

from __future__ import annotations

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import sqlite_vec

from thinkshelf import paths

APP_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS project (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS setting (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id   TEXT REFERENCES project (id) ON DELETE CASCADE,
    kind         TEXT NOT NULL,
    payload      TEXT NOT NULL DEFAULT '{}',
    state        TEXT NOT NULL DEFAULT 'pending',
    attempts     INTEGER NOT NULL DEFAULT 0,
    error        TEXT,
    created_at   TEXT NOT NULL,
    started_at   TEXT,
    heartbeat_at TEXT,
    finished_at  TEXT
);

CREATE INDEX IF NOT EXISTS job_state ON job (state, created_at);
"""

APP_MIGRATIONS: dict[int, str] = {1: APP_SCHEMA_V1}

INDEX_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS source (
    id                TEXT PRIMARY KEY,
    path              TEXT NOT NULL UNIQUE,
    name              TEXT NOT NULL,
    source_type       TEXT NOT NULL,
    sha256            TEXT NOT NULL,
    size              INTEGER NOT NULL,
    mtime             REAL NOT NULL,
    extractor_version TEXT NOT NULL DEFAULT '',
    status            TEXT NOT NULL DEFAULT 'pending',
    error             TEXT,
    section_count     INTEGER NOT NULL DEFAULT 0,
    imported_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS section (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id  TEXT NOT NULL REFERENCES source (id) ON DELETE CASCADE,
    ordinal    INTEGER NOT NULL,
    kind       TEXT NOT NULL,
    title      TEXT NOT NULL DEFAULT '',
    page_no    INTEGER,
    text       TEXT NOT NULL DEFAULT '',
    has_text   INTEGER NOT NULL DEFAULT 1,
    image_path TEXT
);

CREATE INDEX IF NOT EXISTS section_source ON section (source_id, ordinal);
"""

INDEX_SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS record (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id      TEXT NOT NULL REFERENCES source (id) ON DELETE CASCADE,
    section_id     INTEGER NOT NULL REFERENCES section (id) ON DELETE CASCADE,
    ordinal        INTEGER NOT NULL,
    text           TEXT NOT NULL,
    summary        TEXT NOT NULL DEFAULT '',
    keywords       TEXT NOT NULL DEFAULT '[]',
    model          TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS record_source ON record (source_id, ordinal);

-- rowid mirrors record.id, so lexical hits join straight back to the record.
CREATE VIRTUAL TABLE IF NOT EXISTS record_fts USING fts5(text, summary);
"""

INDEX_SCHEMA_V3 = """
-- Concepts come from record keywords; links are derived at query time, never stored,
-- so a common term cannot blow the index up into record pairs (FR-17).
CREATE TABLE IF NOT EXISTS concept (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    df   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS record_concept (
    record_id  INTEGER NOT NULL REFERENCES record (id) ON DELETE CASCADE,
    concept_id INTEGER NOT NULL REFERENCES concept (id) ON DELETE CASCADE,
    PRIMARY KEY (record_id, concept_id)
);

CREATE INDEX IF NOT EXISTS record_concept_concept ON record_concept (concept_id);
"""

INDEX_MIGRATIONS: dict[int, str] = {1: INDEX_SCHEMA_V1, 2: INDEX_SCHEMA_V2, 3: INDEX_SCHEMA_V3}


def connect(path: Path, *, vectors: bool = False) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Autocommit: a statement outside transaction() can never leave a write lock open.
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    # busy_timeout first: switching journal mode needs a lock when another connection is open.
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    if vectors:
        _load_vectors(conn)
    return conn


def _load_vectors(conn: sqlite3.Connection) -> None:
    try:
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
    except (AttributeError, sqlite3.OperationalError) as exc:
        raise RuntimeError(
            "sqlite-vec could not be loaded; semantic search needs the sqlite_vec wheel"
        ) from exc
    finally:
        conn.enable_load_extension(False)


@contextmanager
def transaction(conn: sqlite3.Connection) -> Generator[sqlite3.Connection]:
    """Write lock taken up front, so concurrent writers queue instead of deadlocking."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def migrate(conn: sqlite3.Connection, schema: dict[int, str]) -> int:
    """Apply pending versions. DDL is IF NOT EXISTS, so a crash mid-migration is rerunnable."""
    current = int(conn.execute("PRAGMA user_version").fetchone()[0])
    for version in sorted(schema):
        if version <= current:
            continue
        conn.executescript(schema[version])
        conn.execute(f"PRAGMA user_version = {version}")
        current = version
    return current


def open_app_db(path: Path | None = None) -> sqlite3.Connection:
    conn = connect(path or paths.app_db_path())
    migrate(conn, APP_MIGRATIONS)
    return conn


def open_index_db(project_id: str) -> sqlite3.Connection:
    conn = connect(paths.index_db_path(project_id), vectors=True)
    migrate(conn, INDEX_MIGRATIONS)
    return conn
