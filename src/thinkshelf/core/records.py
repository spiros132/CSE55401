"""Sections -> records: faithful text plus a plain-code summary (FR-6, FR-25).

No model is involved: the section text is kept as extracted and the summary is a
shortened copy, so adding a source needs no LLM and nothing to validate (FR-22
applies only to model output).
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from thinkshelf.core.db import transaction

SUMMARY_CHARS = 240

_WHITESPACE = re.compile(r"\s+")


@dataclass(slots=True)
class SectionText:
    section_id: int
    ordinal: int
    page_no: int | None
    title: str
    text: str
    model: str


def load_sections(conn: sqlite3.Connection, source_id: str) -> list[SectionText]:
    """Only sections with extractable text can become records (FR-7 handles the rest)."""
    return [
        SectionText(
            section_id=row["id"],
            ordinal=row["ordinal"],
            page_no=row["page_no"],
            title=row["title"],
            text=row["text"],
            model=row["model"],
        )
        for row in conn.execute(
            "SELECT id, ordinal, page_no, title, text, model FROM section "
            "WHERE source_id = ? AND has_text = 1 ORDER BY ordinal",
            (source_id,),
        )
    ]


def summarize(text: str) -> str:
    """The section's opening, collapsed: what FTS, excerpts and embeddings lean on."""
    return _WHITESPACE.sub(" ", text).strip()[:SUMMARY_CHARS]


def build_records(
    conn: sqlite3.Connection, source_id: str
) -> list[dict[str, str | int]]:
    """One record per text section: the text as extracted, a shortened summary, no model."""
    return [
        {
            "section_id": section.section_id,
            "ordinal": section.ordinal,
            "text": section.text,
            "summary": summarize(section.text),
            # The section's model provenance carries over: a vision description
            # inside the text is the one model-made part of the record (FR-21).
            "model": section.model,
            "prompt_version": "",
        }
        for section in load_sections(conn, source_id)
    ]


def delete_records(conn: sqlite3.Connection, source_id: str) -> None:
    """Remove records and their lexical rows; vectors are cleared by embed.delete_vectors."""
    ids = [
        row["id"]
        for row in conn.execute(
            "SELECT id FROM record WHERE source_id = ?", (source_id,)
        )
    ]
    with transaction(conn):
        for record_id in ids:
            conn.execute("DELETE FROM record_fts WHERE rowid = ?", (record_id,))
        conn.execute("DELETE FROM record WHERE source_id = ?", (source_id,))


def store_records(
    conn: sqlite3.Connection, source_id: str, records: list[dict[str, str | int]]
) -> list[int]:
    with transaction(conn):
        for record in records:
            cursor = conn.execute(
                "INSERT INTO record (source_id, section_id, ordinal, text, summary, "
                "model, prompt_version) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    source_id,
                    record["section_id"],
                    record["ordinal"],
                    record["text"],
                    record["summary"],
                    record["model"],
                    record["prompt_version"],
                ),
            )
            assert cursor.lastrowid is not None
            conn.execute(
                "INSERT INTO record_fts (rowid, text, summary) VALUES (?, ?, ?)",
                (cursor.lastrowid, record["text"], record["summary"]),
            )
    return [
        row["id"]
        for row in conn.execute(
            "SELECT id FROM record WHERE source_id = ?", (source_id,)
        )
    ]
