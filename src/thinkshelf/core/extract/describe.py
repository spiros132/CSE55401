"""The vision-description seam between extraction and the model roles."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from thinkshelf.core.llm import LLMError
from thinkshelf.core.vision import UnimportantImage

log = logging.getLogger("thinkshelf.vision")


def _no_close() -> None:
    return None


def _no_report(count: int) -> None:
    return None


@dataclass
class Describer:
    """Describes images through the vision role, keyed by image content digest.

    ``call`` receives ``(digest, image, mime, section_text)``. Three outcomes
    (FR-22): a description, cached and reused across re-imports; a skip — the
    model judged the image decorative or unrelated to the section text — which
    is *not* cached, because relevance depends on the section; or a failure,
    retried once, then counted with the reason kept in ``first_error``.
    ``model`` is the provenance stamped onto sections (FR-21). ``report``
    receives the running count of processed images, for live status notes.
    """

    model: str
    call: Callable[[str, bytes, str, str], str]
    cache: dict[str, str] = field(default_factory=dict)
    report: Callable[[int], None] = field(default=_no_report)
    failures: int = field(default=0)
    first_error: str = field(default="")
    close: Callable[[], None] = field(default=_no_close)
    _processed: int = field(default=0, repr=False)

    def __call__(self, digest: str, image: bytes, mime: str, section_text: str) -> str:
        self._processed += 1
        self.report(self._processed)
        if (description := self.cache.get(digest)) is not None:
            return description
        for attempt in range(2):
            try:
                description = self.call(digest, image, mime, section_text)
            except UnimportantImage:
                # Relevance depends on the section text, so a skip is not cached.
                log.info("image %s… classified as decorative", digest[:12])
                return ""
            except LLMError as exc:
                self.first_error = self.first_error or str(exc)[:200]
                log.warning(
                    "image description failed (attempt %d): %s", attempt + 1, exc
                )
                continue
            self.cache[digest] = description
            return description
        self.failures += 1
        return ""
