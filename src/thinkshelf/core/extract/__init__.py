"""Text extraction dispatch. Bump EXTRACTOR_VERSION when output shape changes."""

from __future__ import annotations

from pathlib import Path

from thinkshelf.core.extract.describe import Describer
from thinkshelf.core.extract.docx import extract_docx
from thinkshelf.core.extract.pdf import extract_pdf
from thinkshelf.core.extract.pptx import extract_pptx
from thinkshelf.core.extract.text import extract_text
from thinkshelf.core.models import Section

EXTRACTOR_VERSION = "7"

SUPPORTED_SUFFIXES = frozenset({".docx", ".md", ".markdown", ".pdf", ".pptx", ".txt"})

__all__ = ["EXTRACTOR_VERSION", "SUPPORTED_SUFFIXES", "Describer", "extract"]

_EXTRACTORS = {
    ".docx": extract_docx,
    ".md": extract_text,
    ".markdown": extract_text,
    ".pdf": extract_pdf,
    ".pptx": extract_pptx,
    ".txt": extract_text,
}


def extract(path: Path, describe: Describer | None = None) -> list[Section]:
    """Return the structural sections of one file, in reading order."""
    try:
        extractor = _EXTRACTORS[path.suffix.lower()]
    except KeyError:
        raise ValueError(
            f"unsupported file type: {path.suffix or 'no extension'}"
        ) from None
    if extractor is extract_pdf:
        return extract_pdf(path, describe=describe)
    if extractor is extract_pptx:
        return extract_pptx(path, describe=describe)
    return extractor(path)
