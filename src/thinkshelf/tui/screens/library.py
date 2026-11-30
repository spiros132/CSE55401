"""Project library: add material, watch ingestion, retry failures (FR-2, FR-9)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.widgets import DataTable, Footer, Header, Static

from thinkshelf.tui.client import DaemonError
from thinkshelf.tui.screens.base import BaseScreen
from thinkshelf.tui.screens.dialogs import PromptScreen
from thinkshelf.tui.widgets.status import StatusBar

STATUS_STYLE = {
    "pending": "dim",
    "processing": "cyan",
    "indexed": "green",
    "partial": "yellow",
    "failed": "red",
    "missing": "red",
}
ACTIVE = {"pending", "processing"}
REFRESH_SECONDS = 2.0


def first_line(text: str | None, limit: int = 60) -> str:
    lines = (text or "").splitlines()
    return lines[0][:limit] if lines else ""


class LibraryScreen(BaseScreen):
    BINDINGS = [
        ("a", "add_sources", "Add"),
        ("/", "search", "Search"),
        ("R", "retry", "Retry"),
        ("o", "open_source", "Open"),
        ("escape", "back", "Back"),
    ]

    def __init__(self, project: dict) -> None:
        super().__init__()
        self.project = project
        self.sources: list[dict] = []

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self.project["name"], id="heading")
        yield DataTable(id="sources", cursor_type="row")
        yield Static(
            "a add · / search · R retry · o open original · esc back · PDF only for now", id="hint"
        )
        yield StatusBar()
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("File", "Type", "Status", "Sections", "Error")
        self.refresh_sources()
        self.set_interval(REFRESH_SECONDS, self._poll)

    def _poll(self) -> None:
        if any(source["status"] in ACTIVE for source in self.sources) or not self.sources:
            self.refresh_sources()

    @work(thread=True, exclusive=True)
    def refresh_sources(self) -> None:
        try:
            rows = self.app.client.list_sources(self.project["id"])
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show, rows)

    def _show(self, rows: list[dict]) -> None:
        self.sources = rows
        table = self.query_one(DataTable)
        cursor = table.cursor_row
        table.clear()
        for source in rows:
            table.add_row(
                source["name"],
                source["source_type"],
                Text(source["status"], style=STATUS_STYLE.get(source["status"], "")),
                str(source["section_count"]),
                first_line(source["error"]),
                key=source["id"],
            )
        if rows:
            table.move_cursor(row=min(cursor, len(rows) - 1))

    def _selected(self) -> dict | None:
        table = self.query_one(DataTable)
        if not self.sources or table.cursor_row >= len(self.sources):
            return None
        return self.sources[table.cursor_row]

    def action_add_sources(self) -> None:
        source_types = (getattr(self.app, "health", None) or {}).get("source_types", ["paper"])

        def handle(result: dict | None) -> None:
            if result:
                self._add(result["value"], result["option"] or "paper")

        self.app.push_screen(
            PromptScreen(
                "Add material",
                label="File or folder path",
                options=[(name.replace("_", " "), name) for name in source_types],
                hint="PDF for now; folders are scanned for supported files.",
            ),
            handle,
        )

    def action_search(self) -> None:
        from thinkshelf.tui.screens.search import SearchScreen

        self.app.push_screen(SearchScreen(self.project))

    @work(thread=True, exclusive=True)
    def _add(self, path: str, source_type: str) -> None:
        absolute = str(Path(path).expanduser().resolve())
        try:
            result = self.app.client.add_sources(self.project["id"], [absolute], source_type)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        added = len(result["added"])
        skipped = len(result["skipped"])
        rejected = len(result["rejected"])
        message = f"{added} queued" if added else "nothing to queue"
        if skipped:
            message += f", {skipped} unchanged"
        if rejected:
            message += f", {rejected} unsupported or missing"
        if not added and not skipped and not rejected:
            message = "no supported files found in that folder"
        self.app.call_from_thread(self.app.notify, message)
        self.app.call_from_thread(self.refresh_sources)

    def action_retry(self) -> None:
        source = self._selected()
        if source is None:
            return
        self._retry(source["id"])

    @work(thread=True, exclusive=True)
    def _retry(self, source_id: str) -> None:
        try:
            self.app.client.retry_source(self.project["id"], source_id)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self.refresh_sources)

    def action_open_source(self) -> None:
        source = self._selected()
        if source is None:
            return
        path = Path(source["path"])
        if not path.is_file():
            self.app.notify(f"file is no longer there: {path}", severity="error")
            return
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        try:
            subprocess.Popen([opener, str(path)])
        except OSError as exc:
            self.app.notify(f"could not open {path}: {exc}", severity="error")

    def action_back(self) -> None:
        self.app.pop_screen()

    CSS = """
    #heading { text-style: bold; padding-bottom: 1; }
    #sources { height: 1fr; }
    #hint { color: $text-muted; }
    """
