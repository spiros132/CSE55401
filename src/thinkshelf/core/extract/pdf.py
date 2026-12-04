"""PDF text extraction with pymupdf4llm's markdown chunker (FR-5)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf
import pymupdf4llm

from thinkshelf.core.extract.describe import Describer
from thinkshelf.core.models import Section

TITLE_MAX = 120
# Logos and icons carry no research content; a real figure is bigger than this.
MIN_IMAGE_PIXELS = 64
MIN_IMAGE_BYTES = 10_000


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
            return line.lstrip("#").strip().strip("*").strip()[:TITLE_MAX]
    return (lines[0] if lines else "")[:TITLE_MAX]


def _figure_lines(
    document: pymupdf.Document,
    page_number: int,
    describe: Describer,
    section_text: str,
) -> list[str]:
    """``[Figure: …]`` lines for the page's raster images; duplicates describe once.

    Vector figures are left as they are: their labels are already text in the
    page markdown, so a reading model can reconstruct the figure from them.
    Relevance is judged against the page text, so captions count in its favour.
    """
    lines: list[str] = []
    try:
        images = document[page_number].get_images(full=True)
    except Exception:  # a page pymupdf cannot walk must not kill the extraction
        return lines
    for xref, *_ in images:
        try:
            image = document.extract_image(xref)
        except Exception:
            continue
        if (
            int(image.get("width", 0)) < MIN_IMAGE_PIXELS
            or int(image.get("height", 0)) < MIN_IMAGE_PIXELS
            or len(image["image"]) < MIN_IMAGE_BYTES
        ):
            continue
        digest = hashlib.sha256(image["image"]).hexdigest()
        if description := describe(
            digest, image["image"], f"image/{image['ext']}", section_text
        ):
            lines.append(f"[Figure: {description}]")
    return lines


def _extract(
    document: pymupdf.Document, describe: Describer | None = None
) -> list[Section]:
    # page_chunks=True yields one markdown chunk per page with its 1-based page
    # number; a scanned page with no extractable text comes back blank and only
    # fails below when it has no describable images either.
    chunks = pymupdf4llm.to_markdown(document, page_chunks=True)
    sections: list[Section] = []
    for chunk in chunks:
        page_number = int(chunk["metadata"]["page_number"])
        text = str(chunk["text"]).strip()
        figures: list[str] = []
        section_model = ""
        if describe is not None:
            figures = _figure_lines(
                document, page_number - 1, describe, text
            )
            if figures:
                section_model = describe.model
        if not text and not figures:
            continue
        full = "\n\n".join(part for part in (text, *figures) if part)
        headings = [
            item
            for item in chunk["toc_items"]
            if isinstance(item, str) and item.strip()
        ]
        title = (headings[-1] if headings else _title_of(full))[:TITLE_MAX]
        sections.append(
            Section(
                ordinal=len(sections) + 1,
                kind="chunk",
                title=title,
                page_no=page_number,
                text=full,
                model=section_model,
            )
        )
    if not sections:
        raise ValueError(
            "no extractable text: this PDF looks scanned; enable a vision model or OCR"
        )
    return sections


def extract_pdf(
    path: Path, describe: Describer | None = None
) -> list[Section]:
    try:
        document = pymupdf.open(path)
    except pymupdf.FileDataError as exc:
        raise ValueError(f"not a readable PDF: {exc}") from exc

    try:
        if document.needs_pass:
            raise ValueError("PDF is password protected")
        if document.page_count == 0:
            raise ValueError("PDF has no pages")
        return _extract(document, describe)
    finally:
        document.close()
