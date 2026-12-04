"""API + worker: import a real PDF and watch it reach 'indexed' (FR-1, FR-9)."""

import json
import time
from io import BytesIO
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from docx import Document
from pptx import Presentation
from fastapi.testclient import TestClient

from tests.support.stub_model import StubModel, serve
from thinkshelf import paths
from thinkshelf.core import db, pipeline, sources
from thinkshelf.daemon.app import create_app

# Nothing listens on the discard port, so a role pointed here is "the server is down".
DEAD_ENDPOINT = "http://127.0.0.1:9/v1"


def replace_role(client: TestClient, role: str, value: dict[str, Any] | None) -> None:
    """Re-save the current settings with one model role replaced."""
    roles: dict[str, Any] = client.get("/settings").json()["roles"]
    roles[role] = value
    assert client.put("/settings", json={"roles": roles}).status_code == 200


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
    model.base_url = base_url
    try:
        with TestClient(create_app()) as test_client:
            response = test_client.put(
                "/settings",
                json={
                    "roles": {
                        "chat": {"base_url": base_url, "model": "stub-small"},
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


def wait_for_source(
    client: TestClient, project_id: str, source_id: str, timeout: float = 15.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        sources = client.get(f"/projects/{project_id}/sources").json()["sources"]
        source = next((row for row in sources if row["id"] == source_id), None)
        if source is not None and source["status"] not in {"pending", "processing"}:
            return source
        time.sleep(0.05)
    raise AssertionError(f"source {source_id} did not finish")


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
        f"/projects/{project['id']}/sources",
        json={"paths": [pdf], "source_type": "paper"},
    )
    assert added.status_code == 201
    assert added.json()["added"][0]["status"] == "pending"

    source = wait_until_indexed(client, project["id"])
    assert source["status"] == "indexed"
    assert source["section_count"] == 2
    assert source["error"] is None

    detail = client.get(f"/projects/{project['id']}/sources/{source['id']}").json()
    assert [section["page_no"] for section in detail["sections"]] == [1, 2]


def test_markdown_text_docx_and_slides_reach_indexed(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Mixed materials"}).json()

    markdown = tmp_path / "ideas.md"
    markdown.write_text("# Graph ideas\n\nConcept links help retrieval.")
    plain = tmp_path / "meeting.txt"
    plain.write_text("Meeting notes about evaluation.")
    word_path = tmp_path / "paper.docx"
    word = Document()
    word.add_heading("Ablation study", level=1)
    word.add_paragraph("The result improves recall.")
    word.save(word_path)
    slides_path = tmp_path / "talk.pptx"
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Attention"
    slide.placeholders[1].text = "Heads encode useful features."
    slide.notes_slide.notes_text_frame.text = "Compare the ablation results."
    presentation.slides.add_slide(presentation.slide_layouts[6])
    presentation.save(slides_path)

    expected = {
        markdown: "Concept links help retrieval.",
        plain: "Meeting notes about evaluation.",
        word_path: "The result improves recall.",
        slides_path: "Compare the ablation results.",
    }
    source_ids: dict[Path, str] = {}
    for path, phrase in expected.items():
        added = client.post(
            f"/projects/{project['id']}/sources",
            json={"paths": [str(path)], "source_type": "course_material"},
        ).json()["added"][0]
        source_ids[path] = added["id"]
        source = wait_for_source(client, project["id"], added["id"])
        assert source["status"] == "indexed"
        detail = client.get(f"/projects/{project['id']}/sources/{source['id']}").json()
        assert phrase in "\n".join(section["text"] for section in detail["sections"])

    slide_detail = client.get(
        f"/projects/{project['id']}/sources/{source_ids[slides_path]}"
    ).json()
    assert slide_detail["sections"][1]["has_text"] == 0
    assert slide_detail["sections"][1]["image_path"] == str(slides_path)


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
    assert (
        client.post(
            f"/projects/{project['id']}/sources/{source['id']}/retry"
        ).status_code
        == 200
    )

    retried = wait_until_indexed(client, project["id"])
    assert retried["status"] == "indexed"
    assert retried["section_count"] == 1


def test_deleting_a_source_removes_it_from_the_project(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Delete"}).json()
    pdf = make_pdf(tmp_path / "paper.pdf")
    client.post(f"/projects/{project['id']}/sources", json={"paths": [pdf]})
    source = wait_until_indexed(client, project["id"])

    response = client.delete(f"/projects/{project['id']}/sources/{source['id']}")

    assert response.status_code == 204
    assert client.get(f"/projects/{project['id']}/sources").json()["sources"] == []
    assert (
        client.delete(f"/projects/{project['id']}/sources/{source['id']}").status_code
        == 404
    )
    result = client.post(
        f"/projects/{project['id']}/search", json={"query": "page"}
    ).json()
    assert result["results"] == []


def test_copy_lands_in_the_project_and_is_removed_with_the_source(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Copied"}).json()
    pdf = make_pdf(tmp_path / "paper.pdf")

    response = client.post(
        f"/projects/{project['id']}/sources", json={"paths": [pdf], "copy_into": True}
    )

    source = response.json()["added"][0]
    assert source["path"].startswith(str(paths.project_dir(project["id"])))
    assert (tmp_path / "paper.pdf").exists()
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    assert (
        client.delete(f"/projects/{project['id']}/sources/{source['id']}").status_code
        == 204
    )
    assert not Path(source["path"]).exists()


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
    assert (
        client.post(f"/projects/{project['id']}/sources/ghost/retry").status_code == 404
    )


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

    source = client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(pdf)]}
    ).json()["added"][0]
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

    response = client.post(
        f"/projects/{project['id']}/sources", json={"paths": ["paper.pdf"]}
    )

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
        f"/projects/{project['id']}/search",
        json={"query": "transformer memory", "limit": 5},
    ).json()

    assert result["semantic_used"] is True
    hit = result["results"][0]
    assert hit["source_name"] == "attention.pdf"
    assert hit["page_no"] == 1
    assert "quadratic memory" in hit["excerpt"]
    assert (
        hit["model"] == ""
    )  # records are built from the extracted text, not by a model


def test_related_material_is_cited_and_explained(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Related"}).json()
    pdf = make_pdf(
        tmp_path / "retrieval.pdf",
        [
            "Sparse retrieval beats BM25 on recall.",
            "BM25 evaluation uses recall at five.",
        ],
    )
    client.post(f"/projects/{project['id']}/sources", json={"paths": [pdf]})
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    hit = client.post(
        f"/projects/{project['id']}/search", json={"query": "sparse", "limit": 5}
    ).json()["results"][0]

    response = client.get(
        f"/projects/{project['id']}/records/{hit['record_id']}/related"
    )

    assert response.status_code == 200
    related = response.json()["results"][0]
    assert related["page_no"] == 2
    # A typed assertion leads the excerpt when one exists, else it starts with shares.
    excerpt = related["excerpt"]
    assert excerpt.endswith("shares entities: BM25")
    assert excerpt.startswith("shares entities:") or " · shares entities:" in excerpt
    assert related["matched"] == "graph"
    assert related["source_name"] == "retrieval.pdf"
    assert (
        client.get(f"/projects/{project['id']}/records/9999/related").status_code == 404
    )


def test_related_with_no_neighbours_is_an_empty_result(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "No related records"}).json()
    pdf = make_pdf(
        tmp_path / "solo.pdf", ["A unique section has no connected concept."]
    )
    client.post(f"/projects/{project['id']}/sources", json={"paths": [pdf]})
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    hit = client.post(
        f"/projects/{project['id']}/search", json={"query": "unique section"}
    ).json()["results"][0]

    response = client.get(
        f"/projects/{project['id']}/records/{hit['record_id']}/related"
    )

    assert response.status_code == 200
    assert response.json()["results"] == []


def test_record_detail_returns_the_full_selected_section(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Reader"}).json()
    pdf = make_pdf(
        tmp_path / "reader.pdf", ["first section text", "second section full text"]
    )
    client.post(f"/projects/{project['id']}/sources", json={"paths": [pdf]})
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    hit = client.post(
        f"/projects/{project['id']}/search", json={"query": "second section"}
    ).json()["results"][0]

    detail = client.get(f"/projects/{project['id']}/records/{hit['record_id']}")

    assert detail.status_code == 200
    assert detail.json()["text"] == "second section full text"
    assert detail.json()["page_no"] == 2
    assert detail.json()["source_name"] == "reader.pdf"
    assert client.get(f"/projects/{project['id']}/records/99999").status_code == 404


def test_chat_uses_project_evidence_and_saves_cited_history(client, tmp_path):
    client, model = client
    project = client.post("/projects", json={"name": "Chat"}).json()
    pdf = make_pdf(
        tmp_path / "chat.pdf",
        ["Attention is the key idea in this project. Transformers rely on it."],
    )
    client.post(f"/projects/{project['id']}/sources", json={"paths": [pdf]})
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    response = client.post(
        f"/projects/{project['id']}/chat", json={"question": "What is attention?"}
    )

    assert response.status_code == 200
    message = response.json()
    assert message["role"] == "assistant"
    assert "[1]" in message["content"]
    assert message["model"] == "stub-small"
    assert message["citations"][0]["source_name"] == "chat.pdf"
    assert message["citations"][0]["page_no"] == 1
    history = client.get(f"/projects/{project['id']}/chat").json()["messages"]
    assert [entry["role"] for entry in history] == ["user", "assistant"]
    assert history[1]["citations"] == message["citations"]
    assert model.last_chat is not None
    evidence_ids = {record["record_id"] for record in model.last_chat["evidence"]}
    assert model.last_chat["relationships"]
    assert all(
        item["record_id"] in evidence_ids for item in model.last_chat["relationships"]
    )
    assert model.chat_calls == 1  # ingest makes no model calls; only the answer does


def test_chat_greeting_without_a_chat_model_reports_what_to_configure(client):
    client, model = client
    replace_role(client, "chat", None)
    project = client.post("/projects", json={"name": "No model greeting"}).json()

    response = client.post(f"/projects/{project['id']}/chat", json={"question": "Hi!"})

    assert response.status_code == 503
    assert "configure a chat model" in response.json()["detail"]
    assert client.get(f"/projects/{project['id']}/chat").json()["messages"] == []


def test_chat_reports_insufficient_evidence_on_an_empty_project(client):
    client, model = client
    project = client.post("/projects", json={"name": "Empty chat"}).json()

    response = client.post(
        f"/projects/{project['id']}/chat", json={"question": "What is missing?"}
    )

    assert response.status_code == 200
    message = response.json()
    assert "enough evidence" in message["content"]
    assert message["model"] == "stub-small"
    assert message["citations"] == []
    assert model.chat_calls == 1
    assert len(client.get(f"/projects/{project['id']}/chat").json()["messages"]) == 2


def test_chat_answers_smalltalk_without_citations(client, tmp_path):
    client, model = client
    model.smalltalk = True
    project = client.post("/projects", json={"name": "Smalltalk"}).json()
    client.post(
        f"/projects/{project['id']}/sources",
        json={"paths": [make_pdf(tmp_path / "talk.pdf", ["Attention reduces memory."])]},
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    response = client.post(
        f"/projects/{project['id']}/chat", json={"question": "What's up?"}
    )

    assert response.status_code == 200
    message = response.json()
    assert message["content"] == "Hi there! Ask me about the project material."
    assert message["model"] == "stub-small"
    assert message["citations"] == []
    history = client.get(f"/projects/{project['id']}/chat").json()["messages"]
    assert [entry["role"] for entry in history] == ["user", "assistant"]


def test_chat_rejects_smalltalk_that_cites_evidence(client, tmp_path):
    client, model = client
    model.bad_smalltalk = True
    project = client.post("/projects", json={"name": "Bad smalltalk"}).json()
    client.post(
        f"/projects/{project['id']}/sources",
        json={"paths": [make_pdf(tmp_path / "talk.pdf", ["Attention reduces memory."])]},
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    response = client.post(
        f"/projects/{project['id']}/chat", json={"question": "Who are you?"}
    )

    assert response.status_code == 502
    assert "smalltalk" in response.json()["detail"]
    assert client.get(f"/projects/{project['id']}/chat").json()["messages"] == []


def test_chat_without_a_chat_model_reports_what_to_configure(client, tmp_path):
    client, _ = client
    replace_role(client, "chat", None)
    project = client.post("/projects", json={"name": "No chat model"}).json()
    client.post(
        f"/projects/{project['id']}/sources",
        json={
            "paths": [
                make_pdf(tmp_path / "evidence.pdf", ["Attention reduces memory."])
            ]
        },
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    response = client.post(
        f"/projects/{project['id']}/chat", json={"question": "What reduces memory?"}
    )

    assert response.status_code == 503
    assert "configure a chat model" in response.json()["detail"]
    assert client.get(f"/projects/{project['id']}/chat").json()["messages"] == []


def test_cancelled_chat_request_is_not_saved(client):
    client, _ = client
    project = client.post("/projects", json={"name": "Cancelled chat"}).json()

    assert (
        client.post(f"/projects/{project['id']}/chat/req-1/cancel").status_code == 204
    )
    response = client.post(
        f"/projects/{project['id']}/chat",
        json={"question": "Will this be saved?", "request_id": "req-1"},
    )

    assert response.status_code == 409
    assert client.get(f"/projects/{project['id']}/chat").json()["messages"] == []


def test_chat_rejects_citations_outside_retrieved_evidence(client, tmp_path):
    client, model = client
    project = client.post("/projects", json={"name": "Invalid citation"}).json()
    pdf = make_pdf(tmp_path / "citation.pdf", ["Evidence is available here."])
    client.post(f"/projects/{project['id']}/sources", json={"paths": [pdf]})
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    model.bad_chat_citation = True

    response = client.post(
        f"/projects/{project['id']}/chat", json={"question": "What is evidenced?"}
    )

    assert response.status_code == 502
    assert "not retrieved" in response.json()["detail"]
    assert client.get(f"/projects/{project['id']}/chat").json()["messages"] == []


def test_search_filters_by_source_type(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Filtered retrieval"}).json()
    first = make_pdf(tmp_path / "paper.pdf", ["Shared retrieval vocabulary."])
    second = make_pdf(tmp_path / "notes.pdf", ["Shared retrieval vocabulary."])
    client.post(
        f"/projects/{project['id']}/sources",
        json={"paths": [first], "source_type": "paper"},
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    client.post(
        f"/projects/{project['id']}/sources",
        json={"paths": [second], "source_type": "other"},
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


def test_remote_model_is_rejected(client):
    client, _ = client
    denied = client.put(
        "/settings",
        json={
            "roles": {"chat": {"base_url": "https://example.com/v1", "model": "cloud"}}
        },
    )
    assert denied.status_code == 400
    assert "only local providers are supported" in denied.json()["detail"]


def test_changed_source_replaces_its_derived_indexes(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Reindex"}).json()
    pdf = tmp_path / "changing.pdf"
    make_pdf(pdf, ["obsoletezebra attention finding"])
    source = client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(pdf)]}
    ).json()["added"][0]
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    make_pdf(pdf, ["Otter retrieval beats Zebra baseline."])
    response = client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(pdf)]}
    )
    assert response.json()["added"][0]["id"] == source["id"]
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    index = db.open_index_db(project["id"])
    try:
        assert index.execute("SELECT count(*) FROM record").fetchone()[0] == 1
        assert index.execute("SELECT count(*) FROM record_fts").fetchone()[0] == 1
        assert index.execute("SELECT count(*) FROM vec_record").fetchone()[0] == 1
        assert index.execute("SELECT count(*) FROM relationship").fetchone()[0] == 1
        assert index.execute("SELECT count(*) FROM record_graph").fetchone()[0] == 1
    finally:
        index.close()


def test_search_and_chat_fall_back_to_lexical_when_the_embedding_server_is_down(
    client, tmp_path
):
    client, _ = client
    project = client.post("/projects", json={"name": "Embedding down"}).json()
    client.post(
        f"/projects/{project['id']}/sources",
        json={
            "paths": [
                make_pdf(tmp_path / "down.pdf", ["Sparse attention reduces memory."])
            ]
        },
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    replace_role(
        client, "embedding", {"base_url": DEAD_ENDPOINT, "model": "stub-embed"}
    )

    result = client.post(
        f"/projects/{project['id']}/search", json={"query": "sparse"}
    ).json()
    response = client.post(
        f"/projects/{project['id']}/chat", json={"question": "What reduces memory?"}
    )

    assert result["semantic_used"] is False
    assert [hit["matched"] for hit in result["results"]] == ["lexical"]
    assert response.status_code == 200
    assert response.json()["citations"][0]["source_name"] == "down.pdf"


def test_sources_index_without_any_model_configured(client, tmp_path):
    client, _ = client
    replace_role(client, "embedding", None)
    replace_role(client, "chat", None)
    project = client.post("/projects", json={"name": "No models"}).json()
    pdf = make_pdf(tmp_path / "unconfigured.pdf", ["Plain text indexes lexically."])
    client.post(f"/projects/{project['id']}/sources", json={"paths": [pdf]})

    source = wait_until_done(client, project["id"])

    # Records are built from the extracted text, so ingest needs no model at all.
    assert source["status"] == "indexed"
    result = client.post(
        f"/projects/{project['id']}/search", json={"query": "indexes lexically"}
    )
    assert result.json()["results"]


def test_unexpected_job_error_fails_the_source_instead_of_leaving_it_processing(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path / "store"))
    app = db.open_app_db()
    index = db.open_index_db("proj1")
    app.execute(
        "INSERT INTO project (id, name, created_at, updated_at) VALUES ('proj1', 'p', 'now', 'now')"
    )
    source = sources.add_sources(
        app, index, "proj1", [make_pdf(tmp_path / "a.pdf")], "paper"
    )["added"][0]

    def explode(project_id: str, payload: dict[str, Any]) -> None:
        raise ValueError("unexpected")

    monkeypatch.setitem(pipeline.HANDLERS, pipeline.IMPORT, explode)
    with pytest.raises(ValueError, match="unexpected"):
        pipeline.run(
            {
                "project_id": "proj1",
                "kind": pipeline.IMPORT,
                "payload": json.dumps({"source_id": source["id"]}),
            }
        )

    settled = sources.get_source(index, source["id"])
    assert settled is not None
    assert settled["status"] == "failed"
    assert "unexpected" in (settled["error"] or "")
    index.close()
    app.close()


def test_retry_recovers_a_source_after_an_embedding_outage(client, tmp_path):
    client, _ = client
    embedding = client.get("/settings").json()["roles"]["embedding"]
    project = client.post("/projects", json={"name": "Outage"}).json()
    added = client.post(
        f"/projects/{project['id']}/sources",
        json={
            "paths": [make_pdf(tmp_path / "keep.pdf", ["first page", "second page"])]
        },
    ).json()["added"][0]
    assert wait_for_source(client, project["id"], added["id"])["status"] == "indexed"
    replace_role(
        client, "embedding", {"base_url": DEAD_ENDPOINT, "model": "stub-embed"}
    )

    client.post(f"/projects/{project['id']}/sources/{added['id']}/retry")
    settled = wait_for_source(client, project["id"], added["id"])

    # Records are model-free and survive; only the embedding step fails.
    assert settled["status"] == "partial"
    assert settled["error"]
    results = client.post(
        f"/projects/{project['id']}/search", json={"query": "page"}
    ).json()
    assert len(results["results"]) == 2

    replace_role(client, "embedding", embedding)
    client.post(f"/projects/{project['id']}/sources/{added['id']}/retry")
    assert wait_for_source(client, project["id"], added["id"])["status"] == "indexed"


def test_chat_rejects_a_citation_marker_without_a_matching_citation(client, tmp_path):
    client, model = client
    project = client.post("/projects", json={"name": "Dangling marker"}).json()
    client.post(
        f"/projects/{project['id']}/sources",
        json={
            "paths": [
                make_pdf(tmp_path / "marker.pdf", ["Evidence is available here."])
            ]
        },
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    model.bad_marker = True

    response = client.post(
        f"/projects/{project['id']}/chat", json={"question": "What is evidenced?"}
    )

    assert response.status_code == 502
    assert "no matching citation" in response.json()["detail"]
    assert client.get(f"/projects/{project['id']}/chat").json()["messages"] == []


def test_readding_an_indexed_file_as_another_type_reclassifies_it(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "Reclassify"}).json()
    pdf = make_pdf(tmp_path / "typed.pdf", ["Classification can change."])
    client.post(
        f"/projects/{project['id']}/sources",
        json={"paths": [pdf], "source_type": "paper"},
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    response = client.post(
        f"/projects/{project['id']}/sources",
        json={"paths": [pdf], "source_type": "meeting_note"},
    ).json()

    assert response["added"] == []
    assert response["skipped"][0]["source_type"] == "meeting_note"
    rows = client.get(f"/projects/{project['id']}/sources").json()["sources"]
    assert [row["source_type"] for row in rows] == ["meeting_note"]


def test_changing_the_embedding_model_reembeds_every_source(client, tmp_path):
    client, _ = client
    project = client.post("/projects", json={"name": "New embedder"}).json()
    for name in ("one.pdf", "two.pdf"):
        client.post(
            f"/projects/{project['id']}/sources",
            json={"paths": [make_pdf(tmp_path / name)]},
        )
    deadline = time.monotonic() + 15
    rows: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        rows = client.get(f"/projects/{project['id']}/sources").json()["sources"]
        if len(rows) == 2 and all(row["status"] == "indexed" for row in rows):
            break
        time.sleep(0.05)
    assert len(rows) == 2 and all(row["status"] == "indexed" for row in rows)
    embedding = client.get("/settings").json()["roles"]["embedding"]

    replace_role(client, "embedding", {**embedding, "model": "stub-embed-2"})

    stored: tuple[Any, int] = (None, 0)
    records = 0
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        index = db.open_index_db(project["id"])
        try:
            row = index.execute(
                "SELECT value FROM meta WHERE key = 'embedding_model'"
            ).fetchone()
            stored = (
                row[0] if row else None,
                index.execute("SELECT count(*) FROM vec_record").fetchone()[0],
            )
            records = index.execute("SELECT count(*) FROM record").fetchone()[0]
        finally:
            index.close()
        if stored == ("stub-embed-2", records):
            break
        time.sleep(0.05)
    assert stored == ("stub-embed-2", records)


def test_lexical_search_understands_korean_and_accented_words(client, tmp_path):
    client, _ = client
    replace_role(client, "embedding", None)
    project = client.post("/projects", json={"name": "Non-ASCII"}).json()
    note = tmp_path / "korean.md"
    note.write_text("이 모델은 성능이 좋다\n", encoding="utf-8")
    letter = tmp_path / "letter.txt"
    letter.write_text("the café naïve approach\n", encoding="utf-8")
    for path in (note, letter):
        added = client.post(
            f"/projects/{project['id']}/sources",
            json={"paths": [str(path)], "source_type": "personal_note"},
        ).json()["added"][0]
        assert (
            wait_for_source(client, project["id"], added["id"])["status"] == "indexed"
        )

    korean = client.post(
        f"/projects/{project['id']}/search", json={"query": "모델"}
    ).json()
    accented = client.post(
        f"/projects/{project['id']}/search", json={"query": "café"}
    ).json()

    assert korean["semantic_used"] is False
    assert korean["results"][0]["matched"] == "lexical"
    assert korean["results"][0]["source_name"] == "korean.md"
    assert accented["results"][0]["matched"] == "lexical"
    assert accented["results"][0]["source_name"] == "letter.txt"


def make_png(wiggles: int = 600) -> bytes:
    """A noisy 266px PNG, big enough to pass the figure size floor."""
    import random

    document = pymupdf.open()
    page = document.new_page(width=200, height=200)
    for index in range(wiggles):
        x, y = (index * 37) % 200, (index * 53) % 200
        page.draw_line(
            (x, y), (x + 7, y + 5), color=(random.random(), 0.6, 0.4), width=1.5
        )
    pixmap = page.get_pixmap(dpi=96)
    return bytes(pixmap.tobytes("png"))


def _image_deck(path, tiny: bool = False):
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    if tiny:
        # A 16px solid image: below the 64px/10KB figure floor.
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 16, 16), 0)
        pixmap.set_rect(pixmap.irect, (200, 30, 30))
        slide.shapes.add_picture(BytesIO(pixmap.tobytes("png")), 0, 0)
    else:
        slide.shapes.add_picture(BytesIO(make_png()), 0, 0)
    presentation.save(path)


def test_vision_describes_image_only_slides(client, tmp_path):
    client, model = client
    replace_role(
        client, "vision", {"base_url": model.base_url, "model": "stub-vision"}
    )
    project = client.post("/projects", json={"name": "Vision deck"}).json()
    _image_deck(tmp_path / "deck.pptx")
    added = client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(tmp_path / "deck.pptx")]}
    ).json()["added"][0]
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    detail = client.get(f"/projects/{project['id']}/sources/{added['id']}").json()
    section = detail["sections"][0]

    assert section["has_text"] == 1
    assert "[Diagram: A diagram showing the data flow" in section["text"]
    assert section["model"] == "stub-vision"
    assert model.vision_calls == 1
    # The description is searchable like any other section text.
    hit = client.post(
        f"/projects/{project['id']}/search", json={"query": "data flow blocks"}
    ).json()["results"][0]
    assert hit["source_name"] == "deck.pptx"


