"""Extraction fixtures and checks (FR-5)."""

import pymupdf
import pytest

from thinkshelf.core.extract import extract
from thinkshelf.core.extract.pdf import extract_pdf


def make_pdf(path, pages: list[str]) -> str:
    document = pymupdf.open()
    for body in pages:
        page = document.new_page()
        page.insert_text((72, 72), body)
    document.save(path)
    document.close()
    return str(path)


def test_pdf_sections_carry_page_numbers_and_text(tmp_path):
    make_pdf(tmp_path / "two.pdf", ["Introduction to sparse attention", "Results and limits"])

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


def test_headings_split_one_page_into_sections(tmp_path):
    path = tmp_path / "headings.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "3 Method", fontsize=18)
    page.insert_text((72, 110), "We build a graph over concepts.", fontsize=11)
    page.insert_text((72, 160), "3.1 Baseline", fontsize=14)
    page.insert_text((72, 200), "The baseline uses BM25 and dense retrieval.", fontsize=11)
    document.save(path)
    document.close()

    sections = extract_pdf(path)

    assert [section.ordinal for section in sections] == [1, 2]
    assert [section.page_no for section in sections] == [1, 1]
    assert [section.title for section in sections] == ["3 Method", "3.1 Baseline"]
    assert "BM25" in sections[1].text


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
    for row, cells in enumerate([["Model", "NDCG"], ["BM25", "0.31"], ["Graph", "0.43"]]):
        for column, cell in enumerate(cells):
            page.insert_text((78 + column * 110, 126 + row * 20), cell, fontsize=11)
    document.save(path)
    document.close()

    sections = extract_pdf(path)

    tables = [section for section in sections if section.kind == "table"]
    assert len(tables) == 1
    assert "|BM25|0.31|" in tables[0].text
    assert tables[0].page_no == 1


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


def test_unsupported_suffix_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="unsupported file type"):
        extract(tmp_path / "notes.xyz")
