"""Lexical entity/relationship extraction for the project graph (FR-17).

No model is involved: entities are the record's heading and capitalized terms,
and two entities relate when they appear in the same record. Explanations are
therefore source-grounded by construction.
"""

from __future__ import annotations

import re
import sqlite3
from itertools import combinations
from typing import TypedDict

from thinkshelf.core.db import transaction

MAX_ENTITIES = 64
MAX_TRIPLETS = 12
MAX_NAME_CHARS = 120
MAX_CONTEXT_ENTITIES = 30
MAX_CONTEXT_RELATIONSHIPS = 20
MAX_CONTEXT_DESCRIPTION = 300

# A capitalized word or a run of them, e.g. "Transformer", "Sparse Attention", "BM25F".
_TERM = re.compile(r"\b[A-Z][A-Za-z0-9-]+(?:\s+[A-Z][A-Za-z0-9-]+)*")

RELATION = "co-occurs with"


class EntityContext(TypedDict):
    name: str
    entity_type: str
    description: str
    record_id: int


class RelationshipContext(TypedDict):
    source: str
    relation: str
    target: str
    description: str
    record_id: int


class GraphContext(TypedDict):
    entities: list[EntityContext]
    relationships: list[RelationshipContext]


def _display(name: str) -> str:
    return " ".join(name.split()).strip()


def _key(name: str) -> str:
    return _display(name).casefold().strip(".,;:")


def _entities(title: str, text: str) -> list[str]:
    """Deduped display names, heading terms first, capped at MAX_ENTITIES."""
    found: dict[str, str] = {}
    for name in (*_TERM.findall(title), *_TERM.findall(text)):
        display = _display(name)[:MAX_NAME_CHARS]
        key = _key(display)
        if key and key not in found:
            found[key] = display
        if len(found) >= MAX_ENTITIES:
            break
    return list(found.values())


def _store(
    conn: sqlite3.Connection, record_id: int, names: list[str], description: str
) -> None:
    with transaction(conn):
        entity_ids: dict[str, int] = {}
        for name in names:
            key = _key(name)
            conn.execute(
                "INSERT INTO entity (name, name_key, entity_type, description) "
                "VALUES (?, ?, '', '') ON CONFLICT (name_key) DO NOTHING",
                (name, key),
            )
            row = conn.execute(
                "SELECT id FROM entity WHERE name_key = ?", (key,)
            ).fetchone()
            assert row is not None, "entity vanished right after upsert"
            entity_ids[key] = int(row["id"])
            conn.execute(
                "INSERT OR IGNORE INTO record_entity (record_id, entity_id) VALUES (?, ?)",
                (record_id, entity_ids[key]),
            )
        for source, target in list(combinations(names, 2))[:MAX_TRIPLETS]:
            conn.execute(
                "INSERT OR IGNORE INTO relationship "
                "(record_id, source_entity_id, target_entity_id, relation, description, "
                "model, prompt_version) VALUES (?, ?, ?, ?, ?, '', '')",
                (
                    record_id,
                    entity_ids[_key(source)],
                    entity_ids[_key(target)],
                    RELATION,
                    description,
                ),
            )
        conn.execute(
            "INSERT INTO record_graph (record_id, status) VALUES (?, 'ok') "
            "ON CONFLICT (record_id) DO UPDATE SET status = 'ok', error = NULL",
            (record_id,),
        )


def extract_source(conn: sqlite3.Connection, source_id: str) -> None:
    """Build each record's graph slice: entities from terms, pairs from co-occurrence."""
    rows = conn.execute(
        "SELECT r.id, r.text, sec.title FROM record r "
        "JOIN section sec ON sec.id = r.section_id "
        "WHERE r.source_id = ? ORDER BY r.ordinal",
        (source_id,),
    ).fetchall()
    for row in rows:
        record_id = int(row["id"])
        title = str(row["title"]).strip()
        description = (
            f"Appear together in “{title}”."
            if title
            else "Appear together in this section."
        )
        _store(conn, record_id, _entities(title, str(row["text"])), description)


def context(
    conn: sqlite3.Connection,
    record_ids: list[int],
    *,
    max_entities: int = MAX_CONTEXT_ENTITIES,
    max_relationships: int = MAX_CONTEXT_RELATIONSHIPS,
) -> GraphContext:
    """Entities and relations found in the evidence records, with provenance."""
    if not record_ids:
        return {"entities": [], "relationships": []}
    marks = ",".join("?" * len(record_ids))
    entities: list[EntityContext] = []
    for row in conn.execute(
        f"""
        SELECT e.name, e.entity_type, e.description, min(re.record_id) AS record_id
          FROM entity e
          JOIN record_entity re ON re.entity_id = e.id
         WHERE re.record_id IN ({marks})
         GROUP BY e.id
         ORDER BY e.name
         LIMIT ?
        """,
        (*record_ids, max_entities),
    ):
        entities.append(
            EntityContext(
                name=str(row["name"]),
                entity_type=str(row["entity_type"]),
                description=str(row["description"])[:MAX_CONTEXT_DESCRIPTION],
                record_id=int(row["record_id"]),
            )
        )
    relationships: list[RelationshipContext] = []
    for row in conn.execute(
        f"""
        SELECT r.record_id, s.name AS source, r.relation, t.name AS target, r.description
          FROM relationship r
          JOIN entity s ON s.id = r.source_entity_id
          JOIN entity t ON t.id = r.target_entity_id
         WHERE r.record_id IN ({marks})
         ORDER BY r.id
         LIMIT ?
        """,
        (*record_ids, max_relationships),
    ):
        relationships.append(
            RelationshipContext(
                source=str(row["source"]),
                relation=str(row["relation"]),
                target=str(row["target"]),
                description=str(row["description"])[:MAX_CONTEXT_DESCRIPTION],
                record_id=int(row["record_id"]),
            )
        )
    return {"entities": entities, "relationships": relationships}