def test_vision_failure_leaves_the_source_partial(client, tmp_path):
    client, model = client
    model.vision_fails = True
    replace_role(
        client, "vision", {"base_url": model.base_url, "model": "stub-vision"}
    )
    project = client.post("/projects", json={"name": "Vision fails"}).json()
    _image_deck(tmp_path / "deck.pptx")
    client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(tmp_path / "deck.pptx")]}
    )
    assert wait_until_done(client, project["id"])["status"] == "partial"

    source = client.get(f"/projects/{project['id']}/sources").json()["sources"][0]
    assert "1 image description(s) failed" in (source["error"] or "")


def test_vision_describes_each_distinct_raster_figure_once(client, tmp_path):
    client, model = client
    replace_role(
        client, "vision", {"base_url": model.base_url, "model": "stub-vision"}
    )
    project = client.post("/projects", json={"name": "Vision pdf"}).json()
    document = pymupdf.open()
    png = make_png()  # one identical figure on both pages
    for _ in range(2):
        page = document.new_page()
        page.insert_text((72, 60), "A page about attention.")
        page.insert_image(pymupdf.Rect(72, 90, 320, 320), stream=png)
    document.save(tmp_path / "figures.pdf")
    client.post(
        f"/projects/{project['id']}/sources",
        json={"paths": [str(tmp_path / "figures.pdf")]},
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    source = client.get(f"/projects/{project['id']}/sources").json()["sources"][0]
    detail = client.get(f"/projects/{project['id']}/sources/{source['id']}").json()
    sections = detail["sections"]

    # Two pages, one identical figure each: one vision call, two figure lines.
    assert model.vision_calls == 1
    assert len(sections) == 2
    assert all("[Figure: A diagram showing" in section["text"] for section in sections)
    assert all(section["model"] == "stub-vision" for section in sections)


def test_vision_ignores_tiny_logos(client, tmp_path):
    client, model = client
    replace_role(
        client, "vision", {"base_url": model.base_url, "model": "stub-vision"}
    )
    project = client.post("/projects", json={"name": "Logo deck"}).json()
    _image_deck(tmp_path / "deck.pptx", tiny=True)
    client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(tmp_path / "deck.pptx")]}
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    assert model.vision_calls == 0
    source = client.get(f"/projects/{project['id']}/sources").json()["sources"][0]
    assert source["status"] == "indexed"


