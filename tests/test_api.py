"""API + worker: import a real PDF and watch it reach 'indexed' (FR-1, FR-9)."""

import time
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient

from tests.support.stub_model import StubModel, serve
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
    model = StubModel()
    base_url, server, thread = serve(model)
    try:
        with TestClient(create_app()) as test_client:
            response = test_client.put(
                "/settings",
                json={
                    "roles": {
                        "small": {"base_url": base_url, "model": "stub-small"},
                        "embedding": {"base_url": base_url, "model": "stub-embed"},
                    }
                },
            )
            assert response.status_code == 200
            yield test_client, model
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def wait_until_indexed(
    client: TestClient, project_id: str, timeout: float = 15.0
) -> dict[str, Any]:
    sources: list[dict[str, Any]] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        sources = client.get(f"/projects/{project_id}/sources").json()["sources"]
        if sources and sources[0]["status"] not in {"pending", "processing"}:
            return sources[0]
        time.sleep(0.05)
    raise AssertionError(f"import did not finish: {sources}")


def wait_until_done(
    client: TestClient, project_id: str, timeout: float = 15.0
) -> dict[str, Any]:
    sources: list[dict[str, Any]] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        sources = client.get(f"/projects/{project_id}/sources").json()["sources"]
        if sources and sources[0]["status"] not in {"pending", "processing"}:
            return sources[0]
        time.sleep(0.05)
    raise AssertionError(f"import did not finish: {sources}")


