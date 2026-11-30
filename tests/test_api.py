"""API + worker: import a real PDF and watch it reach 'indexed' (FR-1, FR-9)."""

import time

import pymupdf
import pytest
from fastapi.testclient import TestClient

from thinkshelf import paths
from thinkshelf.core import db
from thinkshelf.daemon.app import create_app


def make_pdf(path, pages=("first page", "second page")) -> str:
    document = pymupdf.open()
    for body in pages:
        page = document.new_page()
        page.insert_text((72, 72), body)
    document.save(path)
    document.close()
    return str(path)


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path / "store"))
    with TestClient(create_app()) as test_client:
        yield test_client


def wait_until_indexed(client: TestClient, project_id: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        sources = client.get(f"/projects/{project_id}/sources").json()["sources"]
        if sources and sources[0]["status"] not in {"pending", "processing"}:
            return sources[0]
        time.sleep(0.05)
    raise AssertionError(f"import did not finish: {sources}")


def test_pdf_reaches_indexed_with_sections(client, tmp_path):
    project = client.post("/projects", json={"name": "Thesis"}).json()
    pdf = make_pdf(tmp_path / "paper.pdf")

    added = client.post(
        f"/projects/{project['id']}/sources", json={"paths": [pdf], "source_type": "paper"}
    )
    assert added.status_code == 201
    assert added.json()["added"][0]["status"] == "pending"

    source = wait_until_indexed(client, project["id"])
    assert source["status"] == "indexed"
    assert source["section_count"] == 2
    assert source["error"] is None

    detail = client.get(f"/projects/{project['id']}/sources/{source['id']}").json()
    assert [section["page_no"] for section in detail["sections"]] == [1, 2]


def test_broken_pdf_is_marked_failed_with_error(client, tmp_path):
    project = client.post("/projects", json={"name": "Broken"}).json()
    pdf = tmp_path / "broken.pdf"
    pdf.write_bytes(b"%PDF-1.7 nope")

    client.post(f"/projects/{project['id']}/sources", json={"paths": [str(pdf)]})
    source = wait_until_indexed(client, project["id"])

    assert source["status"] == "failed"
    assert "PDF" in source["error"]


def test_retry_after_failure_reindexes(client, tmp_path):
    project = client.post("/projects", json={"name": "Retry"}).json()
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"%PDF-1.7 nope")
    client.post(f"/projects/{project['id']}/sources", json={"paths": [str(pdf)]})
    source = wait_until_indexed(client, project["id"])
    assert source["status"] == "failed"

    make_pdf(pdf, ["now it is real"])
    assert client.post(f"/projects/{project['id']}/sources/{source['id']}/retry").status_code == 200

    retried = wait_until_indexed(client, project["id"])
    assert retried["status"] == "indexed"
    assert retried["section_count"] == 1


def test_projects_are_isolated(client, tmp_path):
    first = client.post("/projects", json={"name": "A"}).json()
    second = client.post("/projects", json={"name": "B"}).json()
    client.post(
        f"/projects/{first['id']}/sources",
        json={"paths": [make_pdf(tmp_path / "a.pdf")]},
    )
    wait_until_indexed(client, first["id"])

    assert client.get(f"/projects/{second['id']}/sources").json()["sources"] == []
    assert len(client.get(f"/projects/{first['id']}/sources").json()["sources"]) == 1


def test_unknown_project_and_source_return_404(client):
    assert client.get("/projects/nope/sources").status_code == 404
    project = client.post("/projects", json={"name": "C"}).json()
    assert client.get(f"/projects/{project['id']}/sources/ghost").status_code == 404
    assert client.post(f"/projects/{project['id']}/sources/ghost/retry").status_code == 404


def test_blank_project_name_is_rejected(client):
    assert client.post("/projects", json={"name": "  "}).status_code == 400


def test_delete_project_removes_its_index(client):
    project = client.post("/projects", json={"name": "Gone"}).json()

    assert client.delete(f"/projects/{project['id']}").status_code == 204

    assert client.get("/projects").json()["projects"] == []
    assert not paths.index_db_path(project["id"]).exists()


def test_running_job_does_not_stay_stuck_after_restart(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path / "store"))
    with TestClient(create_app()) as client:
        project = client.post("/projects", json={"name": "Crash"}).json()

    conn = db.open_app_db()
    with db.transaction(conn):
        conn.execute(
            "INSERT INTO job (project_id, kind, payload, state, created_at, started_at) "
            "VALUES (?, 'import_source', '{}', 'running', 'now', 'now')",
            (project["id"],),
        )
    conn.close()

    with TestClient(create_app()):
        state = "running"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            conn = db.open_app_db()
            state = conn.execute("SELECT state FROM job").fetchone()[0]
            conn.close()
            if state != "running":
                break
            time.sleep(0.05)

    assert state in {"done", "failed"}, f"job stayed {state}"


def test_missing_file_is_reported_not_crashed(client, tmp_path):
    project = client.post("/projects", json={"name": "Gone file"}).json()
    pdf = tmp_path / "vanish.pdf"
    make_pdf(pdf, ["one page"])

    source = client.post(f"/projects/{project['id']}/sources", json={"paths": [str(pdf)]}).json()[
        "added"
    ][0]
    pdf.unlink()
    client.post(f"/projects/{project['id']}/sources/{source['id']}/retry")

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        detail = client.get(f"/projects/{project['id']}/sources/{source['id']}").json()
        if detail["status"] not in {"pending", "processing"}:
            break
        time.sleep(0.05)

    assert detail["status"] == "missing"
    assert "file not found" in detail["error"]


def test_relative_path_is_refused_with_a_reason(client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    project = client.post("/projects", json={"name": "Relative"}).json()
    make_pdf(tmp_path / "paper.pdf")

    response = client.post(f"/projects/{project['id']}/sources", json={"paths": ["paper.pdf"]})

    assert response.status_code == 400
    assert "absolute" in response.json()["detail"]