def test_vision_retries_and_reports_the_model_error(client, tmp_path):
    client, model = client
    model.vision_fails = True
    replace_role(
        client, "vision", {"base_url": model.base_url, "model": "stub-vision"}
    )
    project = client.post("/projects", json={"name": "Vision retry"}).json()
    _image_deck(tmp_path / "deck.pptx")
    client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(tmp_path / "deck.pptx")]}
    )
    assert wait_until_done(client, project["id"])["status"] == "partial"

    # Both attempts hit the model before the image is given up on (FR-22).
    assert model.vision_calls == 2
    source = client.get(f"/projects/{project['id']}/sources").json()["sources"][0]
    assert "1 image description(s) failed; first:" in source["error"]


def test_vision_reuses_descriptions_after_a_reimport(client, tmp_path):
    client, model = client
    replace_role(
        client, "vision", {"base_url": model.base_url, "model": "stub-vision"}
    )
    project = client.post("/projects", json={"name": "Vision cache"}).json()
    _image_deck(tmp_path / "deck.pptx")
    client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(tmp_path / "deck.pptx")]}
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    assert model.vision_calls == 1

    # Deleting and re-adding the same deck must not describe the figure again.
    source = client.get(f"/projects/{project['id']}/sources").json()["sources"][0]
    client.delete(f"/projects/{project['id']}/sources/{source['id']}")
    client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(tmp_path / "deck.pptx")]}
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    assert model.vision_calls == 1

    detail = client.get(f"/projects/{project['id']}/sources").json()["sources"][0]
    detail = client.get(f"/projects/{project['id']}/sources/{detail['id']}").json()
    assert "[Diagram: A diagram showing" in detail["sections"][0]["text"]


