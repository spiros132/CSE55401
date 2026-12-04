"""Model roles as a modal: discovered models, manual fallback (FR-19, FR-24)."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, cast, override

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static

from thinkshelf.tui.client import DaemonError
from thinkshelf.wire import HealthOut, ProviderModel, ProvidersOut, Role, SettingsOut

if TYPE_CHECKING:
    from thinkshelf.tui.app import ThinkShelf

ROLE_NAMES: tuple[Role, ...] = ("embedding", "chat")
MANUAL = "manual"


class SettingsScreen(ModalScreen[None]):
    """Configured in the middle of whatever screen opened it; esc dismisses."""

    BINDINGS = [
        ("ctrl+s", "save", "Save"),
        ("c", "check", "Check"),
        ("r", "rescan", "Rescan"),
        ("escape", "dismiss", "Close"),
    ]
    HINTS: ClassVar[str] = "tab fields · ctrl+s save · c check · r rescan · esc close"
    CSS = """
    SettingsScreen {
        align: center middle;
    }

    #dialog {
        width: 70%;
        height: 80%;
        padding: 1 1;
        border: solid $panel;
        background: $surface;
    }
    #dialog .title { text-style: bold; }
    #roles { height: auto; }
    #roles Select { margin-bottom: 1; }
    #roles Label { padding: 0 1; }
    #buttons { height: auto; margin-top: 1; }
    #settings-hints { color: $text-muted; padding-top: 1; }
    """

    _info: ProvidersOut = {
        "providers": [],
        "roles": {"embedding": [], "chat": []},
    }

    @property
    @override
    def app(self) -> ThinkShelf:
        return cast("ThinkShelf", super().app)

    @override
    def compose(self) -> ComposeResult:
        yield Vertical(
            Label("Model settings", classes="title"),
            Vertical(
                *(
                    part
                    for role in ROLE_NAMES
                    for part in (
                        Label(role.capitalize(), id=f"{role}-label"),
                        Select(
                            [("Manual…", MANUAL)],
                            prompt="Choose a model",
                            allow_blank=True,
                            type_to_search=False,
                            id=f"{role}-pick",
                        ),
                        Input(
                            placeholder="Base URL, e.g. http://127.0.0.1:11434/v1",
                            id=f"{role}-url",
                            disabled=True,
                        ),
                        Input(placeholder="Model name", id=f"{role}-model", disabled=True),
                    )
                ),
                id="roles",
            ),
            Horizontal(
                Button("Save", variant="primary", id="save"),
                Button("Check models", id="check"),
                Button("Rescan providers", id="rescan"),
                id="buttons",
            ),
            Static(self.HINTS, id="settings-hints"),
            id="dialog",
        )

    def on_mount(self) -> None:
        self.query_one(f"#{ROLE_NAMES[0]}-pick", Select).focus()
        self._load()

    @work(thread=True, exclusive=True)
    def _load(self) -> None:
        try:
            settings = self.app.client.get_settings()
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        info = self._providers()
        self.app.call_from_thread(self._show, info, settings)

    def _providers(self) -> ProvidersOut:
        """Discovery is optional: a daemon without it still leaves manual entry working."""
        try:
            return self.app.client.get_providers()
        except DaemonError as exc:
            self.app.call_from_thread(
                self.app.notify,
                f"model discovery unavailable: {exc}",
                severity="warning",
            )
            return {
                "providers": [],
                "roles": {"embedding": [], "chat": []},
            }

    def _show(self, info: ProvidersOut, settings: SettingsOut) -> None:
        self._info = info
        for role in ROLE_NAMES:
            saved = settings["roles"].get(role)
            wanted = None
            if saved is not None:
                self.query_one(f"#{role}-url", Input).value = saved["base_url"]
                self.query_one(f"#{role}-model", Input).value = saved["model"]
                wanted = (saved["base_url"], saved["model"])
            self._fill(role, wanted)

    def _options(self, role: Role) -> list[tuple[str, object]]:
        options: list[tuple[str, object]] = []
        for model in self._info["roles"].get(role, []):
            label = self._label(model)
            options.append((label, (model["base_url"], model["model"])))
        return [*options, ("Manual…", MANUAL)]

    @staticmethod
    def _label(model: ProviderModel) -> str:
        label = f"{model['provider']} · {model['model']}"
        if model["vision"]:
            label += " · vision"
        if model["loaded"] is False:
            label += " · not loaded"
        return label

    def _fill(self, role: Role, wanted: object) -> None:
        """Rebuild one role's choices, keeping a selection the providers still offer."""
        select = self.query_one(f"#{role}-pick", Select)
        options = self._options(role)
        select.set_options(options)
        values = [value for _, value in options]
        if wanted in values:
            select.value = wanted
        elif any(
            self.query_one(f"#{role}-{field}", Input).value
            for field in ("url", "model")
        ):
            select.value = MANUAL
        else:
            select.clear()
        self._sync(role)

    def _sync(self, role: str) -> None:
        choice = self.query_one(f"#{role}-pick", Select).value
        manual = choice == MANUAL
        url = self.query_one(f"#{role}-url", Input)
        model = self.query_one(f"#{role}-model", Input)
        if isinstance(choice, tuple):
            url.value, model.value = choice
        url.disabled = model.disabled = not manual
        url.display = model.display = manual

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id and event.select.id.endswith("-pick"):
            self._sync(event.select.id.removesuffix("-pick"))

    def action_rescan(self) -> None:
        self._rescan()

    @work(thread=True, exclusive=True)
    def _rescan(self) -> None:
        try:
            info = self.app.client.get_providers()
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._refresh, info)

    def _refresh(self, info: ProvidersOut) -> None:
        self._info = info
        for role in ROLE_NAMES:
            self._fill(role, self.query_one(f"#{role}-pick", Select).value)
        self.app.notify("Providers rescanned.")

    def _chosen(self, role: Role) -> dict[str, str] | None:
        choice = self.query_one(f"#{role}-pick", Select).value
        if isinstance(choice, tuple):
            base_url, model = choice
            return {"base_url": base_url, "model": model}
        if choice != MANUAL:
            return None
        base_url = self.query_one(f"#{role}-url", Input).value.strip()
        model = self.query_one(f"#{role}-model", Input).value.strip()
        if base_url and model:
            return {"base_url": base_url, "model": model}
        if base_url or model:
            raise ValueError(f"{role} needs both URL and model")
        return None

    def action_save(self) -> None:
        roles: dict[str, dict[str, str]] = {}
        try:
            for role in ROLE_NAMES:
                if (chosen := self._chosen(role)) is not None:
                    roles[role] = chosen
        except ValueError as exc:
            self.app.notify(str(exc), severity="error")
            return
        self._save(roles)

    @work(thread=True, exclusive=True)
    def _save(self, roles: dict[str, dict[str, str]]) -> None:
        try:
            self.app.client.save_settings(roles)
            health = self.app.client.health()
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self.app.set_health, health)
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

    def _show_check(self, health: HealthOut) -> None:
        self.app.set_health(health)
        states = []
        failed = False
        for role, info in health["models"].items():
            if not info["configured"]:
                states.append(f"{role}: not configured")
            elif info["reachable"] is not True:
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
            "\n".join(states),
            severity="error" if failed else "information",
            timeout=5,
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self.action_save()
        elif event.button.id == "check":
            self.action_check()
        elif event.button.id == "rescan":
            self.action_rescan()
