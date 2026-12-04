"""Keyboard reference overlay (`?`), built from each pane's own ``HINTS``."""

from __future__ import annotations

from collections.abc import Sequence
from typing import override

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static


class HelpScreen(ModalScreen[None]):
    BINDINGS = [
        ("escape", "close", "Close"),
        ("question_mark", "close", "Close"),
        ("q", "close"),
    ]

    def __init__(self, sections: Sequence[tuple[str, str]]) -> None:
        super().__init__()
        self._sections = sections

    @override
    def compose(self) -> ComposeResult:
        keys = "\n".join(f"[b]{name}[/b]  {hints}" for name, hints in self._sections)
        yield Vertical(
            Static(keys, id="keys"), Static("esc close", id="dismiss"), id="help"
        )

    def action_close(self) -> None:
        self.dismiss(None)

    CSS = """
    HelpScreen {
        align: center middle;
    }
    
    #help {
        width: 70;
        height: auto;
        padding: 0 1;
        border: solid $panel;
        background: $surface;
    }

    #keys {
        height: auto;
    }
    
    #dismiss {
        color: $text-muted;
        padding-top: 1;
        text-align: right;
    }
    """
