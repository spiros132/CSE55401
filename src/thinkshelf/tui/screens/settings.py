"""Configure the three OpenAI-compatible model roles (FR-19, FR-23, FR-24)."""

from __future__ import annotations

from textual import work
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Button, Footer, Header, Input, Label, Static, Switch

from thinkshelf.tui.client import DaemonError
from thinkshelf.tui.screens.base import BaseScreen
from thinkshelf.tui.widgets.status import StatusBar

ROLE_NAMES = ("embedding", "small", "large")


class SettingsScreen(BaseScreen):
    BINDINGS = [("ctrl+s", "save", "Save"), ("c", "check", "Check"), ("escape", "back", "Back")]

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("Model settings", id="heading")
        yield Static(
            "Project text stays local unless you explicitly enable remote inference.", id="notice"
        )
        with Vertical(id="roles"):
            for role in ROLE_NAMES:
                yield Label(role.capitalize())
                yield Input(
                    placeholder="Base URL, e.g. http://127.0.0.1:11434/v1", id=f"{role}-url"
                )
                yield Input(placeholder="Model name", id=f"{role}-model")
        yield Label("Enable remote providers")
        yield Switch(id="remote")
        yield Button("Save", variant="primary", id="save")
        yield Button("Check models", id="check")
        yield StatusBar()
        yield Footer()

    def on_mount(self) -> None:
        self._load()

    @work(thread=True, exclusive=True)
    def _load(self) -> None:
        try:
            settings = self.app.client.get_settings()
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show, settings)

    def _show(self, settings: dict) -> None:
        for role, config in settings["roles"].items():
            if config:
                self.query_one(f"#{role}-url", Input).value = config["base_url"]
                self.query_one(f"#{role}-model", Input).value = config["model"]
        self.query_one("#remote", Switch).value = settings["remote_enabled"]

    def action_save(self) -> None:
        roles = {}
        for role in ROLE_NAMES:
            base_url = self.query_one(f"#{role}-url", Input).value.strip()
            model = self.query_one(f"#{role}-model", Input).value.strip()
            if base_url or model:
                if not (base_url and model):
                    self.app.notify(f"{role} needs both URL and model", severity="error")
                    return
                roles[role] = {"base_url": base_url, "model": model}
        self._save(roles, self.query_one("#remote", Switch).value)

    @work(thread=True, exclusive=True)
    def _save(self, roles: dict, remote_enabled: bool) -> None:
        try:
            self.app.client.save_settings(roles, remote_enabled)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self.app.notify, "Model settings saved.")

    def action_check(self) -> None:
        self._check()

    @work(thread=True, exclusive=True)
    def _check(self) -> None:
        try:
            health = self.app.client.health()
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show_check, health)

    def _show_check(self, health: dict) -> None:
        self.app.health = health
        states = []
        failed = False
        for role, info in health["models"].items():
            if not info["configured"]:
                states.append(f"{role}: not configured")
            elif not info["reachable"]:
                states.append(f"{role}: endpoint unreachable")
                failed = True
            elif info.get("model_available") is True:
                states.append(f"{role}: ready")
            elif info.get("model_available") is False:
                states.append(f"{role}: model not found")
                failed = True
            else:
                states.append(f"{role}: endpoint reachable, model not verified")
                failed = True
        self.app.notify(
            " · ".join(states), severity="error" if failed else "information", timeout=12
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self.action_save()
        elif event.button.id == "check":
            self.action_check()

    def action_back(self) -> None:
        self.app.pop_screen()

    CSS = """
    #heading { text-style: bold; }
    #notice { color: $text-muted; padding-bottom: 1; }
    #roles { height: 1fr; overflow-y: auto; }
    #roles Input { margin-bottom: 1; }
    Switch, Button { margin-top: 1; }
    """
