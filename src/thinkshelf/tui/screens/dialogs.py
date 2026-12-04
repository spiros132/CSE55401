"""Modal text prompts and yes/no confirmations."""

from __future__ import annotations

from typing import override

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static


class ConfirmScreen(ModalScreen[bool]):
    """A yes/no question for destructive actions that need no typed confirmation."""

    BINDINGS = [("escape", "cancel", "Cancel")]
    CSS = """
    #dialog {
        width: 50;
        height: auto;
        border: solid $panel;
        background: $surface;
    }
    #dialog .title { text-style: bold; }
    #dialog .hint { color: $text-muted; }
    .buttons { height: auto; align-horizontal: right; padding-top: 1; }
    .buttons Button { margin-left: 1; }
    """

    def __init__(self, title: str, message: str, ok: str = "Remove") -> None:
        super().__init__()
        self._title = title
        self._message = message
        self._ok = ok

    @override
    def compose(self) -> ComposeResult:
        yield Vertical(
            Label(self._title, classes="title"),
            Static(self._message, classes="hint"),
            Horizontal(
                Button("Cancel", id="cancel"),
                Button(self._ok, id="ok", variant="error"),
                classes="buttons",
            ),
            id="dialog",
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "ok")

    def action_cancel(self) -> None:
        self.dismiss(False)


class PromptScreen(ModalScreen[str | None]):
    BINDINGS = [("escape", "cancel", "Cancel")]

    CSS = """
    PromptScreen {
        align: center middle;
    }

    #dialog {
        width: 60;
        height: auto;
        padding: 0 1;
        border: solid $panel;
        background: $surface;
    }
    #dialog .title { text-style: bold; }
    .buttons {
        height: auto;
        align-horizontal: right;
        padding-top: 1;
    }

    """

    def __init__(self, title: str, *, label: str = "Name", value: str = "") -> None:
        super().__init__()
        self._title = title
        self._label = label
        self._value = value

    @override
    def compose(self) -> ComposeResult:
        yield Vertical(
            Label(self._title, classes="title"),
            Label(self._label),
            Input(value=self._value, id="value"),
            Horizontal(
                Button("Cancel", id="cancel"),
                Button("OK", id="ok", variant="primary"),
                classes="buttons",
            ),
            id="dialog",
        )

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
        if text:
            self.dismiss(text)

