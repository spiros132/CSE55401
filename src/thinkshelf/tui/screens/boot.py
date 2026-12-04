"""Root screen: shows connection state and retries the daemon."""

from __future__ import annotations

from typing import override

from textual.app import ComposeResult
from textual.widgets import Static

from thinkshelf.tui.screens.base import BaseScreen
from thinkshelf.tui.widgets.status import status_line
from thinkshelf.wire import HealthOut


class BootScreen(BaseScreen):
    BINDINGS = [("r", "retry", "Retry")]

    @override
    def compose(self) -> ComposeResult:
        yield Static("ThinkShelf", id="boot-title")
        yield Static("daemon    starting…", id="status")
        yield Static("r retry", id="boot-keys")

    def show(
        self,
        health: HealthOut | None,
        daemon: str = "running",
        error: str | None = None,
    ) -> None:
        self.query_one("#status", Static).update(status_line(health, daemon, error))

    def action_retry(self) -> None:
        self.query_one("#status", Static).update("daemon    starting…")
        self.app.connect_daemon()

    CSS = """
    #boot-title { text-style: bold; padding: 0 1; }
    #status { height: auto; padding: 0 1; }
    #boot-keys { color: $text-muted; padding: 0 1; }
    """
