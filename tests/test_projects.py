"""Project lifecycle and directory ownership (FR-1, FR-4)."""

import pytest

from thinkshelf import paths
from thinkshelf.core import db, projects


@pytest.fixture
def conn(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path / "store"))
    connection = db.open_app_db()
    yield connection
    connection.close()


def test_create_gives_each_project_its_own_index(conn):
    first = projects.create_project(conn, "Sparse attention")
    second = projects.create_project(conn, "Kernel fusion", "reading group")

    assert first["id"] != second["id"]
    assert paths.index_db_path(first["id"]).is_file()
    assert paths.index_db_path(second["id"]).is_file()
    assert paths.index_db_path(first["id"]) != paths.index_db_path(second["id"])


def test_rename_and_list(conn):
    project = projects.create_project(conn, "old name")

    renamed = projects.update_project(conn, project["id"], "new name", "described")
    assert renamed is not None

    assert renamed["name"] == "new name"
    assert renamed["description"] == "described"
    assert [p["name"] for p in projects.list_projects(conn)] == ["new name"]


def test_delete_removes_directory_and_row(conn):
    project = projects.create_project(conn, "temporary")
    index_dir = paths.project_dir(project["id"])
    assert index_dir.is_dir()

    assert projects.delete_project(conn, project["id"]) is True

    assert not index_dir.exists()
    assert projects.get_project(conn, project["id"]) is None


def test_delete_unknown_project_is_false(conn):
    assert projects.delete_project(conn, "absent") is False


def test_blank_name_is_refused(conn):
    with pytest.raises(ValueError, match="required"):
        projects.create_project(conn, "   ")
