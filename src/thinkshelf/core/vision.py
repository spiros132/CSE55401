"""Vision descriptions for source images (FR-22, FR-21).

One call per image through the optional ``vision`` role. The model first
decides whether the image is relevant to the section text it appears in (or,
with no usable section text, whether it is research content at all); decorative
or unrelated images are skipped without counting as a failure. Real
descriptions are validated JSON; anything else raises and the caller degrades
to leaving the section textless. Images are downscaled first, so a local vision
model never sees an oversized request.
"""

from __future__ import annotations

import pymupdf
from pydantic import BaseModel, Field

from thinkshelf.core.llm import LLMError, ModelClient

VISION_PROMPT = """\
You are classifying one image from a research source, together with the text of
the section it appears in. Decide first whether the image carries content
relevant to that section: a diagram, chart, table, code, screenshot of data,
a photograph of an experiment or system, or information the section discusses.
Decorative or unrelated images — stock photos, joke or reaction pictures (for
example a person holding their head), logos, icons, generic people or
backgrounds — do not. If the section text is empty or too short to indicate a
topic, decide from the image alone: research content or decoration.
If the image is relevant, describe it factually in two or three sentences:
the kind of image (diagram, chart, photograph, table, slide), its title or
labels when legible, and what it shows. Never speculate beyond what is visible.
If the image is decorative or unrelated, return important=false.
Return one JSON object:
{"important": <boolean>, "description": <string>}
"""

MAX_SIDE = 1024
MIN_DESCRIPTION_CHARS = 20


class UnimportantImage(RuntimeError):
    """The vision model classified the image as decorative or unrelated."""


class VisionDraft(BaseModel):
    important: bool = True
    description: str = Field(default="", max_length=2_000)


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


def describe_image(
    client: ModelClient, image: bytes, mime: str, section_text: str
) -> str:
    """A validated description for one image.

    Raises ``UnimportantImage`` when the model classifies the image as
    decorative or unrelated to the section, and ``LLMError`` when the answer is
    unusable (invalid JSON, missing description, too short).
    """
    image, mime = _shrink(image, mime)
    context = f"Section text:\n{section_text}" if section_text else "(no section text)"
    try:
        draft = VisionDraft.model_validate(
            client.vision_json(VISION_PROMPT, context, image, mime)
        )
    except LLMError:
        raise
    if not draft.important:
        raise UnimportantImage
    if len(draft.description.strip()) < MIN_DESCRIPTION_CHARS:
        raise LLMError(
            f"the vision model returned a too-short description: "
            f"{draft.description[:80]!r}"
        )
    return draft.description