def test_pdf_reaches_indexed_with_sections(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Thesis"}).json()
    pdf = make_pdf(
        tmp_path / "paper.pdf",
        [
            "\n".join(f"first page line {line}" for line in range(25)),
            "\n".join(f"second page line {line}" for line in range(25)),
        ],
    )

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
    client, _ = client
    project = client.post("/projects", json={"name": "Broken"}).json()
    pdf = tmp_path / "broken.pdf"
    pdf.write_bytes(b"%PDF-1.7 nope")

    client.post(f"/projects/{project['id']}/sources", json={"paths": [str(pdf)]})
    source = wait_until_indexed(client, project["id"])

    assert source["status"] == "failed"
    assert "PDF" in source["error"]


def test_retry_after_failure_reindexes(client, tmp_path):
    client, _ = client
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
    client, _ = client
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
    client, _ = client
    assert client.get("/projects/nope/sources").status_code == 404
    project = client.post("/projects", json={"name": "C"}).json()
    assert client.get(f"/projects/{project['id']}/sources/ghost").status_code == 404
    assert client.post(f"/projects/{project['id']}/sources/ghost/retry").status_code == 404


def test_blank_project_name_is_rejected(client):
    client, _ = client
    assert client.post("/projects", json={"name": "  "}).status_code == 400


def test_delete_project_removes_its_index(client):
    client, _ = client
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
    client, _ = client
    project = client.post("/projects", json={"name": "Gone file"}).json()
    pdf = tmp_path / "vanish.pdf"
    make_pdf(pdf, ["one page"])

    source = client.post(f"/projects/{project['id']}/sources", json={"paths": [str(pdf)]}).json()[
        "added"
    ][0]
    pdf.unlink()
    client.post(f"/projects/{project['id']}/sources/{source['id']}/retry")

    detail: dict[str, Any] = {}
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        detail = client.get(f"/projects/{project['id']}/sources/{source['id']}").json()
        if detail["status"] not in {"pending", "processing"}:
            break
        time.sleep(0.05)

    assert detail["status"] == "missing"
    assert "file not found" in detail["error"]


def test_relative_path_is_refused_with_a_reason(client, monkeypatch, tmp_path):
    client, _ = client
    monkeypatch.chdir(tmp_path)
    project = client.post("/projects", json={"name": "Relative"}).json()
    make_pdf(tmp_path / "paper.pdf")

    response = client.post(f"/projects/{project['id']}/sources", json={"paths": ["paper.pdf"]})

    assert response.status_code == 400
    assert "absolute" in response.json()["detail"]


def test_search_returns_generated_records_with_page_locations(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Retrieval"}).json()
    pdf = make_pdf(
        tmp_path / "attention.pdf",
        [
            "Sparse attention reduces quadratic memory in transformer models.",
            "Ablations compare heads.",
        ],
    )
    client.post(f"/projects/{project['id']}/sources", json={"paths": [pdf]})
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    result = client.post(
        f"/projects/{project['id']}/search", json={"query": "transformer memory", "limit": 5}
    ).json()

    assert result["semantic_used"] is True
    hit = result["results"][0]
    assert hit["source_name"] == "attention.pdf"
    assert hit["page_no"] == 1
    assert "quadratic memory" in hit["excerpt"]
    assert hit["model"] == "stub-small"


def test_related_material_is_cited_and_explained(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Related"}).json()
    pdf = make_pdf(
        tmp_path / "retrieval.pdf",
        [
            "Sparse retrieval compares dense retrieval baselines.",
            "Retrieval evaluation uses recall at five.",
        ],
    )
    client.post(f"/projects/{project['id']}/sources", json={"paths": [pdf]})
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    hit = client.post(
        f"/projects/{project['id']}/search", json={"query": "sparse", "limit": 5}
    ).json()["results"][0]

    response = client.get(f"/projects/{project['id']}/records/{hit['record_id']}/related")

    assert response.status_code == 200
    related = response.json()["results"][0]
    assert related["page_no"] == 2
    assert related["excerpt"].startswith("shares concepts:")
    assert related["matched"] == "graph"
    assert related["source_name"] == "retrieval.pdf"
    assert client.get(f"/projects/{project['id']}/records/9999/related").status_code == 404


def test_search_filters_by_source_type(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Filtered retrieval"}).json()
    first = make_pdf(tmp_path / "paper.pdf", ["Shared retrieval vocabulary."])
    second = make_pdf(tmp_path / "notes.pdf", ["Shared retrieval vocabulary."])
    client.post(
        f"/projects/{project['id']}/sources", json={"paths": [first], "source_type": "paper"}
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    client.post(
        f"/projects/{project['id']}/sources", json={"paths": [second], "source_type": "other"}
    )
    rows: list[dict[str, Any]] = []
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        rows = client.get(f"/projects/{project['id']}/sources").json()["sources"]
        if len(rows) == 2 and all(row["status"] == "indexed" for row in rows):
            break
        time.sleep(0.05)
    assert len(rows) == 2
    assert all(row["status"] == "indexed" for row in rows)

    result = client.post(
        f"/projects/{project['id']}/search",
        json={"query": "shared retrieval", "source_types": ["other"]},
    ).json()

    assert result["results"]
    assert {row["source_type"] for row in result["results"]} == {"other"}


def test_invalid_model_records_are_flagged_and_not_indexed(client, tmp_path):
    client, model = client
    model.reject_json = True
    project = client.post("/projects", json={"name": "Bad records"}).json()
    pdf = make_pdf(tmp_path / "bad-output.pdf", ["A valid source, invalid model output."])

    client.post(f"/projects/{project['id']}/sources", json={"paths": [pdf]})
    source = wait_until_done(client, project["id"])

    assert source["status"] == "partial"
    assert "produced no valid record" in source["error"]
    assert (
        client.post(f"/projects/{project['id']}/search", json={"query": "valid source"}).json()[
            "results"
        ]
        == []
    )


def test_remote_model_requires_explicit_opt_in(client):
    client, _ = client
    denied = client.put(
        "/settings",
        json={"roles": {"small": {"base_url": "https://example.com/v1", "model": "cloud"}}},
    )
    assert denied.status_code == 400
    assert "enable the remote provider" in denied.json()["detail"]

    allowed = client.put(
        "/settings",
        json={
            "roles": {"small": {"base_url": "https://example.com/v1", "model": "cloud"}},
            "remote_enabled": True,
        },
    )
    assert allowed.status_code == 200
    assert allowed.json()["remote_enabled"] is True


def test_changed_source_replaces_its_derived_indexes(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Reindex"}).json()
    pdf = tmp_path / "changing.pdf"
    make_pdf(pdf, ["obsoletezebra attention finding"])
    source = client.post(f"/projects/{project['id']}/sources", json={"paths": [str(pdf)]}).json()[
        "added"
    ][0]
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    make_pdf(pdf, ["currentotter retrieval finding"])
    response = client.post(f"/projects/{project['id']}/sources", json={"paths": [str(pdf)]})
    assert response.json()["added"][0]["id"] == source["id"]
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    index = db.open_index_db(project["id"])
    try:
        assert index.execute("SELECT count(*) FROM record").fetchone()[0] == 1
        assert index.execute("SELECT count(*) FROM record_fts").fetchone()[0] == 1
        assert index.execute("SELECT count(*) FROM vec_record").fetchone()[0] == 1
    finally:
        index.close()
