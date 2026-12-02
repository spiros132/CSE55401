"""The open project's sources: status chips, section counts, first error line (FR-2, FR-9)."""

from __future__ import annotations

from typing import override

from rich.text import Text
from textual.app import ComposeResult
from textual.widgets import DataTable, Static

from thinkshelf.tui.panes.base import BasePane
from thinkshelf.wire import SourceOut, Status

STATUS: dict[Status, tuple[str, str]] = {
    "pending": ("◌ pending", "dim"),
    "processing": ("◐ processing", "cyan"),
    "indexed": ("● indexed", "green"),
    "partial": ("◐ partial", "yellow"),
    "failed": ("✖ failed", "red"),
    "missing": ("✖ missing", "red"),
}

EMPTY_PROJECT = "No project open — pick one on the left."


def first_line(text: str | None, limit: int = 60) -> str:
    lines = (text or "").splitlines()
    return lines[0][:limit] if lines else ""


class SourcesPane(BasePane):
    sources: list[SourceOut]

    @override
    def compose(self) -> ComposeResult:
        yield DataTable(id="sources-table", cursor_type="row", zebra_stripes=False)
        yield Static("", id="sources-empty")

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("File", "Type", "Status", "Sections", "Error")
        self.show([], EMPTY_PROJECT)

    def show(self, sources: list[SourceOut], empty: str) -> None:
        self.sources = sources
        table = self.query_one(DataTable)
        cursor = table.cursor_row
        table.clear()
        for source in sources:
            label, style = STATUS.get(source["status"], (source["status"], ""))
            table.add_row(
                source["name"],
                source["source_type"].replace("_", " "),
                Text(label, style=style),
                str(source["section_count"]),
                first_line(source["error"]),
                key=source["id"],
            )
        if sources:
            table.move_cursor(row=min(cursor, len(sources) - 1))
        self.query_one("#sources-empty", Static).update(empty if not sources else "")

    def selected(self) -> SourceOut | None:
        table = self.query_one(DataTable)
        if not self.sources or table.cursor_row >= len(self.sources):
            return None
        return self.sources[table.cursor_row]

    def focus_list(self) -> None:
        self.query_one(DataTable).focus()
