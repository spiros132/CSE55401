"""Project list (FR-1): create, rename, delete, open."""

from __future__ import annotations

from textual import work
from textual.app import ComposeResult
from textual.widgets import DataTable, Footer, Header, Static

from thinkshelf.tui.client import DaemonError
from thinkshelf.tui.screens.base import BaseScreen
from thinkshelf.tui.screens.dialogs import PromptScreen
from thinkshelf.tui.screens.library import LibraryScreen
from thinkshelf.tui.widgets.status import StatusBar


class ProjectsScreen(BaseScreen):
    BINDINGS = [
        ("n", "new_project", "New"),
        ("e", "rename_project", "Rename"),
        ("d", "delete_project", "Delete"),
        ("r", "reload", "Refresh"),
        ("s", "settings", "Settings"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.projects: list[dict] = []

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("Projects", id="heading")
        yield DataTable(id="projects", cursor_type="row")
        yield Static("n new · e rename · d delete · enter open · s settings · r refresh", id="hint")
        yield StatusBar()
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("Name", "Description", "Created")
        self.reload()

    @work(thread=True, exclusive=True)
    def reload(self) -> None:
        try:
            projects = self.app.client.list_projects()
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show, projects)

    def _show(self, projects: list[dict]) -> None:
        self.projects = projects
        table = self.query_one(DataTable)
        cursor = table.cursor_row
        table.clear()
        for project in projects:
            table.add_row(
                project["name"],
                project["description"] or "—",
                project["created_at"][:10],
                key=project["id"],
            )
        if projects:
            table.move_cursor(row=min(cursor, len(projects) - 1))

    def _selected(self) -> dict | None:
        table = self.query_one(DataTable)
        if not self.projects or table.cursor_row >= len(self.projects):
            return None
        return self.projects[table.cursor_row]

    def _ask(self, title: str, label: str, value: str, on_ok) -> None:
        def handle(result: dict | None) -> None:
            if result:
                on_ok(result["value"])

        self.app.push_screen(PromptScreen(title, label=label, value=value), handle)

    def action_new_project(self) -> None:
        self._ask("New project", "Project name", "", self._create)

    def action_settings(self) -> None:
        from thinkshelf.tui.screens.settings import SettingsScreen

        self.app.push_screen(SettingsScreen())

    @work(thread=True, exclusive=True)
    def _create(self, name: str) -> None:
        try:
            self.app.client.create_project(name)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self.reload)

    def action_rename_project(self) -> None:
        project = self._selected()
        if project:
            self._ask("Rename project", "Project name", project["name"], self._rename(project))

    def _rename(self, project: dict):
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
        self.app.call_from_thread(self.reload)

    def action_delete_project(self) -> None:
        project = self._selected()
        if project:
            self._ask(
                "Delete project",
                f"Type the name to confirm: {project['name']}",
                "",
                self._delete(project),
            )

    def _delete(self, project: dict):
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
        self.app.call_from_thread(self.reload)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        for project in self.projects:
            if project["id"] == event.row_key.value:
                self.app.push_screen(LibraryScreen(project))
                return

    CSS = """
    #heading { text-style: bold; padding-bottom: 1; }
    #projects { height: 1fr; }
    #hint { color: $text-muted; }
    """
