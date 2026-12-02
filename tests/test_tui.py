from pathlib import Path
from typing import cast, override

from textual.pilot import Pilot
from textual.widgets import DataTable, Input, Label, ListView, Select, Static

from thinkshelf.tui.app import ThinkShelf
from thinkshelf.tui.panes.settings import MANUAL
from thinkshelf.tui.screens.shell import ShellScreen
from thinkshelf.tui.widgets.status import status_line, summary
from thinkshelf.wire import (
    AddSourcesOut,
    HealthOut,
    ProjectOut,
    ProvidersOut,
    RelatedOut,
    SearchOut,
    SettingsOut,
    SourceOut,
)

HEALTH: HealthOut = {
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

PROJECTS: list[ProjectOut] = [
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


SOURCES: list[SourceOut] = [
    {
        "id": "s1",
        "path": "/tmp/paper.pdf",
        "name": "paper.pdf",
        "source_type": "paper",
        "sha256": "a" * 64,
        "size": 1024,
        "mtime": 1.0,
        "extractor_version": "1",
        "status": "indexed",
        "error": None,
        "section_count": 12,
        "imported_at": "2026-11-30T10:00:00+00:00",
    },
    {
        "id": "s2",
        "path": "/tmp/broken.pdf",
        "name": "broken.pdf",
        "source_type": "paper",
        "sha256": "b" * 64,
        "size": 1024,
        "mtime": 1.0,
        "extractor_version": "1",
        "status": "failed",
        "error": "not a readable PDF\nsecond line ignored",
        "section_count": 0,
        "imported_at": "2026-11-30T10:00:00+00:00",
    },
]

PROVIDERS: ProvidersOut = {
    "providers": [{"name": "LM Studio", "reachable": True, "error": None}],
    "roles": {
        "embedding": [
            {
                "provider": "LM Studio",
                "base_url": "http://127.0.0.1:1234/v1",
                "model": "text-embedding-nomic",
                "type": "embedding",
                "vision": False,
                "loaded": False,
            }
        ],
        "small": [
            {
                "provider": "Ollama",
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "qwen2.5:3b",
                "type": "llm",
                "vision": False,
                "loaded": None,
            }
        ],
        "large": [
            {
                "provider": "LM Studio",
                "base_url": "http://127.0.0.1:1234/v1",
                "model": "qwen2.5:14b",
                "type": "llm",
                "vision": True,
                "loaded": True,
            }
        ],
    },
}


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

    assert "reachable, not verified · qwen2.5:3b" in status_line(cast(HealthOut, older), "running")


def test_summary_marks_scope_and_model_count():
    assert summary(HEALTH).startswith("local · models: 2/3")
    assert summary({**HEALTH, "remote_enabled": True}).startswith("REMOTE")
    assert summary(None) == "connecting…"


class FakeClient:
    def __init__(self) -> None:
        self.sock: Path | None = None
        self.closed = False

    def health(self) -> HealthOut:
        return HEALTH

    def list_projects(self) -> list[ProjectOut]:
        return PROJECTS

    def create_project(self, name: str, description: str = "") -> ProjectOut:
        return PROJECTS[0]

    def rename_project(self, project_id: str, name: str) -> ProjectOut:
        return PROJECTS[0]

    def delete_project(self, project_id: str) -> None:
        pass

    def list_sources(self, project_id: str) -> list[SourceOut]:
        return SOURCES

    def search(
        self, project_id: str, query: str, limit: int = 10, source_types: list[str] | None = None
    ) -> SearchOut:
        return {
            "semantic_used": True,
            "results": [
                {
                    "record_id": 1,
                    "source_id": "s1",
                    "source_name": "paper.pdf",
                    "source_type": "paper",
                    "path": "/tmp/paper.pdf",
                    "page_no": 4,
                    "title": "Attention",
                    "summary": f"Evidence for {query}",
                    "excerpt": f"Evidence for {query}",
                    "model": "stub-small",
                    "score": 0.5,
                    "matched": "both",
                }
            ],
        }

    def get_settings(self) -> SettingsOut:
        return {
            "roles": {
                "embedding": None,
                "small": {
                    "base_url": "http://127.0.0.1:11434/v1",
                    "model": "qwen2.5:3b",
                    "api_key_env": None,
                },
                "large": None,
            },
            "remote_enabled": False,
        }

    def get_providers(self) -> ProvidersOut:
        return PROVIDERS

    def save_settings(
        self, roles: dict[str, dict[str, str]], remote_enabled: bool = False
    ) -> SettingsOut:
        return self.get_settings()

    def add_sources(self, project_id: str, paths: list[str], source_type: str) -> AddSourcesOut:
        return {"added": [], "skipped": [], "rejected": []}

    def retry_source(self, project_id: str, source_id: str) -> SourceOut:
        return SOURCES[0]

    def related(self, project_id: str, record_id: int) -> RelatedOut:
        return {
            "results": [
                {
                    "record_id": 2,
                    "source_id": "s2",
                    "source_name": "notes.pdf",
                    "source_type": "personal_note",
                    "path": "/tmp/notes.pdf",
                    "page_no": None,
                    "title": "Attention notes",
                    "summary": "Notes on attention",
                    "excerpt": "shares concepts: attention, memory",
                    "model": "stub-small",
                    "score": 0.5,
                    "matched": "graph",
                }
            ]
        }

    def close(self) -> None:
        self.closed = True


async def open_shell(app: ThinkShelf, pilot: Pilot[None]) -> ShellScreen:
    for _ in range(60):
        await pilot.pause(0.05)
        if app.health and isinstance(app.screen, ShellScreen):
            break
    screen = app.screen
    assert isinstance(screen, ShellScreen)
    for _ in range(60):
        await pilot.pause(0.05)
        if screen.query_one("#projects", ListView).children:
            break
    return screen


async def open_project(app: ThinkShelf, pilot: Pilot[None], screen: ShellScreen) -> None:
    await pilot.press("enter")
    for _ in range(60):
        await pilot.pause(0.05)
        if screen.query_one("#sources-table", DataTable).row_count:
            break


async def test_shell_lands_on_the_project_list():
    client = FakeClient()
    app = ThinkShelf(client=client, autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        screen = await open_shell(app, pilot)

        view = screen.query_one("#projects", ListView)
        assert [item.query_one(Label).content for item in view.children] == [
            "Sparse attention",
            "Kernel fusion",
        ]
        assert view.index == 0
    assert client.closed


async def test_opening_a_project_fills_the_sources_pane():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        screen = await open_shell(app, pilot)
        await open_project(app, pilot, screen)

        table = screen.query_one("#sources-table", DataTable)
        assert table.row_count == 2
        indexed = table.get_row("s1")
        assert str(indexed[2]) == "● indexed"
        assert indexed[4] == ""
        failed = table.get_row("s2")
        assert str(failed[2]) == "✖ failed"
        assert failed[4] == "not a readable PDF"
        assert "Sparse attention" in str(screen.query_one("#crumb", Static).content)


async def test_search_prompt_pushes_results_into_the_same_screen():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        screen = await open_shell(app, pilot)
        await open_project(app, pilot, screen)

        await pilot.press("/")
        assert "enter run" in str(screen.query_one("#hints", Static).content)
        await pilot.press(*"attention", "enter")
        for _ in range(60):
            await pilot.pause(0.05)
            if screen.query_one("#results-table", DataTable).row_count:
                break

        row = screen.query_one("#results-table", DataTable).get_row("1")
        assert row[0] == "paper.pdf"
        assert row[1] == "p. 4"
        assert "attention" in str(row[2])
        assert "results “attention”" in str(screen.query_one("#crumb", Static).content)

        await pilot.press("escape")
        await pilot.pause()
        assert screen.query_one("#sources-table", DataTable).row_count == 2


async def test_enter_on_a_result_shows_related_material_and_escape_restores():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        screen = await open_shell(app, pilot)
        await open_project(app, pilot, screen)
        await pilot.press("/", *"attention", "enter")
        table = screen.query_one("#results-table", DataTable)
        for _ in range(60):
            await pilot.pause(0.05)
            if table.row_count:
                break

        await pilot.press("enter")
        for _ in range(60):
            await pilot.pause(0.05)
            if table.row_count == 1 and "related material" in str(
                screen.query_one("#crumb", Static).content
            ):
                break

        row = table.get_row("2")
        assert row[0] == "notes.pdf"
        assert row[3] == "graph"
        assert "shares concepts" in str(row[2])

        await pilot.press("escape")
        await pilot.pause()
        assert "results “attention”" in str(screen.query_one("#crumb", Static).content)
        assert table.get_row("1")[0] == "paper.pdf"


async def test_settings_pane_preselects_the_saved_discovered_model():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_shell(app, pilot)
        await open_project(app, pilot, screen)
        await pilot.press("s")
        for _ in range(60):
            await pilot.pause(0.05)
            if screen.query_one("#small-model", Input).value:
                break

        assert screen.query_one("#small-pick", Select).value == (
            "http://127.0.0.1:11434/v1",
            "qwen2.5:3b",
        )
        assert screen.query_one("#small-model", Input).value == "qwen2.5:3b"
        assert screen.query_one("#small-model", Input).disabled is True


async def test_settings_pane_falls_back_to_manual_for_an_undiscovered_model():
    class Undiscovered(FakeClient):
        @override
        def get_settings(self) -> SettingsOut:
            return {
                "roles": {
                    "small": {
                        "base_url": "http://127.0.0.1:11434/v1",
                        "model": "gone:1b",
                        "api_key_env": None,
                    }
                },
                "remote_enabled": False,
            }

    app = ThinkShelf(client=Undiscovered(), autostart=False)
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_shell(app, pilot)
        await open_project(app, pilot, screen)
        await pilot.press("s")
        for _ in range(60):
            await pilot.pause(0.05)
            if screen.query_one("#small-model", Input).value:
                break

        assert screen.query_one("#small-pick", Select).value == MANUAL
        assert screen.query_one("#small-model", Input).value == "gone:1b"
        assert screen.query_one("#small-model", Input).disabled is False


async def test_choosing_a_model_fills_the_fields_and_manual_unlocks_them():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_shell(app, pilot)
        await open_project(app, pilot, screen)
        await pilot.press("s")
        for _ in range(60):
            await pilot.pause(0.05)
            if screen.query_one("#small-model", Input).value:
                break

        large = screen.query_one("#large-pick", Select)
        large.value = ("http://127.0.0.1:1234/v1", "qwen2.5:14b")
        large.post_message(Select.Changed(large, large.value))
        await pilot.pause()
        assert screen.query_one("#large-model", Input).value == "qwen2.5:14b"
        assert screen.query_one("#large-model", Input).disabled is True

        embedding = screen.query_one("#embedding-pick", Select)
        embedding.value = MANUAL
        embedding.post_message(Select.Changed(embedding, MANUAL))
        await pilot.pause()
        assert screen.query_one("#embedding-url", Input).disabled is False
        assert screen.query_one("#embedding-model", Input).disabled is False


async def test_settings_is_reachable_without_opening_a_project():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 40)) as pilot:
        screen = await open_shell(app, pilot)

        await pilot.press("s")
        await pilot.pause(0.2)

        assert screen.current_pane == "settings"
        assert screen.query_one("#prompt", Input).display is False
        assert "ctrl+s save" in str(screen.query_one("#hints", Static).content)
