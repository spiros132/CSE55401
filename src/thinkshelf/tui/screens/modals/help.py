"""Keyboard reference overlay (`?`), built from each screen's own ``HINTS``."""

from __future__ import annotations

from collections.abc import Sequence
from typing import override

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Static

from thinkshelf.tui.screens.base import BaseModal


def parse_hints(hints: str) -> list[tuple[str, str]]:
    """Split ``"n new · d delete"`` into ``("n", "new")`` pairs."""
    pairs: list[tuple[str, str]] = []
    for part in hints.split("·"):
        key, _, action = part.strip().partition(" ")
        if key and action:
            pairs.append((key, action))
    return pairs


class HelpScreen(BaseModal[None]):
    BINDINGS = [
        ("escape", "close", "Close"),
        ("question_mark", "close", "Close"),
        ("q", "close"),
    ]

    CSS = """
    #dialog { width: 78; padding: 0 2; }
    #dialog Horizontal { height: auto; }
    #dialog Horizontal > Vertical { width: 1fr; height: auto; }
    .help-section { height: auto; margin-bottom: 1; }
    #dismiss { color: $text-muted; padding-top: 1; text-align: right; }
    """

    def __init__(self, sections: Sequence[tuple[str, str]]) -> None:
        super().__init__()
        self._sections = sections

    @override
    def compose(self) -> ComposeResult:
        parsed = [(name, parse_hints(hints)) for name, hints in self._sections]
        width = (
            max((len(key) for _, pairs in parsed for key, _ in pairs), default=0) + 2
        )
        panels = [
            Static(self._section(name, pairs, width), classes="help-section")
            for name, pairs in parsed
        ]
        # Two columns so the dialog stays compact; first half on the left.
        half = (len(panels) + 1) // 2
        yield self.dialog(
            Horizontal(Vertical(*panels[:half]), Vertical(*panels[half:])),
            Static("esc close", id="dismiss"),
        )

    @staticmethod
    def _section(name: str, pairs: list[tuple[str, str]], width: int) -> str:
        lines = [f"[b]{name}[/b]"]
        lines += [f"[b]{key:<{width}}[/b][dim]{action}[/dim]" for key, action in pairs]
        return "\n".join(lines)

    def action_close(self) -> None:
        self.dismiss(None)
