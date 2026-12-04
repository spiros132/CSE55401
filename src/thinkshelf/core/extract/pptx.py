"""One text section per PowerPoint slide, retaining a file reference for image-only slides."""

from __future__ import annotations

import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.exc import PackageNotFoundError

from thinkshelf.core.models import Section

TITLE_MAX = 120


def _walk(shapes: Iterable[Any]) -> Iterator[Any]:
    """Flatten a shape tree: text hidden inside group shapes still counts."""
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _walk(shape.shapes)
        else:
            yield shape


def extract_pptx(path: Path) -> list[Section]:
    try:
        presentation = Presentation(str(path))
    except (PackageNotFoundError, OSError, ValueError, zipfile.BadZipFile) as exc:
        raise ValueError(f"not a readable PowerPoint file: {exc}") from exc
    if not presentation.slides:
        raise ValueError("PowerPoint file has no slides")

    sections: list[Section] = []
    for number, slide in enumerate(presentation.slides, start=1):
        title_shape = slide.shapes.title
        explicit_title = title_shape.text.strip() if title_shape is not None else ""
        blocks: list[str] = []
        for shape in _walk(slide.shapes):
            if title_shape is not None and shape.shape_id == title_shape.shape_id:
                continue
            if shape.has_table:
                for row in shape.table.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    if any(cells):
                        blocks.append(" | ".join(cells))
            elif shape.has_text_frame and shape.text.strip():
                blocks.append(shape.text.strip())

        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                blocks.append(f"Speaker notes:\n{notes}")
        body = "\n\n".join(blocks)
        title = explicit_title or next(
            (line for line in body.splitlines() if line.strip()), f"Slide {number}"
        )
        text = "\n\n".join(part for part in (explicit_title, body) if part)
        sections.append(
            Section(
                ordinal=number,
                kind="slide",
                title=title[:TITLE_MAX],
                page_no=number,
                text=text,
                has_text=bool(text.strip()),
                image_path=None if text.strip() else str(path),
            )
        )
    return sections