def test_vision_downscales_oversized_images(client, tmp_path):
    client, model = client
    replace_role(
        client, "vision", {"base_url": model.base_url, "model": "stub-vision"}
    )
    project = client.post("/projects", json={"name": "Big figure"}).json()
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 40), "Oversized figure.")
    # A 2667x2000 px figure, way above the 1024px shrink limit.
    page.insert_image(
        pymupdf.Rect(72, 60, 2120, 1560), stream=make_png(), keep_proportion=True
    )
    document.save(tmp_path / "big.pdf")
    client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(tmp_path / "big.pdf")]}
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    import base64 as b64

    data = model.last_vision_image_url.split(",", 1)[1]
    decoded = pymupdf.open(stream=b64.b64decode(data), filetype="jpeg")
    assert max(decoded[0].rect.width, decoded[0].rect.height) <= 1030


def test_vision_skips_decoration_without_failing_the_source(client, tmp_path):
    client, model = client
    model.vision_skips = True
    replace_role(
        client, "vision", {"base_url": model.base_url, "model": "stub-vision"}
    )
    project = client.post("/projects", json={"name": "Joke slide"}).json()
    _image_deck(tmp_path / "deck.pptx")
    client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(tmp_path / "deck.pptx")]}
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    # One call to classify, no description, nothing partial, no note left.
    assert model.vision_calls == 1
    source = client.get(f"/projects/{project['id']}/sources").json()["sources"][0]
    assert source["status"] == "indexed"
    assert source["note"] == ""
    assert source["error"] is None

    # Skips are context-dependent, so a re-import asks again instead of caching.
    client.delete(f"/projects/{project['id']}/sources/{source['id']}")
    client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(tmp_path / "deck.pptx")]}
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"
    assert model.vision_calls == 2


