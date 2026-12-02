"""Screen base whose ``.app`` is typed as ThinkShelf.

Textual cannot parametrize a screen by its app type (``Screen`` is generic over the
dismiss result), so every screen narrows it here instead of repeating casts.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast, override

from textual.screen import Screen

if TYPE_CHECKING:
    from thinkshelf.tui.app import ThinkShelf


class BaseScreen(Screen[None]):
    @property
    @override
    def app(self) -> ThinkShelf:
        return cast("ThinkShelf", super().app)
