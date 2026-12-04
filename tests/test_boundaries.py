"""§1 boundary rule: the TUI talks to the daemon, never to the core."""

import ast
from pathlib import Path

TUI = Path(__file__).resolve().parents[1] / "src" / "thinkshelf" / "tui"


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            names.add(node.module)
    return names


def test_tui_does_not_import_core():
    offenders = {
        path.name: sorted(
            name
            for name in imported_modules(path)
            if name.startswith("thinkshelf.core")
        )
        for path in TUI.rglob("*.py")
    }
    assert {name: mods for name, mods in offenders.items() if mods} == {}
