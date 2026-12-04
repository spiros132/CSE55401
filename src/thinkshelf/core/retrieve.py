"""Hybrid retrieval: FTS5 BM25 + vector KNN, fused with reciprocal rank (FR-10, FR-14)."""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from typing import TypedDict, cast

from thinkshelf.core import embed, graph
from thinkshelf.core.llm import ModelClient
from thinkshelf.wire import Match, RecordDetail, SearchHit, SearchOut, SourceType

RRF_K = 60
EXCERPT_CHARS = 240
OVERFETCH = 5

# Unicode words, so Korean and accented terms reach the index instead of being dropped.
_TOKEN = re.compile(r"\w{2,}")
_HANGUL = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]")


class _Hydrated(TypedDict):
    record_id: int
    source_id: str
    source_name: str
    source_type: SourceType
    path: str
    page_no: int | None
    title: str
    summary: str
    excerpt: str
    model: str


def _wanted(items: list[str] | None) -> bool:
    return items is not None and len(items) > 0


def _tokens(query: str) -> list[str]:
    seen: dict[str, None] = {}
    for match in _TOKEN.finditer(query):
        seen.setdefault(match.group(0).lower(), None)
    return list(seen)


def _filter_sql(
    source_types: list[str] | None, source_ids: list[str] | None
) -> tuple[str, list[str]]:
    clauses: list[str] = []
    params: list[str] = []
    if _wanted(source_types):
        assert source_types is not None
        clauses.append(f"s.source_type IN ({','.join('?' * len(source_types))})")
        params.extend(source_types)
    if _wanted(source_ids):
        assert source_ids is not None
        clauses.append(f"s.id IN ({','.join('?' * len(source_ids))})")
        params.extend(source_ids)
    if not clauses:
        return "", []
    return " AND " + " AND ".join(clauses), params


def _lexical(
    conn: sqlite3.Connection,
    tokens: list[str],
    source_types: list[str] | None,
    source_ids: list[str] | None,
    limit: int,
) -> list[int]:
    if not tokens:
        return []
    # A Korean word is indexed with its particles (모델은), so a stem needs a prefix query.
    match = " OR ".join(
        f'"{token}"*' if _HANGUL.search(token) else f'"{token}"' for token in tokens
    )
    extra, params = _filter_sql(source_types, source_ids)
    rows = conn.execute(
        f"""
        SELECT record_fts.rowid AS record_id
          FROM record_fts
          JOIN record r ON r.id = record_fts.rowid
          JOIN source s ON s.id = r.source_id
         WHERE record_fts MATCH ?{extra}
         ORDER BY bm25(record_fts)
         LIMIT ?
        """,
        (match, *params, limit),
    ).fetchall()
    return [row["record_id"] for row in rows]


def _semantic(
    conn: sqlite3.Connection,
    embedder: ModelClient,
    query: str,
    source_types: list[str] | None,
    source_ids: list[str] | None,
    limit: int,
) -> list[int]:
    hits = embed.query(
        conn,
        embedder,
        query,
        limit * (OVERFETCH if _wanted(source_types) or _wanted(source_ids) else 1),
    )
    if not hits:
        return []
    allowed = _allowed_ids(
        conn, [record_id for record_id, _ in hits], source_types, source_ids
    )
    return [record_id for record_id, _ in hits if record_id in allowed][:limit]


def _allowed_ids(
    conn: sqlite3.Connection,
    record_ids: list[int],
    source_types: list[str] | None,
    source_ids: list[str] | None,
) -> set[int]:
    if not record_ids or not (_wanted(source_types) or _wanted(source_ids)):
        return set(record_ids)
    extra, params = _filter_sql(source_types, source_ids)
    rows = conn.execute(
        f"""
        SELECT r.id AS record_id
          FROM record r
          JOIN source s ON s.id = r.source_id
         WHERE r.id IN ({",".join("?" * len(record_ids))}){extra}
        """,
        (*record_ids, *params),
    ).fetchall()
    return {row["record_id"] for row in rows}


def _rrf(rankings: list[list[int]]) -> list[tuple[int, float, int]]:
    scores: dict[int, float] = defaultdict(float)
    matches: dict[int, int] = defaultdict(int)
    for ranking in rankings:
        for position, record_id in enumerate(ranking, start=1):
            scores[record_id] += 1.0 / (RRF_K + position)
            matches[record_id] += 1
    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    return [(record_id, score, matches[record_id]) for record_id, score in ordered]


