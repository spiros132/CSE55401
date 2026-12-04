"""Extraction fixtures and checks (FR-5)."""

import pymupdf
import pytest
from docx import Document
from pptx import Presentation
from pptx.util import Inches

from thinkshelf.core.extract import extract
from thinkshelf.core.extract.describe import Describer
from thinkshelf.core.extract.pdf import extract_pdf
from thinkshelf.core.llm import LLMError
from thinkshelf.core.vision import UnimportantImage


def make_pdf(path, pages: list[str]) -> str:
    document = pymupdf.open()
    for body in pages:
        page = document.new_page()
        page.insert_text((72, 72), body)
    document.save(path)
    document.close()
    return str(path)


def test_pdf_sections_carry_page_numbers_and_text(tmp_path):
    make_pdf(
        tmp_path / "two.pdf", ["Introduction to sparse attention", "Results and limits"]
    )

    sections = extract_pdf(tmp_path / "two.pdf")

    assert [section.page_no for section in sections] == [1, 2]
    assert sections[0].title == "Introduction to sparse attention"
    assert all(section.has_text for section in sections)
    assert "Results" in sections[1].text


def test_empty_page_yields_no_section(tmp_path):
    make_pdf(tmp_path / "sparse.pdf", ["", "only this page has text"])

    sections = extract_pdf(tmp_path / "sparse.pdf")

    assert [section.page_no for section in sections] == [2]
    assert all(section.has_text for section in sections)


def test_headings_stay_on_their_page_as_markdown(tmp_path):
    path = tmp_path / "headings.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "3 Method", fontsize=18)
    page.insert_text((72, 110), "We build a graph over concepts.", fontsize=11)
    page.insert_text((72, 160), "3.1 Baseline", fontsize=14)
    page.insert_text(
        (72, 200), "The baseline uses BM25 and dense retrieval.", fontsize=11
    )
    document.save(path)
    document.close()

    sections = extract_pdf(path)

    # pymupdf4llm yields one markdown chunk per page; headings stay inside the chunk.
    assert [section.ordinal for section in sections] == [1]
    assert [section.page_no for section in sections] == [1]
    assert sections[0].title == "3 Method"
    assert "# 3 Method" in sections[0].text
    assert "BM25" in sections[0].text


def test_pdf_title_prefers_a_heading_over_a_running_header(tmp_path):
    path = tmp_path / "header.pdf"
    document = pymupdf.open()
    page = document.new_page()
    # A running header stays on the first page (suppression needs repetition),
    # so the title must come from the heading further down, not the first line.
    page.insert_text((72, 50), "Proceedings of the ML Conference 2026", fontsize=8)
    page.insert_text((72, 100), "3 Method", fontsize=18)
    page.insert_text((72, 150), "We build a graph over concepts.", fontsize=11)
    document.save(path)
    document.close()

    sections = extract_pdf(path)

    assert sections[0].title == "3 Method"


def test_table_is_kept_whole_as_markdown(tmp_path):
    path = tmp_path / "table.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Table 1", fontsize=18)
    shape = page.new_shape()
    for row in range(4):
        shape.draw_line((72, 110 + row * 20), (300, 110 + row * 20))
    for column in range(3):
        shape.draw_line((72 + column * 110, 110), (72 + column * 110, 170))
    shape.finish(color=(0, 0, 0))
    shape.commit()
    for row, cells in enumerate(
        [["Model", "NDCG"], ["BM25", "0.31"], ["Graph", "0.43"]]
    ):
        for column, cell in enumerate(cells):
            page.insert_text((78 + column * 110, 126 + row * 20), cell, fontsize=11)
    document.save(path)
    document.close()

    sections = extract_pdf(path)

    assert len(sections) == 1
    assert "|BM25|0.31|" in sections[0].text
    assert sections[0].page_no == 1


def test_scanned_pdf_raises_readable_error(tmp_path):
    path = tmp_path / "scan.pdf"
    document = pymupdf.open()
    page = document.new_page()
    image = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 64, 64), 0)
    image.set_rect(image.irect, (200, 30, 30))
    page.insert_image(pymupdf.Rect(100, 100, 300, 300), pixmap=image)
    document.save(path)
    document.close()

    with pytest.raises(ValueError, match="no extractable text"):
        extract_pdf(path)


