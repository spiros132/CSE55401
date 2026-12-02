"""Text extraction dispatch. Bump EXTRACTOR_VERSION when output shape changes."""

from __future__ import annotations

from pathlib import Path

from thinkshelf.core.extract.pdf import extract_pdf
from thinkshelf.core.models import Section

EXTRACTOR_VERSION = "2"

SUPPORTED_SUFFIXES = frozenset({".pdf"})

_EXTRACTORS = {".pdf": extract_pdf}


def extract(path: Path) -> list[Section]:
    """Return the structural sections of one file, in reading order."""
    try:
        extractor = _EXTRACTORS[path.suffix.lower()]
    except KeyError:
        raise ValueError(f"unsupported file type: {path.suffix or 'no extension'}") from None
    return extractor(path)
