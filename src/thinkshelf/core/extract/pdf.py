"""PDF text extraction with PyMuPDF's layout-aware chunker (FR-5)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Protocol, cast

import pymupdf

from thinkshelf.core.models import Section

TITLE_MAX = 120
# A chunk that is nothing but an image placeholder has no text to summarise (FR-7).
PLACEHOLDER = ["figure"]


class _Meta(Protocol):
    types: list[str]
    section_path: list[str]
    page_start: int
    page_end: int
    element_ids: list[str]


class _Chunk(Protocol):
    text: str
    metadata: _Meta


class _Element(Protocol):
    page: int
    text: str


class _Chunked(Protocol):
    def __iter__(self) -> Iterator[_Chunk]: ...

    def get(self, element_id: str) -> _Element: ...


class _Document(Protocol):
    def to_chunks(self, *, header_footer_mode: str, min_tokens: int) -> _Chunked: ...


def _title_of(text: str) -> str:
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return first_line.lstrip("#").strip()[:TITLE_MAX]


def _page_texts(chunk: _Chunk, chunked: _Chunked) -> list[tuple[int, str]]:
    """One section per page, even when the chunker packed two short pages together."""
    meta = chunk.metadata
    if meta.page_start == meta.page_end:
        return [(meta.page_start, chunk.text.strip())]
    per_page: dict[int, list[str]] = {}
    for element_id in meta.element_ids:
        element = chunked.get(element_id)
        per_page.setdefault(element.page, []).append(element.text)
    return [(page, "\n\n".join(texts).strip()) for page, texts in sorted(per_page.items())]


def _extract(document: pymupdf.Document) -> list[Section]:
    # "auto" drops running headers by repetition alone; "exclude" would also drop a
    # title slide's only line, which is real content here. min_tokens=0 keeps a heading
    # with its body while still letting every page stand on its own.
    # pymupdf ships no types for the chunker; the protocols above are its shape.
    chunked = cast(_Document, document).to_chunks(header_footer_mode="auto", min_tokens=0)
    sections: list[Section] = []
    for chunk in chunked:
        if chunk.metadata.types == PLACEHOLDER:
            continue
        kind = "table" if "table" in chunk.metadata.types else "chunk"
        path = chunk.metadata.section_path
        for page_no, text in _page_texts(chunk, chunked):
            if not text:
                continue
            sections.append(
                Section(
                    ordinal=len(sections) + 1,
                    kind=kind,
                    title=(path[-1] if path else _title_of(text))[:TITLE_MAX],
                    page_no=page_no,
                    text=text,
                )
            )
    if not sections:
        raise ValueError("no extractable text: this PDF looks scanned; OCR is not enabled")
    return sections


def extract_pdf(path: Path) -> list[Section]:
    try:
        document = pymupdf.open(path)
    except pymupdf.FileDataError as exc:
        raise ValueError(f"not a readable PDF: {exc}") from exc

    try:
        if document.needs_pass:
            raise ValueError("PDF is password protected")
        if document.page_count == 0:
            raise ValueError("PDF has no pages")
        return _extract(document)
    finally:
        document.close()
