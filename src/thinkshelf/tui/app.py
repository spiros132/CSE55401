"""Textual app shell: boot, then the projects screen."""

from __future__ import annotations

import httpx2
from textual import work
from textual.app import App

from thinkshelf.tui.client import ClientProtocol, DaemonClient, ensure_daemon
from thinkshelf.tui.screens.base import BaseScreen
from thinkshelf.tui.screens.boot import BootScreen
from thinkshelf.tui.screens.projects import ProjectsScreen
from thinkshelf.wire import HealthOut


class ThinkShelf(App[None]):
    TITLE = "ThinkShelf"
    SUB_TITLE = "local research workspace"
    CSS = """
    Screen {
        padding: 0 0;
    }

    Input {
        height: 1;
        border: none;
        background: $surface;
        padding: 0 1;
    }
    SelectCurrent { border: none; padding: 0 1; }
    Button {
        min-width: 0;
        height: auto;
        border: none;
        background: transparent;
        padding: 0 1;
        text-style: none;
    }
    Button:hover { background: $panel; }

    DataTable { background: transparent; }
    DataTable > .datatable--header {
        background: transparent;
        color: $text-muted;
        text-style: bold;
    }
    DataTable > .datatable--cursor {
        background: $panel;
        color: $foreground;
        text-style: none;
    }

    #topbar { height: 1; }
    #crumb { width: 1fr; text-style: bold; padding: 0 1; }
    #scope { width: auto; color: $text-muted; padding: 0 1; }
    #hints { height: 1; color: $text-muted; padding: 0 1; }

    ToastRack {
        margin-bottom: 0;
    }

    Toast {
        width: 36;
        height: auto;
        padding: 0 1;
        margin-top: 1;
        background: $surface;
    }
    """

    def __init__(
        self, client: ClientProtocol | None = None, autostart: bool = True
    ) -> None:
        super().__init__()
        self.theme = "tokyo-night"
        self.client: ClientProtocol = client or DaemonClient()
        self.autostart = autostart
        self.health: HealthOut | None = None
        self.boot: BootScreen | None = None

    def on_mount(self) -> None:
        self.boot = BootScreen()
        self.push_screen(self.boot)
        self.connect_daemon()

    @work(thread=True, exclusive=True)
    def connect_daemon(self) -> None:
        try:
            daemon = ensure_daemon(self.client.sock) if self.autostart else "running"
            try:
                health = self.client.health()
            except httpx2.HTTPError as exc:
                raise RuntimeError(str(exc)) from exc
        except RuntimeError as exc:
            if self.boot is not None:
                self.call_from_thread(self.boot.show, None, "unknown", str(exc))
            return

        self.call_from_thread(self._on_connected, health, daemon)

    def _on_connected(self, health: HealthOut, daemon: str) -> None:
        self.set_health(health)
        if self.boot is not None:
            self.boot.show(health, daemon)
        if self.screen is self.boot:
            self.switch_screen(ProjectsScreen())

    def set_health(self, health: HealthOut) -> None:
        """One owner for health, so the scope line follows settings saves (FR-24)."""
        self.health = health
        screen = self.screen
        if isinstance(screen, BaseScreen) and screen.is_mounted:
            screen.refresh_chrome()

    def on_unmount(self) -> None:
        self.client.close()


def main() -> None:
    ThinkShelf().run()
