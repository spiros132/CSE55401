"""Search a project's generated records and show their source locations (FR-10)."""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.widgets import DataTable, Footer, Header, Static

from thinkshelf.tui.client import DaemonError
from thinkshelf.tui.screens.base import BaseScreen
from thinkshelf.tui.screens.dialogs import PromptScreen
from thinkshelf.tui.widgets.status import StatusBar


class SearchScreen(BaseScreen):
    BINDINGS = [
        ("slash", "query", "Search"),
        ("escape", "back", "Back"),
    ]

    def __init__(self, project: dict) -> None:
        super().__init__()
        self.project = project
        self.results: list[dict] = []

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(f"Search · {self.project['name']}", id="heading")
        yield DataTable(id="results", cursor_type="row")
        yield Static("/ search · esc back · results cite the original page", id="hint")
        yield StatusBar()
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns("File", "Location", "Excerpt", "Match")
        self.action_query()

    def action_query(self) -> None:
        def handle(result: dict | None) -> None:
            if result:
                self._search(result["value"], result["option"])

        source_types = (self.app.health or {}).get("source_types", [])
        self.app.push_screen(
            PromptScreen(
                "Search project",
                label="Natural-language query",
                hint="Search uses local records and shows the original source location.",
                options=[("All source types", "")]
                + [(kind.replace("_", " "), kind) for kind in source_types],
            ),
            handle,
        )

    @work(thread=True, exclusive=True)
    def _search(self, query: str, source_type: str | None) -> None:
        try:
            response = self.app.client.search(
                self.project["id"], query, source_types=[source_type] if source_type else None
            )
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show, response["results"], response["semantic_used"])

    def _show(self, results: list[dict], semantic_used: bool) -> None:
        self.results = results
        table = self.query_one(DataTable)
        table.clear()
        for result in results:
            location = f"p. {result['page_no']}" if result["page_no"] else "source"
            table.add_row(
                result["source_name"],
                location,
                Text(result["excerpt"].replace("\n", " ")[:180]),
                result["matched"],
                key=str(result["record_id"]),
            )
        if results:
            table.focus()
        elif semantic_used:
            self.app.notify("No matching records found.")
        else:
            self.app.notify("No matching records found (lexical search; no embeddings yet).")

    def action_back(self) -> None:
        self.app.pop_screen()

    CSS = """
    #heading { text-style: bold; padding-bottom: 1; }
    #results { height: 1fr; }
    #hint { color: $text-muted; }
    """
