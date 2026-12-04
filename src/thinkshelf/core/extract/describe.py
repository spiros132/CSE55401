"""The vision-description seam between extraction and the model roles."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from thinkshelf.core.llm import LLMError

log = logging.getLogger("thinkshelf.vision")


def _no_close() -> None:
    return None


@dataclass
class Describer:
    """Describes images through the vision role, keyed by content digest.

    ``call`` receives ``(digest, image, mime)`` and may raise ``LLMError``; each
    image is retried once before it counts as a failure (FR-22: drop and flag).
    ``cache`` is preloaded from the project's ``image_description`` table, so a
    retry or re-import reuses descriptions instead of re-describing. ``model``
    is the provenance stamped onto sections (FR-21); ``first_error`` keeps the
    reason the source's ``partial`` status can show.
    """

    model: str
    call: Callable[[str, bytes, str], str]
    cache: dict[str, str] = field(default_factory=dict)
    failures: int = field(default=0)
    first_error: str = field(default="")
    close: Callable[[], None] = field(default=_no_close)

    def __call__(self, digest: str, image: bytes, mime: str) -> str:
        if (description := self.cache.get(digest)) is not None:
            return description
        for attempt in range(2):
            try:
                description = self.call(digest, image, mime)
            except LLMError as exc:
                self.first_error = self.first_error or str(exc)[:200]
                log.warning(
                    "image description failed (attempt %d): %s", attempt + 1, exc
                )
                continue
            if not description:
                self.first_error = self.first_error or (
                    "the vision model returned an empty description"
                )
                log.warning("image description was empty (attempt %d)", attempt + 1)
                continue
            self.cache[digest] = description
            return description
        self.failures += 1
        return ""
