"""One open project's library: sources, add/retry/open/delete, search, chat (FR-2, FR-9)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import ClassVar, override

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import DataTable, Input, Static

from thinkshelf.tui.client import DaemonError
from thinkshelf.tui.screens.base import BaseScreen
from thinkshelf.tui.screens.chat import ChatScreen
from thinkshelf.tui.screens.modals.dialogs import ConfirmScreen
from thinkshelf.tui.screens.modals.file_dialog import AddSourceRequest, AddSourceScreen
from thinkshelf.tui.screens.results import ResultsScreen
from thinkshelf.wire import ProjectOut, SearchHit, SourceOut, Status

REFRESH_SECONDS = 2.0
ACTIVE: set[Status] = {"pending", "processing"}

STATUS: dict[Status, tuple[str, str]] = {
    "pending": ("◌ pending", "dim"),
    "processing": ("◐ processing", "cyan"),
    "indexed": ("● indexed", "green"),
    "partial": ("◐ partial", "yellow"),
    "failed": ("✖ failed", "red"),
    "missing": ("✖ missing", "red"),
}


def first_line(text: str | None, limit: int = 60) -> str:
    lines = (text or "").splitlines()
    return lines[0][:limit] if lines else ""


class ProjectScreen(BaseScreen):
    """Home of one project: its sources, the search prompt and chat entry."""

    BINDINGS = [
        ("a", "add_sources", "Add"),
        ("d", "delete_source", "Remove"),
        ("R", "retry", "Retry"),
        ("o", "open_source", "Open"),
        ("r", "reload", "Refresh"),
        ("slash", "search", "Search"),
        ("c", "chat", "Chat"),
        ("s", "settings", "Settings"),
        ("escape", "projects", "Projects"),
    ]
    HINTS: ClassVar[str] = (
        "a add · d remove · R retry · o open · r refresh · / search · c chat · "
        "s settings · esc projects · ? help"
    )

    def __init__(self, project: ProjectOut) -> None:
        super().__init__()
        self.project = project
        self.sources: list[SourceOut] = []

    @override
    def compose(self) -> ComposeResult:
        yield self.topbar(self.crumb())
        with Vertical():
            yield DataTable(
                id="sources-table",
                cursor_type="row",
                zebra_stripes=False,
                # Keep the per-row status colors visible under the row cursor.
                cursor_foreground_priority="renderable",
            )
            yield Static("", id="sources-empty")
        yield Input(placeholder="Search this project…", id="prompt")
        yield self.hints_line()

    @override
    def crumb(self) -> str:
        return f"{self.project['name']}  ›  sources"

    @override
    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("File", "Type", "Status", "Sections", "Error")
        self.reload()
        self.set_interval(REFRESH_SECONDS, self._poll)
        self.refresh_chrome()

    # --- rows --------------------------------------------------------------

    def show(self, sources: list[SourceOut], empty: str) -> None:
        self.sources = sources
        table = self.query_one(DataTable)
        cursor = table.cursor_row
        health = self.app.health
        table.clear()
        for source in sources:
            label, style = STATUS.get(source["status"], (source["status"], ""))
            if (
                source["status"] == "indexed"
                and health is not None
                and source["extractor_version"] != health["extractor_version"]
            ):
                # The extractor changed since this source was indexed; R rebuilds it.
                label, style = f"{label} · outdated", "yellow"
            if source["note"]:
                label = f"{label} · {source['note']}"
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

    def action_reload(self) -> None:
        self.reload()

    @work(thread=True, exclusive=True)
    def reload(self) -> None:
        try:
            rows = self.app.client.list_sources(self.project["id"])
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show_rows, rows)

    def _show_rows(self, rows: list[SourceOut]) -> None:
        self.show(rows, "No sources yet — press a to add one.")

    def _poll(self) -> None:
        if not self.is_current:
            return
        if any(source["status"] in ACTIVE for source in self.sources):
            self.reload()

    # --- search ------------------------------------------------------------

    def action_search(self) -> None:
        self.query_one("#prompt", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "prompt":
            return
        query = event.value.strip()
        if not query:
            return
        event.input.value = ""
        self.query_one(DataTable).focus()
        self._search(query)

    @work(thread=True, exclusive=True)
    def _search(self, query: str) -> None:
        try:
            response = self.app.client.search(self.project["id"], query)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show_results, query, response["results"])

    def _show_results(self, query: str, results: list[SearchHit]) -> None:
        self.app.push_screen(ResultsScreen(self.project, query, results))

    # --- actions -----------------------------------------------------------

    def action_add_sources(self) -> None:
        health = self.app.health
        source_types = health["source_types"] if health is not None else ["paper"]
        extensions = health["extensions"] if health is not None else [".pdf"]

        def handle(request: AddSourceRequest | None) -> None:
            if request is not None:
                self._add(request["path"], request["source_type"], request["copy"])

        self.app.push_screen(AddSourceScreen(source_types, extensions), handle)

    @work(thread=True, exclusive=True)
    def _add(self, path: str, source_type: str, copy: bool = False) -> None:
        absolute = str(Path(path).expanduser().resolve())
        try:
            result = self.app.client.add_sources(
                self.project["id"], [absolute], source_type, copy
            )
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
        self.app.call_from_thread(self.reload)

    def action_delete_source(self) -> None:
        source = self.selected()
        if source is None:
            self.app.notify("Select a source to delete.", severity="warning")
            return

        def handle(confirmed: bool | None) -> None:
            if confirmed is True:
                self._apply_delete(source["id"])

        self.app.push_screen(
            ConfirmScreen(
                "Remove source",
                f"Remove {source['name']} from the project? Files copied into the project are "
                "deleted; referenced files stay where they are.",
            ),
            handle,
        )

    @work(thread=True, exclusive=True)
    def _apply_delete(self, source_id: str) -> None:
        try:
            self.app.client.delete_source(self.project["id"], source_id)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self.app.notify, "source removed")
        self.app.call_from_thread(self.reload)

    def action_retry(self) -> None:
        source = self.selected()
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
        self.app.call_from_thread(self.reload)

    def action_open_source(self) -> None:
        source = self.selected()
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

    def action_chat(self) -> None:
        self.app.push_screen(ChatScreen(self.project))

    def action_projects(self) -> None:
        self.app.pop_screen()

    CSS = """
    #sources-table { height: 1fr; }
    #sources-empty { height: 1; color: $text-muted; padding: 0 1; }
    #prompt { margin-top: 1; }
    """
