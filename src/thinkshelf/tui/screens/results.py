"""Search hits for one query, and the related-material view (FR-10, FR-12, FR-17)."""

from __future__ import annotations

from typing import ClassVar, override

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import ListItem, ListView, Static

from thinkshelf.tui.client import DaemonError
from thinkshelf.tui.screens.base import BaseScreen
from thinkshelf.tui.screens.modals.reader import ReaderScreen
from thinkshelf.wire import ProjectOut, RecordDetail, SearchHit


class ResultsScreen(BaseScreen):
    """One search (or related-material view); ``esc`` pops back, ``g`` pushes related."""

    BINDINGS = [("g", "related", "Related"), ("escape", "back", "Back")]
    HINTS: ClassVar[str] = "enter read · g related · ↑↓ result · esc back · ? help"

    def __init__(
        self, project: ProjectOut, query: str, results: list[SearchHit]
    ) -> None:
        super().__init__()
        self.project = project
        self.query_text = query
        self.results = results

    @override
    def compose(self) -> ComposeResult:
        yield self.topbar(self.crumb())
        with Vertical():
            yield ListView(id="results-list")
            yield Static("", id="results-empty")
        yield self.hints_line()

    @override
    def crumb(self) -> str:
        return f"{self.project['name']}  ›  {self.query_text}"

    @override
    def on_mount(self) -> None:
        view = self.query_one("#results-list", ListView)
        for result in self.results:
            location = (
                f"p. {result['page_no']}" if result["page_no"] is not None else "source"
            )
            meta = f"{result['source_name']} · {location} · {result['matched']}"
            view.append(
                ListItem(
                    Vertical(
                        Static(Text(meta), classes="result-meta"),
                        Static(
                            Text(result["excerpt"].replace("\n", " ")),
                            classes="result-excerpt",
                        ),
                        classes="result-card",
                    ),
                    id=f"result-{result['record_id']}",
                )
            )
        if self.results:
            view.index = 0
            view.focus()
        empty = self.query_one("#results-empty", Static)
        empty.display = not self.results
        if not self.results:
            empty.update("No matching records.")
        self.refresh_chrome()

    def selected(self) -> SearchHit | None:
        index = self.query_one("#results-list", ListView).index
        if index is None or not (0 <= index < len(self.results)):
            return None
        return self.results[index]

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if event.list_view.id == "results-list":
            self.action_read()

    def action_read(self) -> None:
        hit = self.selected()
        if hit is None:
            return
        self._get_record(self.project["id"], int(hit["record_id"]))

    @work(thread=True, exclusive=True)
    def _get_record(self, project_id: str, record_id: int) -> None:
        try:
            record = self.app.client.get_record(project_id, record_id)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show_record, record)

    def _show_record(self, record: RecordDetail) -> None:
        self.app.push_screen(ReaderScreen(record))

    def action_related(self) -> None:
        hit = self.selected()
        if hit is None:
            return
        self._related(self.project["id"], int(hit["record_id"]))

    @work(thread=True, exclusive=True)
    def _related(self, project_id: str, record_id: int) -> None:
        try:
            response = self.app.client.related(project_id, record_id)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show_related, response["results"])

    def _show_related(self, results: list[SearchHit]) -> None:
        self.app.push_screen(ResultsScreen(self.project, "related material", results))

    def action_back(self) -> None:
        self.app.pop_screen()

    CSS = """
    #results-list { height: 1fr; background: transparent; padding: 0 1; }
    #results-list > ListItem {
        height: auto;
        width: 1fr;
        padding: 0 1 1 1;
    }
    .result-card { height: auto; width: 1fr; }
    .result-meta { height: auto; color: $text-muted; }
    .result-excerpt { height: auto; }
    #results-empty { height: 1; color: $text-muted; padding: 0 1; }
    """
