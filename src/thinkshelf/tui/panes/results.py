"""Search hits with their source location (FR-10, FR-12)."""

from __future__ import annotations

from typing import override

from rich.text import Text
from textual.app import ComposeResult
from textual.widgets import DataTable, Static

from thinkshelf.tui.panes.base import BasePane
from thinkshelf.wire import SearchHit


class ResultsPane(BasePane):
    results: list[SearchHit]

    @override
    def compose(self) -> ComposeResult:
        yield DataTable(id="results-table", cursor_type="row", zebra_stripes=False)
        yield Static("", id="results-empty")

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns("File", "Location", "Excerpt", "Match")
        self.show("", [], True)

    def show(self, query: str, results: list[SearchHit], semantic_used: bool) -> None:
        self.results = results
        table = self.query_one(DataTable)
        table.clear()
        for result in results:
            location = f"p. {result['page_no']}" if result["page_no"] is not None else "source"
            table.add_row(
                result["source_name"],
                location,
                Text(result["excerpt"].replace("\n", " ")),
                result["matched"],
                key=str(result["record_id"]),
            )
        if not results:
            found = (
                "No matching records."
                if semantic_used
                else "No matching records (lexical search; no embeddings yet)."
            )
            message = f"“{query}” · {found}" if query else found
        else:
            message = ""
        self.query_one("#results-empty", Static).update(message)

    def selected(self) -> SearchHit | None:
        table = self.query_one(DataTable)
        if not self.results or table.cursor_row >= len(self.results):
            return None
        return self.results[table.cursor_row]

    def focus_list(self) -> None:
        self.query_one(DataTable).focus()
