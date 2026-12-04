"""One text section per PowerPoint slide, with described images (FR-5)."""

from __future__ import annotations

import hashlib
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.exc import PackageNotFoundError

from thinkshelf.core.extract.describe import Describer
from thinkshelf.core.models import Section

TITLE_MAX = 120
# Logos and icons carry no research content; a real diagram is bigger than this.
MIN_IMAGE_PIXELS = 64
MIN_IMAGE_BYTES = 10_000


def _walk(shapes: Iterable[Any]) -> Iterator[Any]:
    """Flatten a shape tree: text and images hidden inside group shapes still count."""
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _walk(shape.shapes)
        else:
            yield shape


def _figure_line(
    shape: Any, describe: Describer, section_text: str
) -> str | None:
    """``[Diagram: …]`` for one picture shape; tiny logos are skipped by the floor.

    Relevance is judged against the slide's own text, so a stock photo that has
    nothing to do with the slide is skipped while a real diagram is kept.
    """
    try:
        image = shape.image
        width, height = image.size
        blob = image.blob
    except (AttributeError, ValueError):  # pictures without an image part
        return None
    if (
        width < MIN_IMAGE_PIXELS
        or height < MIN_IMAGE_PIXELS
        or len(blob) < MIN_IMAGE_BYTES
    ):
        return None
    digest = hashlib.sha256(blob).hexdigest()
    if description := describe(digest, blob, image.content_type, section_text):
        return f"[Diagram: {description}]"
    return None


def extract_pptx(path: Path, describe: Describer | None = None) -> list[Section]:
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
        pictures: list[Any] = []
        for shape in _walk(slide.shapes):
            if title_shape is not None and shape.shape_id == title_shape.shape_id:
                continue
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                pictures.append(shape)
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

        # Figures come second, so the model sees the slide's full text and can
        # judge whether each picture is relevant to it.
        figures: list[str] = []
        section_model = ""
        if describe is not None and pictures:
            section_text = "\n\n".join(
                part for part in (explicit_title, *blocks) if part
            )
            for shape in pictures:
                line = _figure_line(shape, describe, section_text)
                if line is not None:
                    figures.append(line)
            if figures:
                section_model = describe.model

        body = "\n\n".join(blocks + figures)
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
                model=section_model,
            )
        )
    return sections
