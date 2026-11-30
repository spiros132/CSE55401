"""Textual app shell: boot, then the project list."""

from __future__ import annotations

import httpx2
from textual import work
from textual.app import App

from thinkshelf.tui.client import DaemonClient, ensure_daemon
from thinkshelf.tui.screens.boot import BootScreen
from thinkshelf.tui.screens.projects import ProjectsScreen


class ThinkShelf(App):
    TITLE = "ThinkShelf"
    SUB_TITLE = "local research workspace"
    BINDINGS = [("q", "quit", "Quit")]
    SCREENS = {"boot": BootScreen, "projects": ProjectsScreen}
    CSS = """
    Screen { padding: 1 2; }
    """

    def __init__(self, client: DaemonClient | None = None, autostart: bool = True) -> None:
        super().__init__()
        self.client = client or DaemonClient()
        self.autostart = autostart
        self.health: dict | None = None

    def on_mount(self) -> None:
        self.push_screen("boot")
        self.connect_daemon()

    @work(thread=True, exclusive=True)
    def connect_daemon(self) -> None:
        boot = self.get_screen("boot")
        try:
            daemon = ensure_daemon(self.client.sock) if self.autostart else "running"
            try:
                health = self.client.health()
            except httpx2.HTTPError as exc:
                raise RuntimeError(str(exc)) from exc
        except RuntimeError as exc:
            if isinstance(boot, BootScreen):
                self.call_from_thread(boot.show, None, "unknown", str(exc))
            return

        self.call_from_thread(self._on_connected, health, daemon)

    def _on_connected(self, health: dict, daemon: str) -> None:
        self.health = health
        boot = self.get_screen("boot")
        if isinstance(boot, BootScreen):
            boot.show(health, daemon)
        if isinstance(self.screen, BootScreen):
            self.switch_screen("projects")

    def on_unmount(self) -> None:
        self.client.close()


def main() -> None:
    ThinkShelf().run()
