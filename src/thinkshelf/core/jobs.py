"""Job queue in app.db. One owner (the daemon) means claims need no cross-process lock."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from thinkshelf.core import db
from thinkshelf.core.models import utcnow


def enqueue(
    conn: sqlite3.Connection, project_id: str, kind: str, payload: dict[str, Any]
) -> int:
    with db.transaction(conn):
        cursor = conn.execute(
            "INSERT INTO job (project_id, kind, payload, created_at) VALUES (?, ?, ?, ?)",
            (project_id, kind, json.dumps(payload), utcnow()),
        )
    assert cursor.lastrowid is not None, "INSERT without a rowid"
    return cursor.lastrowid


def claim_next(conn: sqlite3.Connection) -> dict[str, Any] | None:
    row = conn.execute(
        """
        UPDATE job
           SET state = 'running', attempts = attempts + 1, started_at = ?, heartbeat_at = ?
         WHERE id = (SELECT id FROM job WHERE state = 'pending' ORDER BY id LIMIT 1)
        RETURNING *
        """,
        (utcnow(), utcnow()),
    ).fetchone()
    return dict(row) if row is not None else None


def finish(conn: sqlite3.Connection, job_id: int, error: str | None = None) -> None:
    with db.transaction(conn):
        conn.execute(
            "UPDATE job SET state = ?, error = ?, finished_at = ? WHERE id = ?",
            ("failed" if error is not None and error != "" else "done", error, utcnow(), job_id),
        )


def requeue_stale(conn: sqlite3.Connection) -> int:
    """Any 'running' job at startup is orphaned: this daemon holds the exclusive lock."""
    with db.transaction(conn):
        return conn.execute(
            "UPDATE job SET state = 'pending', started_at = NULL, heartbeat_at = NULL "
            "WHERE state = 'running'"
        ).rowcount


def pending_count(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT count(*) FROM job WHERE state = 'pending'").fetchone()[0])
