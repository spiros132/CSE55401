"""One-screen workspace: projects at left, the current view in place, one prompt line.

Replaces the old push/pop screen stack. Modals stay modal for confirmations (FR-1…FR-12).
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import override

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from textual.widgets import ContentSwitcher, DataTable, Input, Label, ListItem, ListView, Static

from thinkshelf.tui.client import DaemonError
from thinkshelf.tui.panes.results import ResultsPane
from thinkshelf.tui.panes.settings import SettingsPane
from thinkshelf.tui.panes.sources import EMPTY_PROJECT, SourcesPane
from thinkshelf.tui.screens.base import BaseScreen
from thinkshelf.tui.screens.dialogs import PromptResult, PromptScreen
from thinkshelf.tui.screens.help import HelpScreen
from thinkshelf.tui.widgets.status import summary
from thinkshelf.wire import ProjectOut, SearchHit, SourceOut, Status

REFRESH_SECONDS = 2.0
ACTIVE: set[Status] = {"pending", "processing"}

SIDEBAR_HINTS = "enter open · n new · e rename · d delete · / search · s settings · ? help"
SOURCES_HINTS = "a add · R retry · o open · / search · esc projects · ? help"
RESULTS_HINTS = "enter related · ↑↓ result · esc back · / new search · ? help"
SETTINGS_HINTS = "tab fields · ctrl+s save · c check · r rescan · esc sources"
INPUT_HINTS = "enter run · esc cancel"


class ShellScreen(BaseScreen):
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("n", "new_project", "New"),
        ("e", "rename_project", "Rename"),
        ("d", "delete_project", "Delete"),
        ("a", "add_sources", "Add"),
        ("slash", "search", "Search"),
        ("R", "retry", "Retry"),
        ("o", "open_source", "Open"),
        ("s", "settings", "Settings"),
        ("r", "refresh", "Refresh"),
        ("t", "theme", "Theme"),
        ("question_mark", "help", "Help"),
        ("escape", "escape", "Back"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.projects: list[ProjectOut] = []
        self.project: ProjectOut | None = None
        self.sources: list[SourceOut] = []
        self.query_text = ""
        self.previous: tuple[str, list[SearchHit], bool] | None = None

    @override
    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static("ThinkShelf", id="crumb")
            yield Static("", id="scope")
        with Horizontal(id="body"):
            with Vertical(id="side"):
                yield Static("Projects", id="side-title")
                yield ListView(id="projects")
            with ContentSwitcher(initial="sources", id="main"):
                yield SourcesPane(id="sources")
                yield ResultsPane(id="results")
                yield SettingsPane(id="settings")
        yield Input(placeholder="Search this project…", id="prompt")
        yield Static("", id="hints")

    def on_mount(self) -> None:
        self._refresh_chrome()
        self.reload_projects()
        self.set_interval(REFRESH_SECONDS, self._poll)
        self.query_one("#projects", ListView).focus()

    # --- projects ---------------------------------------------------------

    @work(thread=True, exclusive=True)
    def reload_projects(self) -> None:
        try:
            projects = self.app.client.list_projects()
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show_projects, projects)

    def _show_projects(self, projects: list[ProjectOut]) -> None:
        self.projects = projects
        view = self.query_one("#projects", ListView)
        index = view.index
        view.clear()
        view.extend(ListItem(Label(project["name"])) for project in projects)
        if self.projects:
            view.index = min(index or 0, len(self.projects) - 1)
        if self.project is not None and self.project["id"] not in {p["id"] for p in projects}:
            self.project = None
            self.sources = []
            self.sources_pane.show([], EMPTY_PROJECT)
        self._refresh_chrome()

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if event.list_view.id == "projects" and 0 <= event.index < len(self.projects):
            self._open_project(self.projects[event.index])

    def _open_project(self, project: ProjectOut) -> None:
        self.project = project
        self.sources = []
        self.sources_pane.show([], "Loading…")
        self._set_pane("sources")
        self._fetch_sources()

    def action_new_project(self) -> None:
        self._ask("New project", "Project name", "", self._create)

    def action_rename_project(self) -> None:
        project = self._selected_project()
        if project is not None:
            self._ask("Rename project", "Project name", project["name"], self._rename(project))

    def action_delete_project(self) -> None:
        project = self._selected_project()
        if project is not None:
            self._ask(
                "Delete project",
                f"Type the name to confirm: {project['name']}",
                "",
                self._delete(project),
            )

    def _selected_project(self) -> ProjectOut | None:
        index = self.query_one("#projects", ListView).index
        if index is None or not (0 <= index < len(self.projects)):
            return None
        return self.projects[index]

    def _ask(
        self, title: str, label: str, value: str, on_ok: Callable[[str], object]
    ) -> None:
        def handle(result: PromptResult | None) -> None:
            if result is not None:
                on_ok(result["value"])

        self.app.push_screen(PromptScreen(title, label=label, value=value), handle)

    @work(thread=True, exclusive=True)
    def _create(self, name: str) -> None:
        try:
            self.app.client.create_project(name)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self.reload_projects)

    def _rename(self, project: ProjectOut) -> Callable[[str], None]:
        def apply(name: str) -> None:
            self._apply_rename(project["id"], name)

        return apply

    @work(thread=True, exclusive=True)
    def _apply_rename(self, project_id: str, name: str) -> None:
        try:
            self.app.client.rename_project(project_id, name)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self.reload_projects)

    def _delete(self, project: ProjectOut) -> Callable[[str], None]:
        def apply(typed: str) -> None:
            if typed != project["name"]:
                self.app.notify("name did not match; nothing deleted", severity="warning")
                return
            self._apply_delete(project["id"])

        return apply

    @work(thread=True, exclusive=True)
    def _apply_delete(self, project_id: str) -> None:
        try:
            self.app.client.delete_project(project_id)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        if self.project is not None and self.project["id"] == project_id:
            self.project = None
        self.app.call_from_thread(self.reload_projects)

    # --- sources ----------------------------------------------------------

    @work(thread=True, exclusive=True)
    def _fetch_sources(self) -> None:
        project = self.project
        if project is None:
            return
        try:
            rows = self.app.client.list_sources(project["id"])
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show_sources, project["id"], rows)

    def _show_sources(self, project_id: str, rows: list[SourceOut]) -> None:
        if self.project is None or self.project["id"] != project_id:
            return
        self.sources = rows
        self.sources_pane.show(rows, "No sources yet — press a to add one.")
        self._refresh_chrome()

    def _poll(self) -> None:
        if self.project is None or self.current_pane != "sources":
            return
        if not self.sources or any(source["status"] in ACTIVE for source in self.sources):
            self._fetch_sources()

    def action_add_sources(self) -> None:
        if self.project is None:
            self.app.notify("Open a project first.", severity="warning")
            return
        source_types = (
            self.app.health["source_types"] if self.app.health is not None else ["paper"]
        )

        def handle(result: PromptResult | None) -> None:
            if result is not None:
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

    @work(thread=True, exclusive=True)
    def _add(self, path: str, source_type: str) -> None:
        assert self.project is not None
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
        self.app.call_from_thread(self._fetch_sources)

    def action_retry(self) -> None:
        source = self.sources_pane.selected()
        if source is None:
            return
        self._retry(source["id"])

    @work(thread=True, exclusive=True)
    def _retry(self, source_id: str) -> None:
        assert self.project is not None
        try:
            self.app.client.retry_source(self.project["id"], source_id)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._fetch_sources)

    def action_open_source(self) -> None:
        source = self.sources_pane.selected()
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

    # --- search -----------------------------------------------------------

    def action_search(self) -> None:
        if self.project is None:
            self.app.notify("Open a project first.", severity="warning")
            return
        self.query_one("#prompt", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "prompt":
            return
        query = event.value.strip()
        if not query:
            return
        event.input.value = ""
        self._search(query)

    @work(thread=True, exclusive=True)
    def _search(self, query: str) -> None:
        assert self.project is not None
        try:
            response = self.app.client.search(self.project["id"], query)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(
            self._show_results, query, response["results"], response["semantic_used"]
        )

    def _show_results(self, query: str, results: list[SearchHit], semantic_used: bool) -> None:
        self.previous = None
        self.query_text = query
        self.results_pane.show(query, results, semantic_used)
        self._set_pane("results")

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "results-table":
            self.action_related()

    def action_related(self) -> None:
        record = self.results_pane.selected()
        if record is not None and self.project is not None:
            self._related(self.project["id"], int(record["record_id"]))

    @work(thread=True, exclusive=True)
    def _related(self, project_id: str, record_id: int) -> None:
        try:
            response = self.app.client.related(project_id, record_id)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show_related, response["results"])

    def _show_related(self, results: list[SearchHit]) -> None:
        self.previous = (self.query_text, self.results_pane.results, True)
        self.query_text = "related material"
        self.results_pane.show("related material", results, True)
        self._set_pane("results")

    # --- chrome and focus -------------------------------------------------

    @property
    def sources_pane(self) -> SourcesPane:
        return self.query_one(SourcesPane)

    @property
    def results_pane(self) -> ResultsPane:
        return self.query_one(ResultsPane)

    @property
    def settings_pane(self) -> SettingsPane:
        return self.query_one(SettingsPane)

    @property
    def current_pane(self) -> str:
        return str(self.query_one(ContentSwitcher).current)

    def _set_pane(self, name: str) -> None:
        self.query_one(ContentSwitcher).current = name
        self.query_one("#prompt", Input).display = name != "settings"
        if name == "sources":
            self.sources_pane.focus_list()
        elif name == "results":
            self.results_pane.focus_list()
        else:
            self.settings_pane.focus_first()
        self._refresh_chrome()

    def _refresh_chrome(self) -> None:
        name = self.project["name"] if self.project is not None else "no project"
        crumb = f"ThinkShelf  ·  {name}"
        pane = self.current_pane
        if pane == "results" and self.query_text:
            crumb += f'  ›  results “{self.query_text}”'
        elif pane == "settings":
            crumb += "  ›  settings"
        else:
            crumb += "  ›  sources"
        self.query_one("#crumb", Static).update(crumb)
        self.query_one("#scope", Static).update(summary(self.app.health))
        self.query_one("#hints", Static).update(self._hints_for(self.focused))

    def _hints_for(self, widget: Widget | None) -> str:
        if widget is None:
            return SIDEBAR_HINTS
        if widget is self.query_one("#prompt", Input):
            return INPUT_HINTS
        ids = {ancestor.id for ancestor in widget.ancestors}
        if "settings" in ids:
            return SETTINGS_HINTS
        if widget is self.sources_pane or widget.id == "sources-table":
            return SOURCES_HINTS
        if widget is self.results_pane or widget.id == "results-table":
            return RESULTS_HINTS
        return SIDEBAR_HINTS

    def on_descendant_focus(self) -> None:
        self._refresh_chrome()

    def action_settings(self) -> None:
        self._set_pane("settings")

    def action_refresh(self) -> None:
        if self.current_pane == "sources" and self.project is not None:
            self._fetch_sources()
        else:
            self.reload_projects()

    def action_theme(self) -> None:
        themes = sorted(self.app.available_themes)
        current = self.app.theme
        index = (themes.index(current) + 1) % len(themes) if current in themes else 0
        self.app.theme = themes[index]
        self.app.notify(f"theme: {themes[index]}")

    def action_help(self) -> None:
        self.app.push_screen(HelpScreen())

    def action_escape(self) -> None:
        if self.previous is not None and self.current_pane == "results":
            query, results, semantic_used = self.previous
            self.previous = None
            self._show_results(query, results, semantic_used)
            return
        if self.query_one("#prompt", Input).has_focus:
            self.query_one("#prompt", Input).value = ""
            self._set_pane(self.current_pane)
        elif self.current_pane != "sources":
            self._set_pane("sources")
        else:
            self.query_one("#projects", ListView).focus()

    def action_quit(self) -> None:
        self.app.exit()

    CSS = """
    #topbar { height: 1; }
    #crumb { width: 1fr; text-style: bold; }
    #scope { width: auto; color: $text-muted; }
    #body { height: 1fr; }
    #side { width: 26; border-right: solid $panel; }
    #side-title { color: $text-muted; text-style: bold; }
    #projects { height: 1fr; }
    #main { width: 1fr; height: 1fr; padding-left: 1; }
    SourcesPane, ResultsPane, SettingsPane { height: 1fr; }
    SettingsPane { overflow-y: auto; }
    #sources-table, #results-table { height: 1fr; }
    #sources-empty, #results-empty { height: 1; color: $text-muted; }
    #prompt { margin-top: 1; }
    #hints { height: 1; color: $text-muted; }
    #roles { height: auto; }
    #roles Select, #roles Input { margin-bottom: 1; }
    #buttons { height: auto; margin-top: 1; }
    #buttons Button { margin-right: 2; }
    #notice { color: $text-muted; padding-top: 1; }
    """
