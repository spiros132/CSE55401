from typing import cast

from textual.widgets import DataTable

from thinkshelf.tui.app import ThinkShelf
from thinkshelf.tui.client import DaemonClient
from thinkshelf.tui.screens.library import LibraryScreen
from thinkshelf.tui.screens.projects import ProjectsScreen
from thinkshelf.tui.widgets.status import status_line, summary

HEALTH = {
    "status": "ok",
    "version": "0.1.0",
    "data_dir": "/tmp/store",
    "remote_enabled": False,
    "models": {
        "embedding": {"configured": False, "reachable": None},
        "small": {
            "configured": True,
            "reachable": True,
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "qwen2.5:3b",
        },
        "large": {
            "configured": True,
            "reachable": False,
            "base_url": "http://127.0.0.1:1234/v1",
            "model": "qwen2.5:14b",
        },
    },
    "source_types": ["paper", "slide_deck", "other"],
}

PROJECTS = [
    {
        "id": "p1",
        "name": "Sparse attention",
        "description": "",
        "created_at": "2026-11-30T10:00:00+00:00",
        "updated_at": "2026-11-30T10:00:00+00:00",
    },
    {
        "id": "p2",
        "name": "Kernel fusion",
        "description": "reading group",
        "created_at": "2026-11-29T10:00:00+00:00",
        "updated_at": "2026-11-29T10:00:00+00:00",
    },
]


def test_status_line_shows_each_model_state():
    rendered = status_line(HEALTH, "running")
    assert "/tmp/store" in rendered
    assert "embedding not configured" in rendered
    assert "reachable · qwen2.5:3b" in rendered
    assert "unreachable" in rendered


def test_status_line_reports_startup_failure():
    assert "uv sync" in status_line(None, "unknown", "daemon did not come up; run uv sync")


def test_summary_marks_scope_and_model_count():
    assert summary(HEALTH).startswith("local · models: 2/3")
    assert summary({**HEALTH, "remote_enabled": True}).startswith("REMOTE")
    assert summary(None) == "connecting…"


class FakeClient:
    def __init__(self) -> None:
        self.sock = None
        self.closed = False

    def health(self) -> dict:
        return HEALTH

    def list_projects(self) -> list[dict]:
        return PROJECTS

    def list_sources(self, project_id: str) -> list[dict]:
        return [
            {
                "id": "s1",
                "name": "paper.pdf",
                "source_type": "paper",
                "status": "indexed",
                "section_count": 12,
                "error": None,
            },
            {
                "id": "s2",
                "name": "broken.pdf",
                "source_type": "paper",
                "status": "failed",
                "section_count": 0,
                "error": "not a readable PDF\nsecond line ignored",
            },
        ]

    def close(self) -> None:
        self.closed = True


async def test_shell_lands_on_the_project_list():
    client = FakeClient()
    app = ThinkShelf(client=cast(DaemonClient, client), autostart=False)
    async with app.run_test(size=(120, 30)) as pilot:
        for _ in range(60):
            await pilot.pause(0.05)
            if app.health and isinstance(app.screen, ProjectsScreen):
                break
        assert app.health == HEALTH
        assert isinstance(app.screen, ProjectsScreen)

        for _ in range(60):
            await pilot.pause(0.05)
            if app.screen.query_one(DataTable).row_count == 2:
                break
        table = app.screen.query_one(DataTable)
        assert table.row_count == 2
        assert table.get_row("p1")[0] == "Sparse attention"
    assert client.closed


async def test_library_renders_statuses_and_errors():
    app = ThinkShelf(client=cast(DaemonClient, FakeClient()), autostart=False)
    async with app.run_test(size=(120, 30)) as pilot:
        for _ in range(60):
            await pilot.pause(0.05)
            if isinstance(app.screen, ProjectsScreen):
                break

        await pilot.press("enter")
        for _ in range(60):
            await pilot.pause(0.05)
            if isinstance(app.screen, LibraryScreen):
                break

        for _ in range(60):
            await pilot.pause(0.05)
            if app.screen.query_one(DataTable).row_count == 2:
                break
        table = app.screen.query_one(DataTable)

        assert isinstance(app.screen, LibraryScreen)
        assert table.row_count == 2
        indexed = table.get_row("s1")
        assert str(indexed[2]) == "indexed"
        assert indexed[4] == ""
        failed = table.get_row("s2")
        assert str(failed[2]) == "failed"
        assert failed[4] == "not a readable PDF"
