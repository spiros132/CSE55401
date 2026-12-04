"""Lexical entity/relationship extraction and storage (FR-17)."""

import sqlite3

import pytest

from thinkshelf.core import db, graph, relationships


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
        "'4', 'indexed', 'now')",
        (source_id, f"/tmp/{source_id}.pdf", source_id * 8),
    )


def add_record(
    conn: sqlite3.Connection,
    source_id: str = "s1",
    title: str = "section",
    text: str = "body",
) -> int:
    cursor = conn.execute(
        "INSERT INTO section (source_id, ordinal, kind, title, page_no, text) "
        "VALUES (?, 1, 'chunk', ?, 1, ?)",
        (source_id, title, text),
    )
    assert cursor.lastrowid is not None
    cursor = conn.execute(
        "INSERT INTO record (source_id, section_id, ordinal, text, summary, model, "
        "prompt_version) VALUES (?, ?, 1, ?, '', '', '')",
        (source_id, cursor.lastrowid, text),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def names(conn: sqlite3.Connection) -> list[str]:
    return [row["name"] for row in conn.execute("SELECT name FROM entity ORDER BY id")]


def pairs(conn: sqlite3.Connection) -> list[tuple[str, str, str]]:
    return [
        (row["source"], row["relation"], row["target"])
        for row in conn.execute(
            "SELECT s.name AS source, r.relation, t.name AS target "
            "FROM relationship r JOIN entity s ON s.id = r.source_entity_id "
            "JOIN entity t ON t.id = r.target_entity_id ORDER BY r.id"
        )
    ]


def test_entities_come_from_title_and_capitalized_terms(index):
    add_source(index)
    add_record(
        index,
        title="Attention",
        text="Sparse Attention reduces memory. BM25 stays lexical.",
    )

    relationships.extract_source(index, "s1")

    assert names(index) == ["Attention", "Sparse Attention", "BM25"]


def test_entity_names_are_deduped_case_insensitively(index):
    add_source(index)
    add_record(index, text="Graph RAG extends retrieval. GRAPH  RAG needs both.")

    relationships.extract_source(index, "s1")

    assert names(index) == ["Graph RAG"]


def test_entities_are_capped(index):
    add_source(index)
    text = " ".join(f"Entity{n} appears here." for n in range(100))
    add_record(index, text=text)

    relationships.extract_source(index, "s1")

    assert (
        index.execute("SELECT count(*) FROM entity").fetchone()[0]
        == relationships.MAX_ENTITIES
    )


def test_relationships_are_co_occurrence_pairs(index):
    add_source(index)
    record = add_record(
        index, title="Attention", text="Sparse Attention reduces memory."
    )

    relationships.extract_source(index, "s1")

    assert pairs(index) == [
        ("Attention", "co-occurs with", "Sparse Attention"),
    ]
    row = index.execute(
        "SELECT description, model, prompt_version FROM relationship"
    ).fetchone()
    assert row["description"] == "Appear together in “Attention”."
    assert row["model"] == ""
    status = index.execute(
        "SELECT status, model, prompt_version FROM record_graph WHERE record_id = ?",
        (record,),
    ).fetchone()
    assert status["status"] == "ok"
    assert status["model"] == ""


def test_relationships_are_capped(index):
    add_source(index)
    text = " ".join(f"Entity{n} appears here." for n in range(100))
    add_record(index, text=text)

    relationships.extract_source(index, "s1")

    assert index.execute("SELECT count(*) FROM relationship").fetchone()[0] == (
        relationships.MAX_TRIPLETS
    )


def test_a_single_entity_has_no_relationship(index):
    add_source(index)
    add_record(index, text="Attention is the only capitalized word here.")

    relationships.extract_source(index, "s1")

    assert names(index) == ["Attention"]
    assert pairs(index) == []


def test_context_carries_entity_and_relationship_provenance(index):
    add_source(index)
    record = add_record(
        index, title="Attention", text="Sparse Attention reduces memory."
    )
    relationships.extract_source(index, "s1")

    context = relationships.context(index, [record])

    assert [entity["name"] for entity in context["entities"]] == [
        "Attention",
        "Sparse Attention",
    ]
    assert {entity["record_id"] for entity in context["entities"]} == {record}
    assert context["relationships"] == [
        {
            "source": "Attention",
            "relation": "co-occurs with",
            "target": "Sparse Attention",
            "description": "Appear together in “Attention”.",
            "record_id": record,
        }
    ]


def test_deleting_a_record_cascades_and_prune_removes_orphan_entities(index):
    add_source(index)
    record = add_record(
        index, title="Attention", text="Sparse Attention reduces memory."
    )
    relationships.extract_source(index, "s1")

    with db.transaction(index):
        index.execute("DELETE FROM record WHERE id = ?", (record,))
    graph.prune(index)

    assert index.execute("SELECT count(*) FROM entity").fetchone()[0] == 0
    assert index.execute("SELECT count(*) FROM relationship").fetchone()[0] == 0
    assert index.execute("SELECT count(*) FROM record_graph").fetchone()[0] == 0
