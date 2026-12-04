"""Vision descriptions for source images (FR-22, FR-21).

One call per image through the optional ``vision`` role. The answer is a
validated JSON object; anything else raises and the caller degrades to leaving
the section textless. Images are downscaled first, so a local vision model
never sees an oversized request.
"""

from __future__ import annotations

import pymupdf
from pydantic import BaseModel, Field

from thinkshelf.core.llm import LLMError, ModelClient

VISION_PROMPT = """\
Describe this image from a research source, for a local search index.
Name the kind of image (diagram, chart, photograph, table, slide), its title or
labels when legible, and what it shows, in two or three factual sentences.
Never speculate beyond what is visible. Return one JSON object:
{"description": <string>}
"""

MAX_SIDE = 1024


class VisionDraft(BaseModel):
    description: str = Field(min_length=20, max_length=2_000)


def _shrink(image: bytes, mime: str) -> tuple[bytes, str]:
    """Downscale to MAX_SIDE on the long side; undecodable images pass through."""
    filetype = mime.rsplit("/", 1)[-1]
    try:
        with pymupdf.open(stream=image, filetype=filetype) as document:
            page = document[0]
            scale = min(
                1.0,
                MAX_SIDE / max(page.rect.width, page.rect.height, 1),
            )
            if scale >= 1.0:
                return image, mime
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale))
            return bytes(pixmap.tobytes("jpeg")), "image/jpeg"
    except Exception:
        return image, mime


def describe_image(client: ModelClient, image: bytes, mime: str) -> str:
    """A validated description for one image, or an LLMError the caller handles."""
    image, mime = _shrink(image, mime)
    try:
        draft = VisionDraft.model_validate(
            client.vision_json(VISION_PROMPT, image, mime)
        )
    except LLMError:
        raise
    return draft.description
