"""Root screen: shows connection state and retries the daemon."""

from __future__ import annotations

from typing import override

from textual.app import ComposeResult
from textual.widgets import Footer, Header, Static

from thinkshelf.tui.screens.base import BaseScreen
from thinkshelf.tui.widgets.status import status_line
from thinkshelf.wire import HealthOut


class BootScreen(BaseScreen):
    BINDINGS = [("r", "retry", "Retry")]

    @override
    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("daemon    starting…", id="status")
        yield Footer()

    def show(
        self, health: HealthOut | None, daemon: str = "running", error: str | None = None
    ) -> None:
        self.query_one("#status", Static).update(status_line(health, daemon, error))

    def action_retry(self) -> None:
        self.query_one("#status", Static).update("daemon    starting…")
        self.app.connect_daemon()

    CSS = """
    #status { border: round $primary; padding: 1 2; height: auto; }
    """
