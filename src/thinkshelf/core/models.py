"""Core values shared across extraction and storage."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from thinkshelf.wire import SourceType, Status

# FR-2 classification
SOURCE_TYPES: tuple[SourceType, ...] = (
    "paper",
    "slide_deck",
    "personal_note",
    "meeting_note",
    "conference_note",
    "experiment_log",
    "course_material",
    "other",
)

# FR-9
STATUSES: tuple[Status, ...] = (
    "pending",
    "processing",
    "indexed",
    "partial",
    "failed",
    "missing",
)


@dataclass(slots=True)
class Section:
    """One page, slide, or heading block of a source (FR-5)."""

    ordinal: int
    kind: str
    text: str
    title: str = ""
    page_no: int | None = None
    has_text: bool = True
    image_path: str | None = None
    # Which model produced model-made content inside the text, '' when none did (FR-21).
    model: str = ""


def utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
