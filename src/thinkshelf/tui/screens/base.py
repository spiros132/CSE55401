"""Screen base: typed ``.app``, shared chrome (topbar, hints) and app-wide keys.

Workspace screens compose their own content between ``topbar()`` and
``hints_line()``, override ``crumb()`` and ``HINTS``, and inherit the chrome
refresh, the app-wide keys (``q``, ``t``, ``?``, help) and the help overlay.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, cast, override

from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen, Screen
from textual.widget import Widget
from textual.widgets import Input, Static

from thinkshelf.tui.widgets.status import summary

if TYPE_CHECKING:
    from thinkshelf.tui.app import ThinkShelf

INPUT_HINTS = "enter run · esc cancel"


class BaseModal[ResultT](ModalScreen[ResultT]):
    """A popup centered on the screen inside a bordered box (``#dialog``).

    Subclasses compose their content through ``self.dialog(...)`` and size the box
    with their own ``CSS`` (subclass CSS overrides the shared defaults below).
    """

    DEFAULT_CSS = """
    BaseModal {
        align: center middle;
    }

    #dialog {
        height: auto;
        border: solid $panel;
        background: $surface;
        padding: 1 1;
    }
    #dialog .title { text-style: bold; }
    #dialog .hint { color: $text-muted; }
    #dialog .buttons { height: auto; align-horizontal: right; padding-top: 1; }
    #dialog .buttons Button { margin-left: 1; }
    """

    def dialog(self, *content: Widget) -> Vertical:
        """The bordered popup box; subclass CSS sizes it."""
        return Vertical(*content, id="dialog")


class BaseScreen(Screen[None]):
    """A workspace screen with the topbar, the hints line and app-wide keys."""

    HINTS: ClassVar[str] = ""
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("t", "theme", "Theme"),
        ("question_mark", "help", "Help"),
    ]

    @property
    @override
    def app(self) -> ThinkShelf:
        return cast("ThinkShelf", super().app)

    # --- chrome pieces a screen composes into its own layout ---------------

    def topbar(self, crumb: str) -> Horizontal:
        return Horizontal(
            Static(crumb, id="crumb"),
            Static("", id="scope"),
            id="topbar",
        )

    def hints_line(self) -> Static:
        return Static("", id="hints")

    def crumb(self) -> str:
        """The breadcrumb text; screens with dynamic state override this."""
        return "ThinkShelf"

    # --- chrome refresh ----------------------------------------------------

    def refresh_chrome(self) -> None:
        """Update crumb/scope/hints; a no-op on screens without chrome."""
        try:
            self.query_one("#crumb", Static).update(self.crumb())
            self.query_one("#scope", Static).update(summary(self.app.health))
            self.query_one("#hints", Static).update(self._hints_for(self.focused))
        except Exception:  # modal screens mount no chrome
            return

    def _hints_for(self, widget: Widget | None) -> str:
        if isinstance(widget, Input) and widget.id == "prompt":
            return INPUT_HINTS
        return self.HINTS

    def on_mount(self) -> None:
        self.refresh_chrome()

    def on_descendant_focus(self) -> None:
        self.refresh_chrome()

    # --- app-wide actions --------------------------------------------------

    def action_quit(self) -> None:
        self.app.exit()

    def action_theme(self) -> None:
        themes = sorted(self.app.available_themes)
        current = self.app.theme
        index = (themes.index(current) + 1) % len(themes) if current in themes else 0
        self.app.theme = themes[index]
        self.app.notify(f"theme: {themes[index]}")

    def action_settings(self) -> None:
        from thinkshelf.tui.screens.modals.settings import SettingsScreen

        self.app.push_screen(SettingsScreen())

    def action_help(self) -> None:
        # Local imports: every screen imports this base, so top-level imports cycle.
        from thinkshelf.tui.screens.chat import ChatScreen
        from thinkshelf.tui.screens.modals.help import HelpScreen
        from thinkshelf.tui.screens.modals.settings import SettingsScreen
        from thinkshelf.tui.screens.project import ProjectScreen
        from thinkshelf.tui.screens.projects import ProjectsScreen
        from thinkshelf.tui.screens.results import ResultsScreen

        self.app.push_screen(
            HelpScreen(
                [
                    ("Projects", ProjectsScreen.HINTS),
                    ("Project", ProjectScreen.HINTS),
                    ("Results", ResultsScreen.HINTS),
                    ("Chat", ChatScreen.HINTS),
                    ("Settings", SettingsScreen.HINTS),
                    ("Search", INPUT_HINTS),
                ]
            )
        )

    CSS = """
    """
