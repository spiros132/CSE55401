"""One-screen workspace: projects at left, one pane in place, one prompt line.

The shell is the composition root: layout, project→sources wiring, search prompt and
chrome. Each pane owns its own rows, keys, hints, CSS and daemon calls (see
``docs/tui.md``).
"""

from __future__ import annotations

from typing import override

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widget import Widget
from textual.widgets import ContentSwitcher, Input, ListView, Static

from thinkshelf.tui.client import DaemonError
from thinkshelf.tui.panes.base import BasePane
from thinkshelf.tui.panes.chat import ChatPane
from thinkshelf.tui.panes.projects import ProjectsPane
from thinkshelf.tui.panes.results import ResultsPane
from thinkshelf.tui.panes.settings import SettingsPane
from thinkshelf.tui.panes.sources import SourcesPane
from thinkshelf.tui.screens.base import BaseScreen
from thinkshelf.tui.screens.help import HelpScreen
from thinkshelf.tui.screens.reader import ReaderScreen
from thinkshelf.tui.widgets.status import summary
from thinkshelf.wire import ProjectOut, RecordDetail, SearchHit

INPUT_HINTS = "enter run · esc cancel"
APP_HINTS = "q quit · c chat · s settings · t theme · ? help · esc back"


class ShellScreen(BaseScreen):
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("slash", "search", "Search"),
        ("g", "related", "Related"),
        ("c", "chat", "Chat"),
        ("s", "settings", "Settings"),
        ("t", "theme", "Theme"),
        ("question_mark", "help", "Help"),
        ("escape", "escape", "Back"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.project: ProjectOut | None = None

    @override
    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static("ThinkShelf", id="crumb")
            yield Static("", id="scope")
        with Horizontal(id="body"):
            yield ProjectsPane(id="side")
            with ContentSwitcher(initial="sources", id="main"):
                yield SourcesPane(id="sources")
                yield ResultsPane(id="results")
                yield SettingsPane(id="settings")
                yield ChatPane(id="chat")
        yield Input(placeholder="Search this project…", id="prompt")
        yield Static("", id="hints")

    def on_mount(self) -> None:
        self.refresh_chrome()
        self.projects_pane.focus_first()

    # --- projects ---------------------------------------------------------

    def on_projects_pane_project_selected(self, event: ProjectsPane.ProjectSelected) -> None:
        self.project = event.project
        self.sources_pane.open_project(event.project)
        self.chat_pane.open_project(event.project)
        self._set_pane("sources")

    def on_projects_pane_projects_changed(self, event: ProjectsPane.ProjectsChanged) -> None:
        if self.project is not None:
            current = next(
                (project for project in event.projects if project["id"] == self.project["id"]),
                None,
            )
            if current is None:
                self.project = None
                self.sources_pane.open_project(None)
                self.chat_pane.open_project(None)
            else:
                self.project = current
        self.refresh_chrome()

    # --- search -----------------------------------------------------------

    def action_search(self) -> None:
        if self.project is None:
            self.app.notify("Open a project first.", severity="warning")
            return
        if self.current_pane == "settings":
            self.app.notify("Leave settings to search.", severity="warning")
            return
        if self.current_pane == "chat":
            self._set_pane("sources")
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
        project = self.project
        if project is None:
            return
        try:
            response = self.app.client.search(project["id"], query)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(
            self._show_results, query, response["results"], response["semantic_used"]
        )

    async def _show_results(self, query: str, results: list[SearchHit], semantic_used: bool) -> None:
        await self.results_pane.show(query, results, semantic_used)
        self._set_pane("results")

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if event.list_view.id == "results-list":
            self.action_open_record()

    def action_open_record(self) -> None:
        record = self.results_pane.selected()
        project = self.project
        if record is not None and project is not None:
            self._get_record(project["id"], int(record["record_id"]))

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
        if self.current_pane != "results":
            return
        record = self.results_pane.selected()
        project = self.project
        if record is None or project is None:
            return
        self._related(project["id"], int(record["record_id"]))

    @work(thread=True, exclusive=True)
    def _related(self, project_id: str, record_id: int) -> None:
        try:
            response = self.app.client.related(project_id, record_id)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show_related, response["results"])

    async def _show_related(self, results: list[SearchHit]) -> None:
        await self.results_pane.show_related(results)
        self._set_pane("results")

    # --- panes and chrome -------------------------------------------------

    @property
    def projects_pane(self) -> ProjectsPane:
        return self.query_one(ProjectsPane)

    @property
    def chat_pane(self) -> ChatPane:
        return self.query_one(ChatPane)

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
        self.query_one("#prompt", Input).display = name not in {"settings", "chat"}
        if name == "sources":
            self.sources_pane.focus_first()
        elif name == "results":
            self.results_pane.focus_first()
        elif name == "chat":
            self.chat_pane.focus_first()
        else:
            self.settings_pane.focus_first()
        self.refresh_chrome()

    def refresh_chrome(self) -> None:
        name = self.project["name"] if self.project is not None else "no project"
        crumb = name
        pane = self.current_pane
        if pane == "results" and self.results_pane.query_text:
            crumb += f'  ›  results “{self.results_pane.query_text}”'
        elif pane == "settings":
            crumb += "  ›  settings"
        elif pane == "chat":
            crumb += "  ›  chat"
        else:
            crumb += "  ›  sources"
        self.query_one("#crumb", Static).update(crumb)
        self.query_one("#scope", Static).update(summary(self.app.health))
        self.query_one("#hints", Static).update(self._hints_for(self.focused))

    def _hints_for(self, widget: Widget | None) -> str:
        if widget is None:
            return ProjectsPane.HINTS
        if widget is self.query_one("#prompt", Input):
            return INPUT_HINTS
        if isinstance(widget, BasePane):
            return widget.HINTS
        for ancestor in widget.ancestors:
            if isinstance(ancestor, BasePane):
                return ancestor.HINTS
        return ProjectsPane.HINTS

    def on_descendant_focus(self) -> None:
        self.refresh_chrome()

    # --- global actions ---------------------------------------------------

    def action_settings(self) -> None:
        self._set_pane("settings")

    def action_chat(self) -> None:
        if self.project is None:
            self.app.notify("Open a project first.", severity="warning")
            return
        self._set_pane("chat")

    def action_theme(self) -> None:
        themes = sorted(self.app.available_themes)
        current = self.app.theme
        index = (themes.index(current) + 1) % len(themes) if current in themes else 0
        self.app.theme = themes[index]
        self.app.notify(f"theme: {themes[index]}")

    def action_help(self) -> None:
        self.app.push_screen(
            HelpScreen(
                [
                    ("Projects", ProjectsPane.HINTS),
                    ("Sources", SourcesPane.HINTS),
                    ("Results", ResultsPane.HINTS),
                    ("Settings", SettingsPane.HINTS),
                    ("Chat", ChatPane.HINTS),
                    ("Search", INPUT_HINTS),
                    ("App", APP_HINTS),
                ]
            )
        )

    async def action_escape(self) -> None:
        prompt = self.query_one("#prompt", Input)
        if prompt.has_focus:
            prompt.value = ""
            self._set_pane(self.current_pane)
            return
        if self.current_pane == "results" and await self.results_pane.back():
            self._set_pane("results")
            return
        if self.current_pane != "sources":
            self._set_pane("sources")
            return
        self.projects_pane.focus_first()

    def action_quit(self) -> None:
        self.app.exit()

    CSS = """
    #topbar { height: 1; }
    #crumb { width: 1fr; text-style: bold; padding: 0 1; }
    #scope { width: auto; color: $text-muted; padding: 0 1; }
    #body { height: 1fr; }
    #main { width: 1fr; height: 1fr; padding: 0 1; }
    #prompt { margin-top: 1; }
    #hints { height: 1; color: $text-muted; padding: 0 1; }
    """
