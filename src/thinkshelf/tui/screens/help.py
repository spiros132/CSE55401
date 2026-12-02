"""Keyboard reference overlay (`?`)."""

from __future__ import annotations

from typing import override

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static

KEYS = """\
[b]Projects[/b]   enter open · n new · e rename · d delete · r refresh
[b]Sources[/b]    a add · R retry · o open the original file
[b]Search[/b]     / focus the prompt · enter run · esc leave the prompt
[b]Views[/b]      tab move between panes · esc back to sources · s settings
[b]Whole app[/b]  t theme · ? this help · q quit
"""


class HelpScreen(ModalScreen[None]):
    BINDINGS = [("escape", "close", "Close"), ("question_mark", "close", "Close"), ("q", "close")]

    @override
    def compose(self) -> ComposeResult:
        yield Vertical(Static(KEYS, id="keys"), Static("esc close", id="dismiss"), id="help")

    def action_close(self) -> None:
        self.dismiss(None)

    CSS = """
    #help {
        width: 78;
        height: auto;
        padding: 1 2;
        border: round $primary;
        background: $surface;
    }
    #keys { height: auto; }
    #dismiss { color: $text-muted; padding-top: 1; text-align: right; }
    """
