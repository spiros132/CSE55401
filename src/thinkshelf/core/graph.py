"""Entity graph queries over records extracted by ``relationships`` (FR-17).

Links are derived from ``record_entity`` at query time, so a common entity cannot
blow the index up into a quadratic pile of record pairs.
"""

from __future__ import annotations

import sqlite3

from thinkshelf.core.db import transaction
from thinkshelf.core.relationships import RELATION

# An entity in more than a fifth of the records (and at least three) links nothing useful.
COMMON_SHARE = 0.2
MIN_COMMON = 3


def prune(conn: sqlite3.Connection) -> None:
    """Drop entities that no record mentions any more."""
    with transaction(conn):
        conn.execute(
            "DELETE FROM entity WHERE id NOT IN (SELECT entity_id FROM record_entity)"
        )


def _cap(conn: sqlite3.Connection) -> int:
    total = int(conn.execute("SELECT count(*) FROM record").fetchone()[0])
    return max(MIN_COMMON, int(total * COMMON_SHARE))


def neighbours(
    conn: sqlite3.Connection, record_ids: list[int], limit: int
) -> list[int]:
    """Records sharing a rare entity with the seeds, rarest entity first."""
    if not record_ids or limit <= 0:
        return []
    marks = ",".join("?" * len(record_ids))
    rows = conn.execute(
        f"""
        WITH entity_df AS (
            SELECT entity_id, count(*) AS df FROM record_entity GROUP BY entity_id
        )
        SELECT re_target.record_id AS record_id, sum(1.0 / entity_df.df) AS weight
          FROM record_entity re_seed
          JOIN entity_df ON entity_df.entity_id = re_seed.entity_id
          JOIN record_entity re_target ON re_target.entity_id = re_seed.entity_id
         WHERE re_seed.record_id IN ({marks})
           AND re_target.record_id NOT IN ({marks})
           AND entity_df.df > 1 AND entity_df.df <= ?
         GROUP BY re_target.record_id
         ORDER BY weight DESC
         LIMIT ?
        """,
        (*record_ids, *record_ids, _cap(conn), limit),
    ).fetchall()
    return [int(row["record_id"]) for row in rows]


def relations_between(
    conn: sqlite3.Connection, record_a: int, record_b: int, limit: int = 2
) -> list[str]:
    """Typed assertions stored in either record, as readable strings.

    Used to explain why two records relate; co-occurrence rows are skipped.
    """
    rows = conn.execute(
        """
        SELECT s.name AS source, r.relation, t.name AS target
          FROM relationship r
          JOIN entity s ON s.id = r.source_entity_id
          JOIN entity t ON t.id = r.target_entity_id
         WHERE r.record_id IN (?, ?) AND r.relation != ?
         ORDER BY r.id
         LIMIT ?
        """,
        (record_a, record_b, RELATION, limit),
    ).fetchall()
    return [f"{row['source']} {row['relation']} {row['target']}" for row in rows]


def related(
    conn: sqlite3.Connection, record_id: int, limit: int
) -> list[tuple[int, str, float]]:
    """One record's neighbours with the entities they share, for FR-17's explanation."""
    if limit <= 0:
        return []
    rows = conn.execute(
        """
        WITH entity_df AS (
            SELECT entity_id, count(*) AS df FROM record_entity GROUP BY entity_id
        )
        SELECT re_target.record_id AS record_id,
               group_concat(e.name, ', ') AS shared,
               sum(1.0 / entity_df.df) AS weight
          FROM record_entity re_seed
          JOIN entity_df ON entity_df.entity_id = re_seed.entity_id
          JOIN entity e ON e.id = re_seed.entity_id
          JOIN record_entity re_target ON re_target.entity_id = re_seed.entity_id
         WHERE re_seed.record_id = ?
           AND re_target.record_id != ?
           AND entity_df.df > 1 AND entity_df.df <= ?
         GROUP BY re_target.record_id
         ORDER BY weight DESC
         LIMIT ?
        """,
        (record_id, record_id, _cap(conn), limit),
    ).fetchall()
    return [
        (int(row["record_id"]), str(row["shared"]), float(row["weight"]))
        for row in rows
    ]
