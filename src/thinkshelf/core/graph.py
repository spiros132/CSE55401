"""Concept graph over records, built from the keywords the small model already extracts.

Links are computed at query time rather than stored: a term common to half the project
would otherwise turn into a quadratic pile of record pairs (FR-17).
"""

from __future__ import annotations

import json
import sqlite3

from thinkshelf.core.db import transaction

# A concept in more than a fifth of the records (and at least three) links nothing useful.
COMMON_SHARE = 0.2
MIN_COMMON = 3


def _names(keywords: str) -> list[str]:
    try:
        words = json.loads(keywords)
    except ValueError:
        return []
    if not isinstance(words, list):
        return []
    names = []
    for word in words:
        name = " ".join(str(word).split()).lower().strip(".,;:")
        if 1 < len(name) <= 60 and name not in names:
            names.append(name)
    return names


def _concept_id(conn: sqlite3.Connection, name: str) -> int:
    conn.execute("INSERT INTO concept (name) VALUES (?) ON CONFLICT (name) DO NOTHING", (name,))
    row = conn.execute("SELECT id FROM concept WHERE name = ?", (name,)).fetchone()
    assert row is not None, "concept vanished right after upsert"
    return int(row["id"])


def reindex(conn: sqlite3.Connection, source_id: str) -> None:
    """Rebuild one source's concept links; stale pair rows are gone with the records."""
    with transaction(conn):
        conn.execute(
            "DELETE FROM record_concept WHERE record_id IN "
            "(SELECT id FROM record WHERE source_id = ?)",
            (source_id,),
        )
        pairs = [
            (int(row["id"]), _concept_id(conn, name))
            for row in conn.execute("SELECT id, keywords FROM record WHERE source_id = ?", (source_id,))
            for name in _names(str(row["keywords"]))
        ]
        conn.executemany(
            "INSERT OR IGNORE INTO record_concept (record_id, concept_id) VALUES (?, ?)", pairs
        )
        conn.execute(
            "UPDATE concept SET df = (SELECT count(*) FROM record_concept rc "
            "WHERE rc.concept_id = concept.id)"
        )


def _cap(conn: sqlite3.Connection) -> int:
    total = int(conn.execute("SELECT count(*) FROM record").fetchone()[0])
    return max(MIN_COMMON, int(total * COMMON_SHARE))


def neighbours(conn: sqlite3.Connection, record_ids: list[int], limit: int) -> list[int]:
    """Records sharing a concept with the seeds, rarest concept first."""
    if not record_ids or limit <= 0:
        return []
    marks = ",".join("?" * len(record_ids))
    rows = conn.execute(
        f"""
        SELECT rc_target.record_id AS record_id, sum(1.0 / c.df) AS weight
          FROM record_concept rc_seed
          JOIN concept c ON c.id = rc_seed.concept_id
          JOIN record_concept rc_target ON rc_target.concept_id = rc_seed.concept_id
         WHERE rc_seed.record_id IN ({marks})
           AND rc_target.record_id NOT IN ({marks})
           AND c.df > 1 AND c.df <= ?
         GROUP BY rc_target.record_id
         ORDER BY weight DESC
         LIMIT ?
        """,
        (*record_ids, *record_ids, _cap(conn), limit),
    ).fetchall()
    return [int(row["record_id"]) for row in rows]


def related(conn: sqlite3.Connection, record_id: int, limit: int) -> list[tuple[int, str, float]]:
    """One record's neighbours with the concepts they share, for FR-17's explanation."""
    if limit <= 0:
        return []
    rows = conn.execute(
        """
        SELECT rc_target.record_id AS record_id,
               group_concat(c.name, ', ') AS shared,
               sum(1.0 / c.df) AS weight
          FROM record_concept rc_seed
          JOIN concept c ON c.id = rc_seed.concept_id
          JOIN record_concept rc_target ON rc_target.concept_id = rc_seed.concept_id
         WHERE rc_seed.record_id = ?
           AND rc_target.record_id != ?
           AND c.df > 1 AND c.df <= ?
         GROUP BY rc_target.record_id
         ORDER BY weight DESC
         LIMIT ?
        """,
        (record_id, record_id, _cap(conn), limit),
    ).fetchall()
    return [(int(row["record_id"]), str(row["shared"]), float(row["weight"])) for row in rows]
