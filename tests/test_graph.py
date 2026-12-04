"""Entity graph and related material (FR-17)."""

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
    conn: sqlite3.Connection, source_id: str, ordinal: int, text: str
) -> int:
    cursor = conn.execute(
        "INSERT INTO section (source_id, ordinal, kind, title, page_no, text) "
        "VALUES (?, ?, 'chunk', ?, ?, ?)",
        (source_id, ordinal, f"section {ordinal}", ordinal, text),
    )
    assert cursor.lastrowid is not None
    cursor = conn.execute(
        "INSERT INTO record (source_id, section_id, ordinal, text, summary, model, "
        "prompt_version) VALUES (?, ?, ?, ?, ?, 'stub', '1')",
        (source_id, cursor.lastrowid, ordinal, text, f"summary {ordinal}"),
    )
    assert cursor.lastrowid is not None
    conn.execute(
        "INSERT INTO record_fts (rowid, text, summary) VALUES (?, ?, ?)",
        (cursor.lastrowid, text, f"summary {ordinal}"),
    )
    return cursor.lastrowid


def add_entity(conn: sqlite3.Connection, name: str) -> int:
    key = name.casefold()
    conn.execute(
        "INSERT INTO entity (name, name_key, entity_type, description) "
        "VALUES (?, ?, 'Concept', '')",
        (name, key),
    )
    row = conn.execute("SELECT id FROM entity WHERE name_key = ?", (key,)).fetchone()
    assert row is not None
    return int(row["id"])


def link(conn: sqlite3.Connection, record_id: int, entity_id: int) -> None:
    conn.execute(
        "INSERT INTO record_entity (record_id, entity_id) VALUES (?, ?)",
        (record_id, entity_id),
    )


def test_neighbours_follow_shared_entities_but_skip_ubiquitous_ones(index):
    add_source(index, "a", "a.pdf")
    common = add_entity(index, "common term")
    rare = add_entity(index, "kernel trick")
    anchors = [add_record(index, "a", n, "body") for n in range(1, 7)]
    for anchor in anchors:
        link(index, anchor, common)
    record = add_record(index, "a", 7, "kernel methods")
    partner = add_record(index, "a", 8, "support vectors")
    link(index, record, rare)
    link(index, partner, rare)

    assert graph.neighbours(index, [record], 10) == [partner]
    assert graph.neighbours(index, [anchors[0]], 10) == []


def test_related_returns_the_shared_entity_names(index):
    add_source(index, "a", "a.pdf")
    entity = add_entity(index, "graph rag")
    first = add_record(index, "a", 1, "graph retrieval")
    second = add_record(index, "a", 2, "retrieval again")
    link(index, first, entity)
    link(index, second, entity)

    related = graph.related(index, first, 10)

    assert [neighbour for neighbour, _, _ in related] == [second]
    assert related[0][1] == "graph rag"
    assert related[0][2] > 0


def test_search_surfaces_a_neighbour_the_query_never_mentions(index):
    add_source(index, "a", "a.pdf")
    common = add_entity(index, "common term")
    rare = add_entity(index, "rare concept")
    for ordinal in range(1, 7):
        link(index, add_record(index, "a", ordinal, "filler words"), common)
    hit = add_record(index, "a", 7, "zebra crossing")
    neighbour = add_record(index, "a", 8, "support vectors")
    link(index, hit, rare)
    link(index, neighbour, rare)

    result = retrieve.search(index, "zebra", limit=5)

    assert [row["record_id"] for row in result["results"]][0] == hit
    graph_hits = [row for row in result["results"] if row["matched"] == "graph"]
    assert [row["record_id"] for row in graph_hits] == [neighbour]


def test_related_hits_carry_citation_and_reason(index):
    add_source(index, "a", "a.pdf")
    add_source(index, "b", "b.pdf")
    entity = add_entity(index, "graph rag")
    first = add_record(index, "a", 1, "graph retrieval")
    second = add_record(index, "b", 2, "rag systems")
    link(index, first, entity)
    link(index, second, entity)

    results = retrieve.related_hits(index, first, 10)

    assert [row["record_id"] for row in results] == [second]
    assert results[0]["source_name"] == "b.pdf"
    assert results[0]["page_no"] == 2
    assert results[0]["excerpt"] == "shares entities: graph rag"
    assert results[0]["matched"] == "graph"


def test_prune_drops_entities_no_record_mentions(index):
    add_source(index, "a", "a.pdf")
    entity = add_entity(index, "orphan")
    record = add_record(index, "a", 1, "body")
    link(index, record, entity)

    with db.transaction(index):
        index.execute("DELETE FROM record WHERE id = ?", (record,))
    graph.prune(index)

    assert index.execute("SELECT count(*) FROM entity").fetchone()[0] == 0
