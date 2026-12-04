"""Keyboard reference overlay (`?`), built from each screen's own ``HINTS``."""

from __future__ import annotations

from collections.abc import Sequence
from typing import override

from textual.app import ComposeResult
from textual.widgets import Static

from thinkshelf.tui.screens.base import BaseModal


class HelpScreen(BaseModal[None]):
    BINDINGS = [
        ("escape", "close", "Close"),
        ("question_mark", "close", "Close"),
        ("q", "close"),
    ]

    CSS = """
    #dialog { width: 70; padding: 0 1; }
    #keys { height: auto; }
    #dismiss { color: $text-muted; padding-top: 1; text-align: right; }
    """

    def __init__(self, sections: Sequence[tuple[str, str]]) -> None:
        super().__init__()
        self._sections = sections

    @override
    def compose(self) -> ComposeResult:
        keys = "\n".join(f"[b]{name}[/b]  {hints}" for name, hints in self._sections)
        yield self.dialog(Static(keys, id="keys"), Static("esc close", id="dismiss"))

    def action_close(self) -> None:
        self.dismiss(None)
