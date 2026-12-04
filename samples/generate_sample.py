"""Generate samples/sample-paper.pdf: example material for a fresh ThinkShelf user.

The paper is about ThinkShelf itself, so the sample doubles as a readable
overview and stays free of anyone's real research content. It deliberately
exercises every extraction path: a running header with page numbers, two-column
body text, a bordered table, and one raster figure big enough for the optional
vision role to describe.

Regenerate with: uv run python samples/generate_sample.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pymupdf

OUT = Path(__file__).parent / "sample-paper.pdf"
HEADER = "ThinkShelf · example material"
BODY = 9.5
W, H = 612, 792
X0, X1 = 72, 540
MID0, MID1 = 72, 290
COL0, COL1 = 322, 540
BOTTOM = 740


class Flow:
    """Text down one column, tracking the y cursor between blocks."""

    def __init__(self, page: pymupdf.Page, x0: float, x1: float, y0: float) -> None:
        self.page = page
        self.x0, self.x1 = x0, x1
        self.y = y0

    def _insert(self, text: str, size: float, font: str, gap: float) -> None:
        leftover = self.page.insert_textbox(
            pymupdf.Rect(self.x0, self.y, self.x1, BOTTOM), text,
            fontsize=size, fontname=font,
        )
        assert leftover >= 0, f"text overflowed the page: {text[:60]!r}"
        self.y = BOTTOM - leftover + gap

    def text(self, text: str, size: float = BODY) -> None:
        self._insert(text, size, "helv", 8)

    def heading(self, text: str, size: float = 11) -> None:
        self._insert(text, size, "hebo", 4)

    def gap(self, points: float) -> None:
        self.y += points


def chrome(document: pymupdf.Document, number: int) -> pymupdf.Page:
    page = document.new_page(width=W, height=H)
    page.insert_text((X0, 40), HEADER, fontsize=8, fontname="helv")
    page.insert_text((X0, 762), str(number), fontsize=8, fontname="helv")
    return page


def figure_pixmap() -> bytes:
    """Render the pipeline diagram as a raster image, the way slides embed one."""
    scratch = pymupdf.open()
    page = scratch.new_page(width=470, height=300)
    boxes = [
        ("Sources", 20, 30),
        ("Extract", 20, 120),
        ("Records", 20, 210),
        ("Index\nFTS5 + vectors", 190, 120),
        ("Entity graph\nspaCy relations", 190, 210),
        ("Chat with\ncitations", 360, 120),
    ]
    for label, x, y in boxes:
        rect = pymupdf.Rect(x, y, x + 110, y + 56)
        page.draw_rect(rect, color=(0.2, 0.3, 0.5), width=1.2)
        page.insert_textbox(rect, label, fontsize=10, fontname="hebo", align=1)
    for x0, y0, x1, y1 in (
        (75, 86, 75, 120),      # Sources -> Extract
        (130, 148, 190, 148),   # Extract -> Index
        (130, 238, 190, 238),   # Records -> Entity graph
        (245, 210, 245, 176),   # Entity graph -> Index
        (300, 148, 360, 148),   # Index -> Chat
    ):
        page.draw_line(
            pymupdf.Point(x0, y0), pymupdf.Point(x1, y1),
            color=(0.25, 0.3, 0.45), width=1.2,
        )
    return page.get_pixmap(dpi=150).tobytes("png")


def build() -> None:
    document = pymupdf.open()

    # Page 1: title block, abstract, then two intro columns.
    page = chrome(document, 1)
    full = Flow(page, X0, X1, 56)
    full.heading("ThinkShelf: A Local, Project-Based LLM Workspace for Research Material", 16)
    full.text("The ThinkShelf Project · example material for the ThinkShelf repository", 9)
    full.heading("Abstract")
    full.text(
        "Researchers keep course slides, papers, and personal notes scattered across "
        "folders and file types, so revisiting a claim means skimming PDFs. ThinkShelf "
        "is a local, project-based workspace that extracts source text, indexes it on "
        "disk, and answers project questions with file and page-level citations. "
        "Ingestion runs without any language model; a local LLM is used only for "
        "grounded chat, and an optional vision role describes images that matter. "
        "This sample paper is the example material shipped with the repository."
    )
    full.heading("1  Introduction")
    left = Flow(page, MID0, MID1, full.y)
    right = Flow(page, COL0, COL1, full.y)
    left.text(
        "Reading for research rarely happens in one file. A graduate student revisits "
        "a lecture deck to check how a method was defined, cross-reads a paper, and "
        "keeps personal notes beside both. General-purpose chatbots cannot hold this "
        "context, and pasting unpublished material into a web service is not "
        "acceptable for research data."
    )
    right.text(
        "ThinkShelf keeps every step on the local machine. Projects isolate their "
        "material; a source is classified (paper, slide deck, note, and more) and "
        "indexed once; and questions are answered only from the project's own "
        "evidence, with citations that open the original page in a reader."
    )

    # Page 2: design intro, the raster Figure 1, ingestion.
    page = chrome(document, 2)
    full = Flow(page, X0, X1, 60)
    full.heading("2  System design")
    full.text(
        "ThinkShelf separates a text-first pipeline from the model roles. Importing "
        "a source extracts its structure into sections and records; no model runs "
        "during ingestion, so adding material is fast and deterministic. Two model "
        "roles do the rest: a chat model answers project questions over retrieved "
        "evidence, and an optional vision role describes images that carry research "
        "content, judging each figure against the text of its own section so "
        "decorative pictures are skipped."
    )
    pixmap = figure_pixmap()
    assert len(pixmap) >= 10_000, "the sample figure must pass the vision size floor"
    page.insert_image(pymupdf.Rect(72, 200, 540, 474), stream=pixmap)
    full.y = 480
    full.text(
        "Figure 1: The ThinkShelf pipeline. Sources become records without a model; "
        "the index and graph serve search and cited chat.", 8.5,
    )
    full.heading("2.1  Ingestion")
    full.text(
        "Each file type has an extractor. PDFs become one markdown section per page "
        "with their page number; slide decks keep titles, body text, tables, and "
        "speaker notes per slide; Markdown and text files split at headings. "
        "Re-importing an unchanged source rebuilds nothing."
    )

    # Page 3: retrieval in two columns, Table 1, cited answers.
    page = chrome(document, 3)
    left = Flow(page, MID0, MID1, 60)
    right = Flow(page, COL0, COL1, 60)
    left.heading("2.2  Retrieval")
    left.text(
        "Search fuses two rankings: lexical BM25 over the record text and, when an "
        "embedding model is configured, vector similarity over record embeddings. "
        "Reciprocal-rank fusion combines them, so a record found by both ranks "
        "higher than one found by either alone."
    )
    right.text(
        "The entity graph adds a third channel: records that share a rare entity "
        "with the strongest hits join the result set, which surfaces related "
        "material even when the query words never appear in it."
    )
    heading_y = max(left.y, right.y) + 12
    page.insert_text((X0, heading_y + 12), "Table 1: Index components", fontsize=10, fontname="hebo")
    table = [
        ("Component", "Role"),
        ("record_fts (SQLite FTS5)", "lexical BM25 search over record text"),
        ("vec_record (sqlite-vec)", "vector similarity with an embedding model"),
        ("entity / relationship", "spaCy-parsed assertions and co-occurrence links"),
        ("image_description", "cached vision descriptions keyed by digest"),
    ]
    x0, y0, row_h, col_w = X0, heading_y + 26, 22, 240
    for row, cells in enumerate(table):
        for column, cell in enumerate(cells):
            page.insert_text(
                (x0 + 4 + column * col_w, y0 + row_h * row + 15), cell, fontsize=9
            )
    for row in range(len(table) + 1):
        page.draw_line((x0, y0 + row_h * row), (x0 + 2 * col_w, y0 + row_h * row), width=0.7)
    for column in range(3):
        page.draw_line(
            (x0 + column * col_w, y0), (x0 + column * col_w, y0 + row_h * len(table)),
            width=0.7,
        )
    full = Flow(page, X0, X1, y0 + row_h * len(table) + 24)
    full.heading("3  Answering with citations")
    full.text(
        "A chat question retrieves the project's most relevant records and asks the "
        "model for a JSON answer with a citation list. The system validates the "
        "answer: every citation must come from the retrieved evidence, and every "
        "inline marker must match one. When the material does not support an "
        "answer, ThinkShelf says so instead of inventing a citation."
    )

    # Page 4: limitations, usage, references.
    page = chrome(document, 4)
    full = Flow(page, X0, X1, 60)
    full.heading("4  Limitations")
    full.text(
        "ThinkShelf is a single-user, single-machine tool. It runs no OCR, so "
        "scanned pages stay empty unless a vision model describes them; its answers "
        "are bounded by the quality of the configured local models; and reports "
        "such as project summaries or meeting briefs are designed but not yet "
        "implemented. Extraction can also mis-order unusual layouts, and the "
        "related-material graph is only as good as its lexical entities."
    )
    full.heading("5  Trying it")
    full.text(
        "Add this file to a project (press a in the sources screen), wait for it to "
        "index, then search or chat. Example questions: \"What retrieval methods "
        "does ThinkShelf combine?\", \"How are related records explained?\", and "
        "\"What happens when the evidence is insufficient?\" With a vision model "
        "configured, press R on the source to describe Figure 1."
    )
    full.heading("References")
    full.text(
        "[1] PyMuPDF: a fast PDF library for Python. https://pymupdf.readthedocs.io\n"
        "[2] sqlite-vec: vector search for SQLite. https://github.com/asg017/sqlite-vec\n"
        "[3] spaCy: industrial-strength natural language processing. https://spacy.io\n"
        "[4] Textual: build text user interfaces in Python. https://textual.textualize.io\n"
        "[5] FastAPI: a modern web framework for building APIs. https://fastapi.tiangolo.com",
        9,
    )

    document.save(OUT, deflate=True, garbage=4, clean=True)
    document.close()


def self_check() -> None:
    sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
    from thinkshelf.core.extract.pdf import extract_pdf

    sections = extract_pdf(OUT)
    pages = sorted({section.page_no for section in sections})
    assert pages == [1, 2, 3, 4], f"unexpected pages: {pages}"
    with pymupdf.open(OUT) as document:
        figures = sum(len(page.get_images()) for page in document)
    assert figures == 1, f"expected one embedded figure, found {figures}"
    print(f"wrote {OUT}: {len(sections)} sections on pages {pages}")


if __name__ == "__main__":
    build()
    self_check()