def test_vision_sends_the_section_text_and_keeps_alone_images(client, tmp_path):
    client, model = client
    replace_role(
        client, "vision", {"base_url": model.base_url, "model": "stub-vision"}
    )
    project = client.post("/projects", json={"name": "Context check"}).json()
    document = pymupdf.open()
    png = make_png()
    # Page 1: text plus figure — the model must see the page's own text.
    first = document.new_page()
    first.insert_text((72, 60), "A page about attention.")
    first.insert_image(pymupdf.Rect(72, 90, 320, 320), stream=png)
    # Page 2: a different figure, alone — no section text at all.
    second = document.new_page()
    second.insert_image(pymupdf.Rect(72, 90, 320, 320), stream=make_png(wiggles=601))
    document.save(tmp_path / "context.pdf")
    client.post(
        f"/projects/{project['id']}/sources", json={"paths": [str(tmp_path / "context.pdf")]}
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    # The first page's context carried the page text; the second had none.
    assert "A page about attention." in model.vision_contexts[0]
    assert model.vision_contexts[1] == "(no section text)"
    assert model.vision_calls == 2
    source = client.get(f"/projects/{project['id']}/sources").json()["sources"][0]
    detail = client.get(f"/projects/{project['id']}/sources/{source['id']}").json()
    sections = detail["sections"]
    assert "[Figure: A diagram showing" in sections[0]["text"]
    assert "[Figure: A diagram showing" in sections[1]["text"]
    assert sections[1]["has_text"] == 1


def test_embed_retries_a_cancelled_model_load(client, monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "_EMBED_ATTEMPTS", ((1, 0.0), (2, 0.01), (3, 0.01)))
    client, model = client
    model.embed_failures = 1  # first embed request fails like LM Studio did
    project = client.post("/projects", json={"name": "Embed retry"}).json()
    client.post(
        f"/projects/{project['id']}/sources",
        json={"paths": [make_pdf(tmp_path / "retry.pdf", ["Attention reduces memory."])]},
    )
    assert wait_until_done(client, project["id"])["status"] == "indexed"

    source = client.get(f"/projects/{project['id']}/sources").json()["sources"][0]
    assert source["status"] == "indexed"
    assert model.embed_calls >= 2


def test_embed_gives_up_after_three_attempts(client, monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "_EMBED_ATTEMPTS", ((1, 0.0), (2, 0.01), (3, 0.01)))
    client, model = client
    model.embed_failures = 99
    project = client.post("/projects", json={"name": "Embed stuck"}).json()
    client.post(
        f"/projects/{project['id']}/sources",
        json={"paths": [make_pdf(tmp_path / "stuck.pdf", ["Attention reduces memory."])]},
    )
    assert wait_until_done(client, project["id"])["status"] == "partial"
    assert "Failed to load model" in (
        client.get(f"/projects/{project['id']}/sources").json()["sources"][0]["error"]
        or ""
    )
