"""File picker for adding material, with an optional copy into the project."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TypedDict, override

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, DirectoryTree, Label, Select, Static

from thinkshelf.paths import is_hidden


class AddSourceRequest(TypedDict):
    path: str
    source_type: str
    copy: bool


class SourceTree(DirectoryTree):
    """Folders plus the file types the daemon can extract."""

    def __init__(self, path: str | Path, extensions: Sequence[str], id: str) -> None:
        super().__init__(path, id=id)
        self._extensions = {extension.lower() for extension in extensions}

    @override
    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        return [
            path
            for path in paths
            if not is_hidden(path)
            and (path.is_dir() or path.suffix.lower() in self._extensions)
        ]


class AddSourceScreen(ModalScreen[AddSourceRequest | None]):
    """Pick a file or folder; Enter on either one adds it."""

    BINDINGS = [("escape", "cancel", "Cancel")]
    CSS = """
    AddSourceScreen {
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
    #dialog .hint { color: $text-muted; }
    #tree { height: 1fr; }
    .buttons { height: auto; align-horizontal: right; padding-top: 1; }
    """

    def __init__(
        self,
        source_types: Sequence[str],
        extensions: Sequence[str],
        root: Path | None = None,
    ) -> None:
        super().__init__()
        self._source_types = source_types
        self._extensions = extensions
        self._root = root or Path.home()

    @override
    def compose(self) -> ComposeResult:
        yield Vertical(
            Label("Add material", classes="title"),
            Static(
                "enter adds the highlighted file or folder · → expands a folder · "
                "only supported files are shown",
                classes="hint",
            ),
            SourceTree(self._root, self._extensions, id="tree"),
            Select(
                [(name.replace("_", " "), name) for name in self._source_types],
                value=self._source_types[0],
                allow_blank=False,
                id="source-type",
            ),
            Checkbox("Copy into project", value=False, id="copy"),
            Horizontal(Button("Cancel", id="cancel"), classes="buttons"),
            id="dialog",
        )

    def on_mount(self) -> None:
        self.query_one(SourceTree).focus()

    def on_directory_tree_file_selected(
        self, event: DirectoryTree.FileSelected
    ) -> None:
        self._submit(event.path)

    def on_directory_tree_directory_selected(
        self, event: DirectoryTree.DirectorySelected
    ) -> None:
        if event.path == self._root:
            self.notify("Open a folder and pick one inside it.", severity="warning")
            return
        self._submit(event.path)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def _submit(self, path: Path) -> None:
        chosen = self.query_one(Select).value
        source_type = str(chosen) if chosen is not None else self._source_types[0]
        self.dismiss(
            {
                "path": str(path),
                "source_type": source_type,
                "copy": self.query_one(Checkbox).value,
            }
        )
