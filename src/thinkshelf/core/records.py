"""Sections -> LLM-ready records, with schema validation and one repair retry (FR-6, FR-20, FR-22)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from thinkshelf.core.db import transaction
from thinkshelf.core.llm import LLMError, ModelClient

PROMPT_VERSION = "1"
BATCH_SIZE = 8
MAX_SECTION_CHARS = 8000

SYSTEM_PROMPT = """\
You summarise sections of academic material so they can be found later by search.
Reply with JSON only, no prose, in exactly this shape:
{"records": [{"ordinal": <int>, "summary": <string>, "keywords": [<string>]}]}

Rules:
- One record per section, using the ordinal given for that section.
- summary: at most two sentences, faithful to the section, no speculation or advice.
- keywords: 1 to 5 lower-case concepts actually present in the section.
- Never invent content that is not in the section.
"""


class RecordDraft(BaseModel):
    ordinal: int
    summary: str = Field(max_length=800)
    keywords: list[str] = Field(default_factory=list, max_length=8)


class RecordBatch(BaseModel):
    records: list[RecordDraft]


@dataclass(slots=True)
class SectionText:
    section_id: int
    ordinal: int
    page_no: int | None
    title: str
    text: str


def load_sections(conn: sqlite3.Connection, source_id: str) -> list[SectionText]:
    """Only sections with extractable text can become records (FR-7 handles the rest)."""
    return [
        SectionText(
            section_id=row["id"],
            ordinal=row["ordinal"],
            page_no=row["page_no"],
            title=row["title"],
            text=row["text"],
        )
        for row in conn.execute(
            "SELECT id, ordinal, page_no, title, text FROM section "
            "WHERE source_id = ? AND has_text = 1 ORDER BY ordinal",
            (source_id,),
        )
    ]


def _render(sections: list[SectionText]) -> str:
    blocks = []
    for section in sections:
        location = f"page {section.page_no}" if section.page_no is not None else "section"
        body = section.text[:MAX_SECTION_CHARS]
        blocks.append(f"[ordinal={section.ordinal}] ({location})\n{body}")
    return "\n\n".join(blocks)


def _drafts(payload: dict[str, Any]) -> RecordBatch:
    return RecordBatch.model_validate(payload)


def describe_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()[:3]
        )
        return problems
    return str(exc)[:300]


def transform_batch(client: ModelClient, sections: list[SectionText]) -> dict[int, RecordDraft]:
    """Ask the small model once, repair once, then give up on this batch."""
    user = _render(sections)
    try:
        return _accept(client.chat_json(SYSTEM_PROMPT, user), sections)
    except (LLMError, ValidationError) as first:
        repair = (
            f"{user}\n\nYour previous reply was rejected: {describe_error(first)}\n"
            "Reply with corrected JSON only."
        )
        try:
            return _accept(client.chat_json(SYSTEM_PROMPT, repair), sections)
        except (LLMError, ValidationError) as second:
            raise LLMError(f"batch rejected twice: {describe_error(second)}") from second


def _accept(payload: dict[str, Any], sections: list[SectionText]) -> dict[int, RecordDraft]:
    batch = _drafts(payload)
    allowed = {section.ordinal for section in sections}
    accepted: dict[int, RecordDraft] = {}
    for draft in batch.records:
        if draft.ordinal in allowed:
            accepted.setdefault(draft.ordinal, draft)
    return accepted


def build_records(
    conn: sqlite3.Connection, client: ModelClient, source_id: str
) -> tuple[list[dict[str, Any]], list[int]]:
    """Return records for every summarised section, plus the ordinals that never validated."""
    sections = load_sections(conn, source_id)
    records: list[dict[str, Any]] = []
    rejected: list[int] = []

    for start in range(0, len(sections), BATCH_SIZE):
        batch = sections[start : start + BATCH_SIZE]
        try:
            drafts = transform_batch(client, batch)
        except LLMError:
            # Network or schema trouble: keep the rest of the source usable and report it.
            rejected.extend(section.ordinal for section in batch)
            continue

        for section in batch:
            draft = drafts.get(section.ordinal)
            if draft is None:
                rejected.append(section.ordinal)
                continue
            records.append(
                {
                    "section_id": section.section_id,
                    "ordinal": section.ordinal,
                    "text": section.text,
                    "summary": draft.summary.strip(),
                    "keywords": [word.strip().lower() for word in draft.keywords if word.strip()],
                    "model": client.role.model,
                    "prompt_version": PROMPT_VERSION,
                }
            )
    return records, rejected


def delete_records(conn: sqlite3.Connection, source_id: str) -> None:
    """Remove records and their lexical rows; vectors are cleared by embed.delete_vectors."""
    ids = [
        row["id"] for row in conn.execute("SELECT id FROM record WHERE source_id = ?", (source_id,))
    ]
    with transaction(conn):
        for record_id in ids:
            conn.execute("DELETE FROM record_fts WHERE rowid = ?", (record_id,))
        conn.execute("DELETE FROM record WHERE source_id = ?", (source_id,))


def store_records(
    conn: sqlite3.Connection, source_id: str, records: list[dict[str, Any]]
) -> list[int]:
    with transaction(conn):
        for record in records:
            cursor = conn.execute(
                "INSERT INTO record (source_id, section_id, ordinal, text, summary, keywords, "
                "model, prompt_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    source_id,
                    record["section_id"],
                    record["ordinal"],
                    record["text"],
                    record["summary"],
                    json.dumps(record["keywords"]),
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
        row["id"] for row in conn.execute("SELECT id FROM record WHERE source_id = ?", (source_id,))
    ]