def test_corrupt_pdf_raises_readable_error(tmp_path):
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"%PDF-1.7 not really")

    with pytest.raises(ValueError, match="not a readable PDF"):
        extract_pdf(path)


def test_markdown_and_text_files_keep_their_text(tmp_path):
    markdown = tmp_path / "notes.md"
    markdown.write_text("# Graph retrieval\n\nConcept links improve recall.")
    text = tmp_path / "notes.txt"
    text.write_text("Plain research notes.")

    markdown_section = extract(markdown)[0]
    text_section = extract(text)[0]

    assert markdown_section.title == "Graph retrieval"
    assert markdown_section.kind == "markdown"
    assert "Concept links" in markdown_section.text
    assert text_section.title == "Plain research notes."
    assert text_section.kind == "text"


def test_docx_preserves_paragraphs_and_tables(tmp_path):
    path = tmp_path / "notes.docx"
    document = Document()
    document.add_heading("Research notes", level=1)
    document.add_paragraph("Evidence from the paper.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Method"
    table.cell(0, 1).text = "Recall"
    document.save(path)

    sections = extract(path)

    assert len(sections) == 1
    assert sections[0].title == "Research notes"
    assert "Evidence from the paper." in sections[0].text
    assert "Method | Recall" in sections[0].text


def test_pptx_extracts_slide_text_notes_and_image_only_reference(tmp_path):
    path = tmp_path / "slides.pptx"
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Attention"
    slide.placeholders[1].text = "Heads encode useful features."
    slide.notes_slide.notes_text_frame.text = "Compare the ablation results."
    presentation.slides.add_slide(presentation.slide_layouts[6])
    presentation.save(path)

    sections = extract(path)

    assert [section.page_no for section in sections] == [1, 2]
    assert sections[0].title == "Attention"
    assert "Heads encode useful features." in sections[0].text
    assert "Compare the ablation results." in sections[0].text
    assert sections[1].has_text is False
    assert sections[1].image_path == str(path)


def test_pptx_extracts_text_inside_group_shapes(tmp_path):
    path = tmp_path / "grouped.pptx"
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "Diagram"
    group = slide.shapes.add_group_shape()
    first = group.shapes.add_textbox(Inches(1), Inches(2), Inches(3), Inches(1))
    first.text_frame.text = "Query tokens select top-k keys"
    second = group.shapes.add_textbox(Inches(1), Inches(4), Inches(3), Inches(1))
    second.text_frame.text = "Kernel fuses softmax with matmul"
    presentation.save(path)

    sections = extract(path)

    assert sections[0].title == "Diagram"
    assert "Query tokens select top-k keys" in sections[0].text
    assert "Kernel fuses softmax with matmul" in sections[0].text


def test_describer_reports_progress_and_keeps_the_first_error():
    calls: list[int] = []

    def failing(digest: str, image: bytes, mime: str, section_text: str) -> str:
        raise LLMError("model unreachable")

    describer = Describer(model="stub-vision", call=failing, report=calls.append)

    assert describer("a" * 64, b"image", "image/png", "some text") == ""
    assert describer("b" * 64, b"image", "image/png", "some text") == ""
    assert describer.failures == 2
    assert describer.first_error == "model unreachable"
    assert calls == [1, 2]


def test_describer_reuses_cached_and_skipped_images():
    attempts: list[str] = []

    def describe(digest: str, image: bytes, mime: str, section_text: str) -> str:
        attempts.append(digest[:4])
        if digest.startswith("skip"):
            raise UnimportantImage
        return "A factual description long enough to be accepted."

    describer = Describer(model="stub-vision", call=describe)

    assert describer("skip" + "0" * 60, b"i", "image/png", "text") == ""
    assert describer("skip" + "0" * 60, b"i", "image/png", "text") == ""
    # A skip is not cached: relevance depends on the section text.
    assert attempts.count("skip") == 2
    assert describer.failures == 0

    assert describer("keep" + "0" * 60, b"i", "image/png", "text").startswith("A factual")
    assert describer("keep" + "0" * 60, b"i", "image/png", "text").startswith("A factual")
    assert attempts.count("keep") == 1  # descriptions are cached by digest


def test_unsupported_suffix_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="unsupported file type"):
        extract(tmp_path / "notes.xyz")
