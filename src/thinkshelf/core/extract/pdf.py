"""PDF text extraction with pymupdf4llm's markdown chunker (FR-5)."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pymupdf4llm

from thinkshelf.core.models import Section

TITLE_MAX = 120


class _Discard:
    """A write-only sink that throws parser chatter away."""

    def write(self, text: str) -> int:
        return len(text)

    def flush(self) -> None:
        return None


# pymupdf4llm prints parser messages (e.g. the RapidOCR advert) through
# pymupdf.message. Install the discard sink once at import: per-extraction
# set/reset would race between concurrent worker threads. Genuine failures
# still surface as exceptions; only log chatter is silenced.
pymupdf.set_messages(stream=_Discard())


def _title_of(text: str) -> str:
    # toc_items is empty on the layout path; a page that starts with a running
    # header or caption would otherwise become the title, so prefer a markdown
    # heading found anywhere in the chunk.
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in lines:
        if line.startswith("#"):
            return line.lstrip("#").strip()[:TITLE_MAX]
    return (lines[0] if lines else "")[:TITLE_MAX]


def _extract(document: pymupdf.Document) -> list[Section]:
    # page_chunks=True yields one markdown chunk per page with its 1-based page
    # number; image-only pages come back blank and are skipped, so a scanned
    # PDF fails below.
    chunks = pymupdf4llm.to_markdown(document, page_chunks=True)
    sections: list[Section] = []
    for chunk in chunks:
        text = str(chunk["text"]).strip()
        if not text:
            continue
        headings = [
            item
            for item in chunk["toc_items"]
            if isinstance(item, str) and item.strip()
        ]
        title = (headings[-1] if headings else _title_of(text))[:TITLE_MAX]
        sections.append(
            Section(
                ordinal=len(sections) + 1,
                kind="chunk",
                title=title,
                page_no=int(chunk["metadata"]["page_number"]),
                text=text,
            )
        )
    if not sections:
        raise ValueError(
            "no extractable text: this PDF looks scanned; OCR is not enabled"
        )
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
