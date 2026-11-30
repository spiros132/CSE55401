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


def test_empty_page_is_flagged_without_text(tmp_path):
    make_pdf(tmp_path / "sparse.pdf", ["", "only this page has text"])

    sections = extract_pdf(tmp_path / "sparse.pdf")

    assert sections[0].has_text is False
    assert sections[0].text == ""
    assert sections[1].has_text is True


def test_corrupt_pdf_raises_readable_error(tmp_path):
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"%PDF-1.7 not really")

    with pytest.raises(ValueError, match="not a readable PDF"):
        extract_pdf(path)


def test_unsupported_suffix_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="unsupported file type"):
        extract(tmp_path / "notes.xyz")
