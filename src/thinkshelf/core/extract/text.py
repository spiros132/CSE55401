"""UTF-8 Markdown or text files: one section per heading or bounded group of paragraphs."""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from pathlib import Path

from thinkshelf.core.models import Section

TITLE_MAX = 120
# About one PDF page: the summariser sees the whole section and the embedding most of it.
MAX_CHARS = 4000
_HEADING = re.compile(r"#{1,6}\s")


def title_of(text: str) -> str:
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return first_line.lstrip("#").strip()[:TITLE_MAX]


def _pieces(block: str, max_chars: int) -> Iterator[str]:
    """Cut an oversized block at line boundaries so no section grows without bound."""
    while len(block) > max_chars:
        cut = block.rfind("\n", 0, max_chars)
        if cut <= 0:
            cut = max_chars
        yield block[:cut]
        block = block[cut:].lstrip("\n")
    if block:
        yield block


def split_blocks(
    blocks: Sequence[tuple[str, bool]], max_chars: int = MAX_CHARS
) -> list[str]:
    """Group (text, is_heading) blocks into sections of at most max_chars; a heading starts one."""
    merged: list[tuple[str, bool]] = []
    for block, is_heading in blocks:
        # Keep a heading with the text under it, so it never becomes a section on its own.
        if merged and merged[-1][1]:
            merged[-1] = (f"{merged[-1][0]}\n\n{block}", True)
        else:
            merged.append((block, is_heading))

    sections: list[str] = []
    current: list[str] = []
    size = 0
    for block, is_heading in merged:
        for piece in _pieces(block, max_chars):
            if current and (is_heading or size + len(piece) + 2 > max_chars):
                sections.append("\n\n".join(current))
                current.clear()
                size = 0
            current.append(piece)
            size += len(piece) + 2
    if current:
        sections.append("\n\n".join(current))
    return sections


def extract_text(path: Path) -> list[Section]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"not a UTF-8 text file: {exc}") from exc
    paragraphs = [part.strip() for part in re.split(r"\n{2,}", text)]
    kind = "markdown" if path.suffix.lower() in {".md", ".markdown"} else "text"
    return [
        Section(ordinal=number, kind=kind, title=title_of(section), text=section)
        for number, section in enumerate(
            split_blocks(
                [(part, bool(_HEADING.match(part))) for part in paragraphs if part]
            ),
            start=1,
        )
    ]
