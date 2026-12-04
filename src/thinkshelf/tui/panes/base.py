"""Pane base: typed ``.app`` plus the small contract every pane follows."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, cast, override

from textual.widget import Widget

if TYPE_CHECKING:
    from thinkshelf.tui.app import ThinkShelf


class BasePane(Widget):
    """A feature module: its own rows, keys, hints, CSS and client calls."""

    HINTS: ClassVar[str] = ""

    @property
    @override
    def app(self) -> ThinkShelf:
        return cast("ThinkShelf", super().app)

    def focus_first(self) -> None:
        """Give the pane's primary list or field focus."""
        raise NotImplementedError
