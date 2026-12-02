"""Modal prompts: one text field, optionally one dropdown."""

from __future__ import annotations

from typing import TypedDict, override

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Button, Input, Label, Select, Static


class PromptResult(TypedDict):
    value: str
    option: str | None


class PromptScreen(ModalScreen[PromptResult | None]):
    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(
        self,
        title: str,
        *,
        label: str = "Name",
        value: str = "",
        options: list[tuple[str, str]] | None = None,
        hint: str = "",
    ) -> None:
        super().__init__()
        self._title = title
        self._label = label
        self._value = value
        self._options = options
        self._hint = hint

    @override
    def compose(self) -> ComposeResult:
        fields: list[Widget] = [Label(self._title, classes="title")]
        if self._hint:
            fields.append(Static(self._hint, classes="hint"))
        fields.append(Label(self._label))
        fields.append(Input(value=self._value, id="value"))
        if self._options is not None and len(self._options) > 0:
            fields.append(
                Select(
                    [(label, value) for label, value in self._options],
                    value=self._options[0][1],
                    allow_blank=False,
                    id="option",
                )
            )
        fields.append(
            Horizontal(
                Button("Cancel", id="cancel"),
                Button("OK", id="ok", variant="primary"),
                classes="buttons",
            )
        )
        yield Vertical(*fields, id="dialog")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self) -> None:
        self._submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self._submit()
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def _submit(self) -> None:
        text = self.query_one(Input).value.strip()
        if not text:
            return
        option: str | None = None
        if self._options is not None and len(self._options) > 0:
            chosen = self.query_one(Select).value
            option = str(chosen) if chosen is not None else None
        self.dismiss({"value": text, "option": option})

    CSS = """
    #dialog {
        width: 70;
        height: auto;
        padding: 1 2;
        border: round $primary;
        background: $surface;
    }
    #dialog .title { text-style: bold; }
    #dialog .hint { color: $text-muted; }
    .buttons { height: auto; align-horizontal: right; padding-top: 1; }
    .buttons Button { margin-left: 2; }
    """
