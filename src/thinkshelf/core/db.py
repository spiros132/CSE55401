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

APP_SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS chat_message (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL REFERENCES project (id) ON DELETE CASCADE,
    role       TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL,
    model      TEXT,
    citations  TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS chat_message_project ON chat_message (project_id, id);
"""

APP_MIGRATIONS: dict[int, str] = {1: APP_SCHEMA_V1, 2: APP_SCHEMA_V2}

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
-- Superseded by the entity graph in v4; kept so an old index can migrate in order.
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

INDEX_SCHEMA_V4 = """
-- The entity graph replaces the keyword graph. Entity frequency is counted from
-- record_entity at query time, so there is no denormalised df to keep in sync.
CREATE TABLE IF NOT EXISTS entity (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    name_key    TEXT NOT NULL UNIQUE,
    entity_type TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS record_entity (
    record_id INTEGER NOT NULL REFERENCES record (id) ON DELETE CASCADE,
    entity_id INTEGER NOT NULL REFERENCES entity (id) ON DELETE CASCADE,
    PRIMARY KEY (record_id, entity_id)
);

CREATE INDEX IF NOT EXISTS record_entity_entity ON record_entity (entity_id);

CREATE TABLE IF NOT EXISTS relationship (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id        INTEGER NOT NULL REFERENCES record (id) ON DELETE CASCADE,
    source_entity_id INTEGER NOT NULL REFERENCES entity (id) ON DELETE CASCADE,
    target_entity_id INTEGER NOT NULL REFERENCES entity (id) ON DELETE CASCADE,
    relation         TEXT NOT NULL,
    description      TEXT NOT NULL DEFAULT '',
    model            TEXT NOT NULL DEFAULT '',
    prompt_version   TEXT NOT NULL DEFAULT '',
    UNIQUE (record_id, source_entity_id, target_entity_id, relation)
);

CREATE INDEX IF NOT EXISTS relationship_record ON relationship (record_id);
CREATE INDEX IF NOT EXISTS relationship_source ON relationship (source_entity_id);
CREATE INDEX IF NOT EXISTS relationship_target ON relationship (target_entity_id);

-- One row per record, so a failed extraction is visible without failing the source.
CREATE TABLE IF NOT EXISTS record_graph (
    record_id      INTEGER PRIMARY KEY REFERENCES record (id) ON DELETE CASCADE,
    status         TEXT NOT NULL,
    model          TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    error          TEXT
);

DROP TABLE IF EXISTS record_concept;
DROP TABLE IF EXISTS concept;
"""

INDEX_SCHEMA_V5 = """
-- Which model produced model-made section content, e.g. a vision description (FR-21).
ALTER TABLE section ADD COLUMN model TEXT NOT NULL DEFAULT '';
"""

INDEX_SCHEMA_V6 = """
-- One row per distinct image content hash, so a retry or re-import reuses
-- descriptions instead of re-describing every figure.
CREATE TABLE IF NOT EXISTS image_description (
    digest      TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    model       TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
"""

INDEX_SCHEMA_V7 = """
-- Live import progress ("describing image 12"), cleared when the source settles.
ALTER TABLE source ADD COLUMN note TEXT NOT NULL DEFAULT '';
"""

INDEX_MIGRATIONS: dict[int, str] = {
    1: INDEX_SCHEMA_V1,
    2: INDEX_SCHEMA_V2,
    3: INDEX_SCHEMA_V3,
    4: INDEX_SCHEMA_V4,
    5: INDEX_SCHEMA_V5,
    6: INDEX_SCHEMA_V6,
    7: INDEX_SCHEMA_V7,
}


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
