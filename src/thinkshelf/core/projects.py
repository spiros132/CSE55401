"""Project lifecycle (FR-1). Each project owns one directory and one index database."""

from __future__ import annotations

import shutil
import sqlite3
import uuid
from typing import cast

from thinkshelf import paths
from thinkshelf.core import db
from thinkshelf.core.models import utcnow
from thinkshelf.wire import ProjectOut

NAME_MAX = 120


def _row(row: sqlite3.Row | None) -> ProjectOut | None:
    # The SQL schema is the contract; sqlite has no types to check against.
    return cast(ProjectOut, dict(row)) if row is not None else None


def list_projects(conn: sqlite3.Connection) -> list[ProjectOut]:
    return [
        cast(ProjectOut, dict(row))
        for row in conn.execute(
            "SELECT * FROM project ORDER BY updated_at DESC, name COLLATE NOCASE"
        )
    ]


def get_project(conn: sqlite3.Connection, project_id: str) -> ProjectOut | None:
    return _row(
        conn.execute("SELECT * FROM project WHERE id = ?", (project_id,)).fetchone()
    )


def create_project(
    conn: sqlite3.Connection, name: str, description: str = ""
) -> ProjectOut:
    name = name.strip()
    if not name:
        raise ValueError("project name is required")
    if len(name) > NAME_MAX:
        raise ValueError(f"project name is longer than {NAME_MAX} characters")

    project_id = uuid.uuid4().hex[:12]
    now = utcnow()
    with db.transaction(conn):
        conn.execute(
            "INSERT INTO project (id, name, description, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (project_id, name, description.strip(), now, now),
        )

    index = db.open_index_db(project_id)
    index.close()
    created = get_project(conn, project_id)
    assert created is not None, "project vanished after insert"
    return created


def update_project(
    conn: sqlite3.Connection, project_id: str, name: str | None, description: str | None
) -> ProjectOut | None:
    if get_project(conn, project_id) is None:
        return None
    if name is not None:
        name = name.strip()
        if not name:
            raise ValueError("project name is required")
        if len(name) > NAME_MAX:
            raise ValueError(f"project name is longer than {NAME_MAX} characters")

    with db.transaction(conn):
        if name is not None:
            conn.execute(
                "UPDATE project SET name = ?, updated_at = ? WHERE id = ?",
                (name, utcnow(), project_id),
            )
        if description is not None:
            conn.execute(
                "UPDATE project SET description = ?, updated_at = ? WHERE id = ?",
                (description.strip(), utcnow(), project_id),
            )
    updated = get_project(conn, project_id)
    assert updated is not None, "project vanished during update"
    return updated


def delete_project(conn: sqlite3.Connection, project_id: str) -> bool:
    if get_project(conn, project_id) is None:
        return False
    with db.transaction(conn):
        conn.execute("DELETE FROM project WHERE id = ?", (project_id,))
    shutil.rmtree(paths.project_dir(project_id), ignore_errors=True)
    return True
