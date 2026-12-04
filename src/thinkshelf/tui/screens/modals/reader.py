"""Text-first reader for one indexed source section."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import override

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.widgets import Static

from thinkshelf.wire import RecordDetail
from thinkshelf.tui.screens.base import BaseModal


class ReaderScreen(BaseModal[None]):
    BINDINGS = [("escape", "close", "Close"), ("o", "open_source", "Open original")]

    def __init__(self, record: RecordDetail) -> None:
        super().__init__()
        self.record = record

    @override
    def compose(self) -> ComposeResult:
        location = (
            f"p. {self.record['page_no']}"
            if self.record["page_no"] is not None
            else "section"
        )
        heading = self.record["title"] or f"{self.record['source_name']} · {location}"
        yield Vertical(
            Static(heading, id="reader-title"),
            Static(
                f"{self.record['source_name']} · {location} · o open original",
                id="reader-meta",
            ),
            VerticalScroll(
                Static(Text(self.record["text"]), id="reader-text"), id="reader-scroll"
            ),
            Static("esc close", id="reader-hints"),
            id="reader",
        )

    def on_mount(self) -> None:
        self.query_one("#reader-scroll", VerticalScroll).focus()

    def action_close(self) -> None:
        self.dismiss(None)

    def action_open_source(self) -> None:
        path = Path(self.record["path"])
        if not path.is_file():
            self.notify(f"file is no longer there: {path}", severity="error")
            return
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        try:
            subprocess.Popen([opener, str(path)])
        except OSError as exc:
            self.notify(f"could not open {path}: {exc}", severity="error")

    CSS = """
    #reader {
        width: 90%;
        height: 85%;
        padding: 1 1;
        border: solid $panel;
        background: $surface;
    }
    #reader-title { text-style: bold; }
    #reader-meta, #reader-hints { color: $text-muted; }
    #reader-scroll { height: 1fr; margin-top: 1; }
    #reader-text { width: 1fr; height: auto; }
    #reader-hints { height: 1; text-align: right; }
    """
