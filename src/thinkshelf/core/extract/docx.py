"""Text extraction from DOCX paragraphs and tables, one section per heading."""

from __future__ import annotations

import zipfile
from pathlib import Path

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.text.paragraph import Paragraph

from thinkshelf.core.extract.text import split_blocks, title_of
from thinkshelf.core.models import Section


def extract_docx(path: Path) -> list[Section]:
    try:
        document = Document(str(path))
        blocks: list[tuple[str, bool]] = []
        for block in document.iter_inner_content():
            if isinstance(block, Paragraph):
                if block.text.strip():
                    name = block.style.name if block.style is not None else ""
                    heading = name.startswith("Heading") or name == "Title"
                    blocks.append((block.text.strip(), heading))
            else:
                for row in block.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    if any(cells):
                        blocks.append((" | ".join(cells), False))
    except (PackageNotFoundError, OSError, ValueError, zipfile.BadZipFile) as exc:
        raise ValueError(f"not a readable DOCX file: {exc}") from exc

    return [
        Section(ordinal=number, kind="document", title=title_of(section), text=section)
        for number, section in enumerate(split_blocks(blocks), start=1)
    ]
