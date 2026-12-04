"""The open project's sources: list, add, retry, open, delete, polling (FR-2, FR-9)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import ClassVar, override

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.widgets import DataTable, Static

from thinkshelf.tui.client import DaemonError
from thinkshelf.tui.panes.base import BasePane
from thinkshelf.tui.screens.dialogs import ConfirmScreen
from thinkshelf.tui.screens.file_dialog import AddSourceRequest, AddSourceScreen
from thinkshelf.wire import ProjectOut, SourceOut, Status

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

EMPTY_PROJECT = "No project open — pick one on the left."


def first_line(text: str | None, limit: int = 60) -> str:
    lines = (text or "").splitlines()
    return lines[0][:limit] if lines else ""


class SourcesPane(BasePane):
    """Owns one project's source rows and every action that changes them."""

    BINDINGS = [
        ("a", "add_sources", "Add"),
        ("d", "delete_source", "Remove"),
        ("R", "retry", "Retry"),
        ("o", "open_source", "Open"),
        ("r", "reload", "Refresh"),
    ]
    HINTS: ClassVar[str] = (
        "a add · d remove · R retry · o open · r refresh · / search · c chat · esc projects · ? help"
    )

    project: ProjectOut | None = None
    sources: list[SourceOut] = []

    @override
    def compose(self) -> ComposeResult:
        yield DataTable(id="sources-table", cursor_type="row", zebra_stripes=False)
        yield Static("", id="sources-empty")

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("File", "Type", "Status", "Sections", "Error")
        self.show([], EMPTY_PROJECT)
        self.set_interval(REFRESH_SECONDS, self._poll)

    def open_project(self, project: ProjectOut | None) -> None:
        self.project = project
        self.sources = []
        if project is None:
            self.show([], EMPTY_PROJECT)
            return
        self.show([], "Loading…")
        self.reload()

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

    @override
    def focus_first(self) -> None:
        self.query_one(DataTable).focus()

    def action_reload(self) -> None:
        self.reload()

    @work(thread=True, exclusive=True)
    def reload(self) -> None:
        project = self.project
        if project is None:
            return
        try:
            rows = self.app.client.list_sources(project["id"])
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show_rows, project["id"], rows)

    def _show_rows(self, project_id: str, rows: list[SourceOut]) -> None:
        if self.project is None or self.project["id"] != project_id:
            return
        self.show(rows, "No sources yet — press a to add one.")

    def _poll(self) -> None:
        if self.project is None or not self.display:
            return
        if any(source["status"] in ACTIVE for source in self.sources):
            self.reload()

    # --- actions ----------------------------------------------------------

    def action_add_sources(self) -> None:
        if self.project is None:
            self.app.notify("Open a project first.", severity="warning")
            return
        health = self.app.health
        source_types = health["source_types"] if health is not None else ["paper"]
        extensions = health["extensions"] if health is not None else [".pdf"]

        def handle(request: AddSourceRequest | None) -> None:
            if request is not None:
                self._add(request["path"], request["source_type"], request["copy"])

        self.app.push_screen(AddSourceScreen(source_types, extensions), handle)

    @work(thread=True, exclusive=True)
    def _add(self, path: str, source_type: str, copy: bool = False) -> None:
        project = self.project
        if project is None:
            return
        absolute = str(Path(path).expanduser().resolve())
        try:
            result = self.app.client.add_sources(
                project["id"], [absolute], source_type, copy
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
        project = self.project
        if source is None or project is None:
            self.app.notify("Select a source to delete.", severity="warning")
            return

        def handle(confirmed: bool | None) -> None:
            if confirmed is True:
                self._apply_delete(project["id"], source["id"])

        self.app.push_screen(
            ConfirmScreen(
                "Remove source",
                f"Remove {source['name']} from the project? Files copied into the project are "
                "deleted; referenced files stay where they are.",
            ),
            handle,
        )

    @work(thread=True, exclusive=True)
    def _apply_delete(self, project_id: str, source_id: str) -> None:
        try:
            self.app.client.delete_source(project_id, source_id)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self.app.notify, "source removed")
        if self.project is not None and self.project["id"] == project_id:
            self.app.call_from_thread(self.reload)

    def action_retry(self) -> None:
        source = self.selected()
        project = self.project
        if source is None or project is None:
            return
        self._retry(project["id"], source["id"])

    @work(thread=True, exclusive=True)
    def _retry(self, project_id: str, source_id: str) -> None:
        try:
            self.app.client.retry_source(project_id, source_id)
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

    DEFAULT_CSS = """
    SourcesPane { height: 1fr; }
    #sources-table { height: 1fr; }
    #sources-empty { height: 1; color: $text-muted; padding: 0 1; }
    """
