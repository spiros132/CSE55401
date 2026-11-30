"""PDF text extraction with PyMuPDF."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from thinkshelf.core.models import Section

TITLE_MAX = 120


def _title_of(text: str) -> str:
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return first_line[:TITLE_MAX]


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

        sections = []
        for number in range(1, document.page_count + 1):
            text = document.load_page(number - 1).get_text("text").strip()
            sections.append(
                Section(
                    ordinal=number,
                    kind="page",
                    page_no=number,
                    title=_title_of(text),
                    text=text,
                    has_text=bool(text),
                )
            )
        return sections
    finally:
        document.close()
