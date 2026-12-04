"""Project sidebar: list, selection, create, rename, delete (FR-1, FR-2)."""

from __future__ import annotations

from collections.abc import Callable
from typing import ClassVar, override

from textual import work
from textual.app import ComposeResult
from textual.message import Message
from textual.widgets import Label, ListItem, ListView, Static

from thinkshelf.tui.client import DaemonError
from thinkshelf.tui.panes.base import BasePane
from thinkshelf.tui.screens.dialogs import PromptScreen
from thinkshelf.wire import ProjectOut


class ProjectsPane(BasePane):
    BINDINGS = [
        ("n", "new_project", "New"),
        ("e", "rename_project", "Rename"),
        ("d", "delete_project", "Delete"),
        ("r", "reload", "Refresh"),
    ]
    HINTS: ClassVar[str] = (
        "enter open · n new · e rename · d delete · r refresh · / search · s settings · ? help"
    )

    class ProjectSelected(Message):
        def __init__(self, project: ProjectOut) -> None:
            super().__init__()
            self.project = project

    class ProjectsChanged(Message):
        def __init__(self, projects: list[ProjectOut]) -> None:
            super().__init__()
            self.projects = projects

    projects: list[ProjectOut] = []

    @override
    def compose(self) -> ComposeResult:
        yield Static("Projects", id="projects-title")
        yield ListView(id="projects")

    def on_mount(self) -> None:
        self.reload()

    @work(thread=True, exclusive=True)
    def reload(self) -> None:
        try:
            projects = self.app.client.list_projects()
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show, projects)

    def _show(self, projects: list[ProjectOut]) -> None:
        self.projects = projects
        view = self.query_one("#projects", ListView)
        index = view.index
        view.clear()
        view.extend(ListItem(Label(project["name"])) for project in projects)
        if projects:
            view.index = min(index or 0, len(projects) - 1)
        self.post_message(self.ProjectsChanged(projects))

    def selected(self) -> ProjectOut | None:
        index = self.query_one("#projects", ListView).index
        if index is None or not (0 <= index < len(self.projects)):
            return None
        return self.projects[index]

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if event.list_view.id == "projects":
            project = self.selected()
            if project is not None:
                self.post_message(self.ProjectSelected(project))

    @override
    def focus_first(self) -> None:
        self.query_one("#projects", ListView).focus()

    def action_reload(self) -> None:
        self.reload()

    def action_new_project(self) -> None:
        self._ask("New project", "Project name", "", self._create)

    def action_rename_project(self) -> None:
        project = self.selected()
        if project is not None:
            self._ask("Rename project", "Project name", project["name"], self._rename(project))

    def action_delete_project(self) -> None:
        project = self.selected()
        if project is not None:
            self._ask(
                "Delete project",
                f"Type the name to confirm: {project['name']}",
                "",
                self._delete(project),
            )

    def _ask(
        self, title: str, label: str, value: str, on_ok: Callable[[str], object]
    ) -> None:
        def handle(result: str | None) -> None:
            if result is not None:
                on_ok(result)

        self.app.push_screen(PromptScreen(title, label=label, value=value), handle)

    @work(thread=True, exclusive=True)
    def _create(self, name: str) -> None:
        try:
            self.app.client.create_project(name)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self.reload)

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
        self.app.call_from_thread(self.reload)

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
        self.app.call_from_thread(self.reload)

    DEFAULT_CSS = """
    ProjectsPane {
        width: 26;
        height: 1fr;
        layout: vertical;
        border-right: solid $panel;
    }
    #projects-title { color: $text-muted; text-style: bold; padding: 0 1; }
    #projects { height: 1fr; }
    #projects > ListItem { padding: 0 1; }
    """
