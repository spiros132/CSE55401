"""Vector storage in sqlite-vec, one table per project (FR-8)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, cast

from thinkshelf.core.db import transaction
from thinkshelf.core.llm import LLMError, ModelClient

EMBED_BATCH = 32
EMBED_MAX_CHARS = 2000
DIM_KEY = "embedding_dim"
MODEL_KEY = "embedding_model"


class IndexStale(RuntimeError):
    """Embeddings were built with a different model; a reindex is required."""


def _meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return cast(str, row["value"]) if row is not None else None


def _set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def table_exists(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'vec_record'"
    ).fetchone()
    return row is not None


def prepare(conn: sqlite3.Connection, model: str, dim: int) -> None:
    """Create the vector table, or refuse when it was built with another model."""
    if table_exists(conn):
        known_model, known_dim = _meta(conn, MODEL_KEY), _meta(conn, DIM_KEY)
        if known_model == model and known_dim == str(dim):
            return
        indexed = conn.execute("SELECT count(*) FROM vec_record").fetchone()[0]
        if indexed:
            raise IndexStale(
                f"this project was embedded with {known_model} ({known_dim} dims); "
                f"{model} needs a reindex"
            )
        with transaction(conn):
            conn.execute("DROP TABLE vec_record")
            conn.execute(
                f"CREATE VIRTUAL TABLE vec_record USING vec0(embedding float[{dim}])"
            )
            _set_meta(conn, MODEL_KEY, model)
            _set_meta(conn, DIM_KEY, str(dim))
        return

    with transaction(conn):
        conn.execute(
            f"CREATE VIRTUAL TABLE vec_record USING vec0(embedding float[{dim}])"
        )
        _set_meta(conn, MODEL_KEY, model)
        _set_meta(conn, DIM_KEY, str(dim))


def drop_all(conn: sqlite3.Connection) -> None:
    """Forget every vector; the queued embed jobs store each source again."""
    if table_exists(conn):
        with transaction(conn):
            conn.execute("DROP TABLE vec_record")


def model_changed(conn: sqlite3.Connection, model: str) -> bool:
    """True when stored vectors came from another embedding model and cannot be mixed in."""
    return table_exists(conn) and _meta(conn, MODEL_KEY) != model


def delete_vectors(conn: sqlite3.Connection, record_ids: list[int]) -> None:
    if not table_exists(conn) or not record_ids:
        return
    with transaction(conn):
        for record_id in record_ids:
            conn.execute("DELETE FROM vec_record WHERE rowid = ?", (record_id,))


def embed_text(record: dict[str, Any]) -> str:
    """Summary first, so the vector leans on the condensed claim rather than boilerplate."""
    return f"{record['summary']}\n{record['text'][:EMBED_MAX_CHARS]}".strip()


def store_embeddings(
    conn: sqlite3.Connection, client: ModelClient, records: list[dict[str, Any]]
) -> int:
    """Embed and store every record; returns how many vectors were written."""
    if not records:
        return 0

    written = 0
    for start in range(0, len(records), EMBED_BATCH):
        batch = records[start : start + EMBED_BATCH]
        vectors = client.embed([embed_text(record) for record in batch])
        if not vectors:
            continue
        prepare(conn, client.role.model, len(vectors[0]))
        with transaction(conn):
            for record, vector in zip(batch, vectors, strict=True):
                conn.execute(
                    "INSERT OR REPLACE INTO vec_record (rowid, embedding) VALUES (?, ?)",
                    (record["id"], json.dumps(vector)),
                )
        written += len(vectors)
    return written


def query(
    conn: sqlite3.Connection, client: ModelClient, text: str, k: int
) -> list[tuple[int, float]]:
    """Nearest record ids by distance, or empty when this project has no vectors yet."""
    if not table_exists(conn) or k <= 0:
        return []
    try:
        vector = client.embed([text])
        if not vector:
            return []
        rows = conn.execute(
            "SELECT rowid, distance FROM vec_record WHERE embedding MATCH ? AND k = ?",
            (json.dumps(vector[0]), k),
        ).fetchall()
    except (sqlite3.OperationalError, LLMError):
        # An unreachable endpoint or a dimension mismatch leaves the lexical results standing.
        return []
    return [(row["rowid"], float(row["distance"])) for row in rows]
