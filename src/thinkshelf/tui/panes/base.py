"""Pane base whose ``.app`` is typed as ThinkShelf, like BaseScreen."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast, override

from textual.widget import Widget

if TYPE_CHECKING:
    from thinkshelf.tui.app import ThinkShelf


class BasePane(Widget):
    @property
    @override
    def app(self) -> ThinkShelf:
        return cast("ThinkShelf", super().app)
