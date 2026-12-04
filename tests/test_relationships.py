"""Entity/relationship extraction and storage (FR-17, FR-20, FR-22)."""

import json
import sqlite3
from typing import Any

import httpx2
import pytest

from thinkshelf.core import db, graph, relationships
from thinkshelf.core.config import ModelRole
from thinkshelf.core.llm import LLMError, ModelClient


@pytest.fixture
def index(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path / "store"))
    conn = db.open_index_db("relations")
    yield conn
    conn.close()


def add_source(conn: sqlite3.Connection, source_id: str = "s1") -> None:
    conn.execute(
        "INSERT INTO source (id, path, name, source_type, sha256, size, mtime, "
        "extractor_version, status, imported_at) VALUES (?, ?, 'paper.pdf', 'paper', ?, 1, 1, "
        "'2', 'indexed', 'now')",
        (source_id, f"/tmp/{source_id}.pdf", source_id * 8),
    )


def add_record(conn: sqlite3.Connection, source_id: str = "s1", text: str = "body") -> int:
    cursor = conn.execute(
        "INSERT INTO section (source_id, ordinal, kind, title, page_no, text) "
        "VALUES (?, 1, 'chunk', 'section', 1, ?)",
        (source_id, text),
    )
    assert cursor.lastrowid is not None
    cursor = conn.execute(
        "INSERT INTO record (source_id, section_id, ordinal, text, summary, model, "
        "prompt_version) VALUES (?, ?, 1, ?, 'summary', 'stub', '1')",
        (source_id, cursor.lastrowid, text),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def fake_model(*replies: dict[str, Any] | str) -> ModelClient:
    pending = iter(replies)

    def handle(request: httpx2.Request) -> httpx2.Response:
        reply = next(pending)
        content = reply if isinstance(reply, str) else json.dumps(reply)
        return httpx2.Response(200, json={"choices": [{"message": {"content": content}}]})

    return ModelClient(
        ModelRole("http://127.0.0.1:1234/v1", "stub-small"),
        httpx2.Client(transport=httpx2.MockTransport(handle), base_url="http://test"),
    )


def graph_payload() -> dict[str, Any]:
    return {
        "entities": [
            {
                "entity_name": "Graph RAG",
                "entity_type": "Method",
                "entity_description": "A retrieval method.",
            },
            {
                "entity_name": "graph   rag",
                "entity_type": "Method",
                "entity_description": "A retrieval method that expands search through a graph.",
            },
            {
                "entity_name": "Retrieval",
                "entity_type": "Method",
                "entity_description": "Finding relevant records.",
            },
        ],
        "relationships": [
            {
                "source_entity": "Graph RAG",
                "target_entity": "Retrieval",
                "relation": "extends",
                "relationship_description": "Graph RAG extends retrieval with graph links.",
            },
            {
                "source_entity": "Graph RAG",
                "target_entity": "Missing",
                "relation": "uses",
                "relationship_description": "This endpoint was never extracted.",
            },
            {
                "source_entity": "Graph RAG",
                "target_entity": "Graph RAG",
                "relation": "is",
                "relationship_description": "A self relation.",
            },
            {
                "source_entity": "Graph RAG",
                "target_entity": "Retrieval",
                "relation": "extends",
                "relationship_description": "A duplicate.",
            },
        ],
    }


def test_extract_record_normalises_and_drops_invalid_relationships():
    draft = relationships.extract_record(fake_model(graph_payload()), "text")

    assert [entity.entity_name for entity in draft.entities] == ["Graph RAG", "Retrieval"]
    assert draft.entities[0].entity_description.endswith("through a graph.")
    assert len(draft.relationships) == 1
    assert draft.relationships[0].source_entity == "Graph RAG"
    assert draft.relationships[0].target_entity == "Retrieval"


def test_extract_record_repairs_invalid_json_once():
    client = fake_model("{broken", graph_payload())

    draft = relationships.extract_record(client, "text")

    assert len(draft.entities) == 2


def test_extract_record_rejects_two_invalid_replies():
    with pytest.raises(LLMError):
        relationships.extract_record(fake_model("{broken", "{still broken"), "text")


def test_extract_source_stores_entities_relations_and_status(index):
    add_source(index)
    record = add_record(index)

    assert relationships.extract_source(index, fake_model(graph_payload()), "s1") == 0

    assert index.execute("SELECT count(*) FROM entity").fetchone()[0] == 2
    assert index.execute("SELECT count(*) FROM record_entity").fetchone()[0] == 2
    assert index.execute("SELECT count(*) FROM relationship").fetchone()[0] == 1
    status = index.execute(
        "SELECT status, model FROM record_graph WHERE record_id = ?", (record,)
    ).fetchone()
    assert status["status"] == "ok"
    assert status["model"] == "stub-small"


def test_extract_source_flags_a_failure_without_dropping_the_record(index):
    add_source(index)
    record = add_record(index)

    assert relationships.extract_source(index, fake_model("{broken", "{broken"), "s1") == 1

    assert index.execute("SELECT count(*) FROM relationship").fetchone()[0] == 0
    status = index.execute(
        "SELECT status, error FROM record_graph WHERE record_id = ?", (record,)
    ).fetchone()
    assert status["status"] == "failed"
    assert "relationship extraction" in status["error"]


def test_context_carries_entity_and_relationship_provenance(index):
    add_source(index)
    record = add_record(index)
    relationships.extract_source(index, fake_model(graph_payload()), "s1")

    context = relationships.context(index, [record])

    assert [entity["name"] for entity in context["entities"]] == ["Graph RAG", "Retrieval"]
    assert {entity["record_id"] for entity in context["entities"]} == {record}
    assert context["relationships"] == [
        {
            "source": "Graph RAG",
            "relation": "extends",
            "target": "Retrieval",
            "description": "Graph RAG extends retrieval with graph links.",
            "record_id": record,
        }
    ]


def test_deleting_a_record_cascades_and_prune_removes_orphan_entities(index):
    add_source(index)
    record = add_record(index)
    relationships.extract_source(index, fake_model(graph_payload()), "s1")

    with db.transaction(index):
        index.execute("DELETE FROM record WHERE id = ?", (record,))
    graph.prune(index)

    assert index.execute("SELECT count(*) FROM entity").fetchone()[0] == 0
    assert index.execute("SELECT count(*) FROM relationship").fetchone()[0] == 0
    assert index.execute("SELECT count(*) FROM record_graph").fetchone()[0] == 0
