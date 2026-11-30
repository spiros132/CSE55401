from typing import cast

from textual.widgets import DataTable, Input

from thinkshelf.tui.app import ThinkShelf
from thinkshelf.tui.client import DaemonClient
from thinkshelf.tui.screens.library import LibraryScreen
from thinkshelf.tui.screens.projects import ProjectsScreen
from thinkshelf.tui.screens.search import SearchScreen
from thinkshelf.tui.screens.settings import SettingsScreen
from thinkshelf.tui.widgets.status import status_line, summary

HEALTH: dict = {
    "status": "ok",
    "version": "0.1.0",
    "data_dir": "/tmp/store",
    "remote_enabled": False,
    "models": {
        "embedding": {"configured": False, "reachable": None, "model_available": None},
        "small": {
            "configured": True,
            "reachable": True,
            "model_available": True,
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "qwen2.5:3b",
        },
        "large": {
            "configured": True,
            "reachable": False,
            "model_available": None,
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
    assert "ready · qwen2.5:3b" in rendered
    assert "unreachable" in rendered


def test_status_line_reports_startup_failure():
    assert "uv sync" in status_line(None, "unknown", "daemon did not come up; run uv sync")


def test_status_line_accepts_a_running_older_daemon():
    older = {
        **HEALTH,
        "models": {
            **HEALTH["models"],
            "small": {
                key: value
                for key, value in HEALTH["models"]["small"].items()
                if key != "model_available"
            },
        },
    }

    assert "reachable, not verified · qwen2.5:3b" in status_line(older, "running")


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

    def search(
        self, project_id: str, query: str, limit: int = 10, source_types: list[str] | None = None
    ) -> dict:
        return {
            "semantic_used": True,
            "results": [
                {
                    "record_id": 1,
                    "source_name": "paper.pdf",
                    "page_no": 4,
                    "excerpt": f"Evidence for {query}",
                    "matched": "both",
                }
            ],
        }

    def get_settings(self) -> dict:
        return {
            "roles": {
                "embedding": None,
                "small": {
                    "base_url": "http://127.0.0.1:11434/v1",
                    "model": "qwen2.5:3b",
                },
                "large": None,
            },
            "remote_enabled": False,
        }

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


async def test_search_screen_shows_cited_result():
    app = ThinkShelf(client=cast(DaemonClient, FakeClient()), autostart=False)
    async with app.run_test(size=(120, 30)) as pilot:
        for _ in range(60):
            await pilot.pause(0.05)
            if isinstance(app.screen, ProjectsScreen):
                break
        await pilot.press("enter", "/")
        await pilot.pause()
        await pilot.press(*"attention", "enter")
        for _ in range(60):
            await pilot.pause(0.05)
            if isinstance(app.screen, SearchScreen) and app.screen.query_one(DataTable).row_count:
                break

        assert isinstance(app.screen, SearchScreen)
        row = app.screen.query_one(DataTable).get_row("1")
        assert row[0] == "paper.pdf"
        assert row[1] == "p. 4"
        assert "attention" in str(row[2])


async def test_settings_loads_models_and_can_be_checked():
    app = ThinkShelf(client=cast(DaemonClient, FakeClient()), autostart=False)
    async with app.run_test(size=(120, 30)) as pilot:
        for _ in range(60):
            await pilot.pause(0.05)
            if isinstance(app.screen, ProjectsScreen):
                break
        await pilot.press("s")
        for _ in range(60):
            await pilot.pause(0.05)
            if isinstance(app.screen, SettingsScreen):
                break
        for _ in range(60):
            await pilot.pause(0.05)
            if app.screen.query_one("#small-model", Input).value:
                break

        assert isinstance(app.screen, SettingsScreen)
        assert app.screen.query_one("#small-model", Input).value == "qwen2.5:3b"
        await pilot.press("c")
        await pilot.pause(0.1)
        assert app.health == HEALTH
