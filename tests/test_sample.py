"""The committed sample paper stays compatible with the extractor (FR-5)."""

from pathlib import Path

import pymupdf

from thinkshelf.core.extract.pdf import extract_pdf

SAMPLE = Path(__file__).parents[1] / "samples" / "sample-paper.pdf"


def test_the_sample_paper_extracts_cleanly():
    sections = extract_pdf(SAMPLE)

    assert [section.page_no for section in sections] == [1, 2, 3, 4]
    assert sections[0].title.startswith("ThinkShelf")
    # The bordered table survives as markdown rows on the retrieval page.
    retrieval = sections[2].text
    assert "|record_fts (SQLite FTS5)|lexical BM25 search over record text|" in retrieval
    # One raster figure, big enough for the optional vision role to describe.
    with pymupdf.open(SAMPLE) as document:
        figures = [image for page in document for image in page.get_images()]
    assert len(figures) == 1