def _hydrate(conn: sqlite3.Connection, record_ids: list[int]) -> dict[int, _Hydrated]:
    if not record_ids:
        return {}
    rows = conn.execute(
        f"""
        SELECT r.id, r.summary, r.text, r.model,
               s.id AS source_id, s.name AS source_name, s.source_type, s.path,
               sec.page_no, sec.title
          FROM record r
          JOIN source s ON s.id = r.source_id
          JOIN section sec ON sec.id = r.section_id
         WHERE r.id IN ({",".join("?" * len(record_ids))})
        """,
        record_ids,
    ).fetchall()
    hydrated: dict[int, _Hydrated] = {}
    for row in rows:
        excerpt = row["summary"] or row["text"][:EXCERPT_CHARS]
        hydrated[row["id"]] = {
            "record_id": row["id"],
            "source_id": row["source_id"],
            "source_name": row["source_name"],
            "source_type": row["source_type"],
            "path": row["path"],
            "page_no": row["page_no"],
            "title": row["title"],
            "summary": row["summary"],
            "excerpt": excerpt[:EXCERPT_CHARS],
            "model": row["model"],
        }
    return hydrated


def search(
    conn: sqlite3.Connection,
    query: str,
    *,
    source_types: list[str] | None = None,
    source_ids: list[str] | None = None,
    limit: int = 10,
    embedder: ModelClient | None = None,
) -> SearchOut:
    query = query.strip()
    if not query:
        return {"results": [], "semantic_used": False}

    lexical = _lexical(conn, _tokens(query), source_types, source_ids, limit)
    semantic: list[int] = []
    if embedder is not None:
        semantic = _semantic(conn, embedder, query, source_types, source_ids, limit)

    # Third ranking: entities shared with the strongest hits, so related material surfaces
    # even when the query words never appear in it (FR-17).
    seeds = [record_id for record_id, _, _ in _rrf([lexical, semantic])][:limit]
    neighbours = graph.neighbours(conn, seeds, limit)
    keep = _allowed_ids(conn, neighbours, source_types, source_ids)
    linked = [record_id for record_id in neighbours if record_id in keep]

    fused = _rrf([ranking for ranking in (lexical, semantic, linked) if ranking])
    hydrated = _hydrate(conn, [record_id for record_id, _, _ in fused[:limit]])
    semantic_ids = set(semantic)
    linked_ids = set(linked)

    results: list[SearchHit] = []
    for record_id, score, matches in fused[:limit]:
        record = hydrated.get(record_id)
        if record is None:
            continue
        matched: Match = (
            "both"
            if matches > 1
            else (
                "graph"
                if record_id in linked_ids
                else ("semantic" if record_id in semantic_ids else "lexical")
            )
        )
        results.append({**record, "score": round(score, 6), "matched": matched})
    return {"results": results, "semantic_used": bool(semantic)}


def record_detail(conn: sqlite3.Connection, record_id: int) -> RecordDetail | None:
    row = conn.execute(
        """
        SELECT r.id AS record_id, r.source_id, s.name AS source_name, s.source_type, s.path,
               sec.page_no, sec.title, r.text, r.summary, r.model
          FROM record r
          JOIN source s ON s.id = r.source_id
          JOIN section sec ON sec.id = r.section_id
         WHERE r.id = ?
        """,
        (record_id,),
    ).fetchone()
    return cast(RecordDetail, dict(row)) if row is not None else None


def related_hits(
    conn: sqlite3.Connection, record_id: int, limit: int = 10
) -> list[SearchHit]:
    """Records connected to one record, explained by the entities they share (FR-17)."""
    neighbours = graph.related(conn, record_id, limit)
    hydrated = _hydrate(conn, [neighbour for neighbour, _, _ in neighbours])
    results: list[SearchHit] = []
    for neighbour, shared, weight in neighbours:
        record = hydrated.get(neighbour)
        if record is None:
            continue
        relations = graph.relations_between(conn, record_id, neighbour)
        prefix = f"{relations[0]} · " if relations else ""
        results.append(
            {
                **record,
                "excerpt": f"{prefix}shares entities: {shared}"[:EXCERPT_CHARS],
                "score": round(weight, 6),
                "matched": "graph",
            }
        )
    return results
