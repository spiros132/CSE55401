"""Concept graph and related material (FR-17)."""

import json
import sqlite3

import pytest

from thinkshelf.core import db, graph, retrieve


@pytest.fixture
def index(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path / "store"))
    conn = db.open_index_db("graphproject")
    yield conn
    conn.close()


def add_source(conn: sqlite3.Connection, source_id: str, name: str) -> None:
    conn.execute(
        "INSERT INTO source (id, path, name, source_type, sha256, size, mtime, "
        "extractor_version, status, imported_at) VALUES (?, ?, ?, 'paper', ?, 1, 1, '2', "
        "'indexed', 'now')",
        (source_id, f"/tmp/{name}", name, source_id * 8),
    )


def add_record(
    conn: sqlite3.Connection, source_id: str, ordinal: int, text: str, keywords: list[str]
) -> int:
    cursor = conn.execute(
        "INSERT INTO section (source_id, ordinal, kind, title, page_no, text) "
        "VALUES (?, ?, 'chunk', ?, ?, ?)",
        (source_id, ordinal, f"section {ordinal}", ordinal, text),
    )
    assert cursor.lastrowid is not None
    cursor = conn.execute(
        "INSERT INTO record (source_id, section_id, ordinal, text, summary, keywords, model, "
        "prompt_version) VALUES (?, ?, ?, ?, ?, ?, 'stub', '1')",
        (source_id, cursor.lastrowid, ordinal, text, f"summary {ordinal}", json.dumps(keywords)),
    )
    assert cursor.lastrowid is not None
    conn.execute(
        "INSERT INTO record_fts (rowid, text, summary) VALUES (?, ?, ?)",
        (cursor.lastrowid, text, f"summary {ordinal}"),
    )
    return cursor.lastrowid


def test_concepts_are_normalised_deduplicated_and_counted(index):
    add_source(index, "a", "a.pdf")
    record = add_record(index, "a", 1, "body", ["Graph RAG", "graph   rag", "Retrieval"])

    graph.reindex(index, "a")

    names = [row["name"] for row in index.execute("SELECT name FROM concept ORDER BY name")]
    assert names == ["graph rag", "retrieval"]
    linked = index.execute(
        "SELECT count(*) FROM record_concept WHERE record_id = ?", (record,)
    ).fetchone()[0]
    assert linked == 2
    assert index.execute("SELECT df FROM concept WHERE name = 'graph rag'").fetchone()[0] == 1


def test_neighbours_follow_shared_concepts_but_skip_ubiquitous_ones(index):
    add_source(index, "a", "a.pdf")
    anchors = [add_record(index, "a", n, "body", ["common term"]) for n in range(1, 7)]
    rare = add_record(index, "a", 7, "kernel methods", ["kernel trick"])
    partner = add_record(index, "a", 8, "support vectors", ["kernel trick"])
    graph.reindex(index, "a")

    assert graph.neighbours(index, [rare], 10) == [partner]
    assert graph.neighbours(index, [anchors[0]], 10) == []


def test_related_returns_the_shared_concept_names(index):
    add_source(index, "a", "a.pdf")
    first = add_record(index, "a", 1, "graph retrieval", ["graph rag", "retrieval"])
    second = add_record(index, "a", 2, "retrieval again", ["graph rag", "retrieval"])
    graph.reindex(index, "a")

    related = graph.related(index, first, 10)

    assert [neighbour for neighbour, _, _ in related] == [second]
    assert "graph rag" in related[0][1]
    assert related[0][2] > 0


def test_search_surfaces_a_neighbour_the_query_never_mentions(index):
    add_source(index, "a", "a.pdf")
    for ordinal in range(1, 7):
        add_record(index, "a", ordinal, "filler words", ["common term"])
    hit = add_record(index, "a", 7, "zebra crossing", ["rare concept"])
    neighbour = add_record(index, "a", 8, "support vectors", ["rare concept"])
    graph.reindex(index, "a")

    result = retrieve.search(index, "zebra", limit=5)

    assert [row["record_id"] for row in result["results"]][0] == hit
    graph_hits = [row for row in result["results"] if row["matched"] == "graph"]
    assert [row["record_id"] for row in graph_hits] == [neighbour]


def test_related_hits_carry_citation_and_reason(index):
    add_source(index, "a", "a.pdf")
    add_source(index, "b", "b.pdf")
    first = add_record(index, "a", 1, "graph retrieval", ["graph rag"])
    second = add_record(index, "b", 2, "rag systems", ["graph rag"])
    graph.reindex(index, "a")
    graph.reindex(index, "b")

    results = retrieve.related_hits(index, first, 10)

    assert [row["record_id"] for row in results] == [second]
    assert results[0]["source_name"] == "b.pdf"
    assert results[0]["page_no"] == 2
    assert results[0]["excerpt"] == "shares concepts: graph rag"
    assert results[0]["matched"] == "graph"
