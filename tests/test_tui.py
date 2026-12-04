import threading
from pathlib import Path
from typing import cast, override

from rich.text import Text
from textual.color import Color
from textual.pilot import Pilot
from textual.widgets import Checkbox, DataTable, Input, Label, ListView, Select, Static

from thinkshelf.tui.app import ThinkShelf
from thinkshelf.tui.client import DaemonError
from thinkshelf.tui.screens.chat import ChatScreen, answer_text
from thinkshelf.tui.screens.modals.dialogs import ConfirmScreen
from thinkshelf.tui.screens.modals.file_dialog import (
    AddSourceRequest,
    AddSourceScreen,
    SourceTree,
)
from thinkshelf.tui.screens.modals.help import HelpScreen
from thinkshelf.tui.screens.modals.reader import ReaderScreen
from thinkshelf.tui.screens.modals.settings import MANUAL, SettingsScreen
from thinkshelf.tui.screens.project import ProjectScreen
from thinkshelf.tui.screens.projects import ProjectsScreen
from thinkshelf.tui.screens.results import ResultsScreen
from thinkshelf.tui.widgets.status import status_line, summary
from thinkshelf.wire import (
    AddSourcesOut,
    ChatMessageOut,
    ChatMessagesOut,
    HealthOut,
    ProjectOut,
    ProvidersOut,
    RecordDetail,
    RelatedOut,
    SearchOut,
    SettingsOut,
    SourceOut,
)

HEALTH: HealthOut = {
    "status": "ok",
    "version": "0.1.0",
    "data_dir": "/tmp/store",
    "extractor_version": "6",
    "models": {
        "embedding": {"configured": False, "reachable": None, "model_available": None},
        "chat": {
            "configured": True,
            "reachable": True,
            "model_available": True,
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "qwen2.5:3b",
        },
        "vision": {"configured": False, "reachable": None, "model_available": None},
    },
    "source_types": ["paper", "slide_deck", "other"],
    "extensions": [".docx", ".md", ".markdown", ".pdf", ".pptx", ".txt"],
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
        "note": "",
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
        "note": "",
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
        "chat": [
            {
                "provider": "LM Studio",
                "base_url": "http://127.0.0.1:1234/v1",
                "model": "qwen2.5:14b",
                "type": "llm",
                "vision": True,
                "loaded": True,
            }
        ],
        "vision": [
            {
                "provider": "LM Studio",
                "base_url": "http://127.0.0.1:1234/v1",
                "model": "qwen2.5-vl:7b",
                "type": "llm",
                "vision": True,
                "loaded": False,
            }
        ],
    },
}


def test_status_line_shows_each_model_state():
    rendered = status_line(HEALTH, "running")
    assert "/tmp/store" in rendered
    assert "embedding not configured" in rendered
    assert "ready · qwen2.5:3b" in rendered


def test_status_line_reports_startup_failure():
    assert "uv sync" in status_line(
        None, "unknown", "daemon did not come up; run uv sync"
    )


def test_status_line_accepts_a_running_older_daemon():
    older = {
        **HEALTH,
        "models": {
            **HEALTH["models"],
            "chat": {
                key: value
                for key, value in HEALTH["models"]["chat"].items()
                if key != "model_available"
            },
        },
    }

    assert "reachable, not verified · qwen2.5:3b" in status_line(
        cast(HealthOut, older), "running"
    )


def test_summary_marks_model_count():
    assert summary(HEALTH) == "local · models: 1/3"
    assert summary(None) == "connecting…"


class FakeClient:
    def __init__(self) -> None:
        self.sock: Path | None = None
        self.closed = False
        self.sources: list[SourceOut] = list(SOURCES)
        self.deleted: list[tuple[str, str]] = []
        self.chat_questions: list[tuple[str, str]] = []
        self.source_list_calls = 0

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
        self.source_list_calls += 1
        return self.sources

    def delete_source(self, project_id: str, source_id: str) -> None:
        self.deleted.append((project_id, source_id))
        self.sources = [source for source in self.sources if source["id"] != source_id]

    def search(
        self,
        project_id: str,
        query: str,
        limit: int = 10,
        source_types: list[str] | None = None,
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
                "chat": {
                    "base_url": "http://127.0.0.1:1234/v1",
                    "model": "qwen2.5:14b",
                    "api_key_env": None,
                },
            },
        }

    def get_providers(self) -> ProvidersOut:
        return PROVIDERS

    def save_settings(self, roles: dict[str, dict[str, str]]) -> SettingsOut:
        return self.get_settings()

    def add_sources(
        self, project_id: str, paths: list[str], source_type: str, copy: bool = False
    ) -> AddSourcesOut:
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
                    "excerpt": "shares entities: attention, memory",
                    "model": "stub-small",
                    "score": 0.5,
                    "matched": "graph",
                }
            ]
        }

    def get_record(self, project_id: str, record_id: int) -> RecordDetail:
        return {
            "record_id": record_id,
            "source_id": "s1",
            "source_name": "paper.pdf",
            "source_type": "paper",
            "path": "/tmp/paper.pdf",
            "page_no": 4,
            "title": "Attention",
            "text": "Full extracted section text for reading.",
            "summary": "Evidence summary",
            "model": "stub-small",
        }

    def chat_history(self, project_id: str) -> ChatMessagesOut:
        return {"messages": []}

    def chat(self, project_id: str, question: str, request_id: str) -> ChatMessageOut:
        self.chat_questions.append((project_id, question))
        return {
            "id": len(self.chat_questions) * 2,
            "role": "assistant",
            "content": "The project evidence supports this [1].",
            "created_at": "2026-12-02T10:00:00+00:00",
            "model": "stub-small",
            "citations": [
                {
                    "record_id": 1,
                    "source_name": "paper.pdf",
                    "source_type": "paper",
                    "path": "/tmp/paper.pdf",
                    "page_no": 4,
                    "title": "Attention",
                }
            ],
        }

    def cancel_chat(self, project_id: str, request_id: str) -> None:
        pass

    def close(self) -> None:
        self.closed = True


async def open_projects(app: ThinkShelf, pilot: Pilot[None]) -> ProjectsScreen:
    for _ in range(60):
        await pilot.pause(0.05)
        if app.health and isinstance(app.screen, ProjectsScreen):
            break
    screen = app.screen
    assert isinstance(screen, ProjectsScreen)
    for _ in range(60):
        await pilot.pause(0.05)
        if screen.query_one("#projects", ListView).children:
            break
    return screen


async def open_project(app: ThinkShelf, pilot: Pilot[None]) -> ProjectScreen:
    await open_projects(app, pilot)
    await pilot.press("enter")
    for _ in range(60):
        await pilot.pause(0.05)
        if (screen := on_project(app)) is not None and screen.query_one(
            "#sources-table", DataTable
        ).row_count:
            break
    assert isinstance(app.screen, ProjectScreen)
    return app.screen


def on_project(app: ThinkShelf) -> ProjectScreen | None:
    """The open project screen, or None while any other screen is on top."""
    screen = app.screen
    return screen if isinstance(screen, ProjectScreen) else None


def on_results(app: ThinkShelf) -> ResultsScreen | None:
    """The results screen on top of the stack, or None."""
    screen = app.screen
    return screen if isinstance(screen, ResultsScreen) else None


async def test_projects_screen_lands_on_the_project_list():
    client = FakeClient()
    app = ThinkShelf(client=client, autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        screen = await open_projects(app, pilot)

        view = screen.query_one("#projects", ListView)
        assert [item.query_one(Label).content for item in view.children] == [
            "Sparse attention",
            "Kernel fusion",
        ]
        assert view.index == 0
        assert screen.query_one("#projects > ListItem").styles.padding.right == 1
        assert screen.query_one("#hints", Static).styles.padding.left == 1
        assert "Projects" in str(screen.query_one("#crumb", Static).content)
    assert client.closed


async def test_refresh_keeps_the_first_row_highlighted():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        screen = await open_projects(app, pilot)
        view = screen.query_one("#projects", ListView)
        view.focus()
        await pilot.pause()
        view.index = 0
        await pilot.pause()
        assert view.children[0].has_class("-highlight")

        await pilot.press("r")
        for _ in range(60):
            await pilot.pause(0.05)
            if view.children and view.children[0].has_class("-highlight"):
                break
        assert view.index == 0
        assert view.children[0].has_class("-highlight")


async def test_opening_a_project_fills_the_sources_screen():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        screen = await open_project(app, pilot)

        # The topbar is one row; the table fills everything below it. A per-screen
        # CSS scoping bug used to grow the topbar and leave half the screen empty.
        assert screen.query_one("#topbar").size.height == 1
        assert screen.query_one("#sources-table").region.y == 1
        assert screen.query_one("#hints").size.height == 1

        table = screen.query_one("#sources-table", DataTable)
        assert table.row_count == 2
        indexed = table.get_row("s1")
        # Indexed under an older extractor: the status says so, press R to rebuild.
        assert str(indexed[2]) == "● indexed · outdated"
        assert indexed[4] == ""
        failed = table.get_row("s2")
        assert str(failed[2]) == "✖ failed"
        assert failed[4] == "not a readable PDF"
        assert "Sparse attention" in str(screen.query_one("#crumb", Static).content)
        assert screen.query_one("#sources-empty", Static).styles.padding.left == 1


async def test_current_extractor_version_shows_a_plain_indexed_status():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        screen = await open_project(app, pilot)
        current = (
            app.health["extractor_version"] if app.health is not None else ""
        )
        for source in screen.sources:
            source["extractor_version"] = current
        screen.show(screen.sources, "No sources yet — press a to add one.")
        await pilot.pause()

        table = screen.query_one("#sources-table", DataTable)
        assert str(table.get_row("s1")[2]) == "● indexed"


async def test_source_notes_show_in_the_status_cell():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        screen = await open_project(app, pilot)
        for source in screen.sources:
            if source["status"] == "indexed":
                source["note"] = "describing image 3"
        screen.show(screen.sources, "No sources yet — press a to add one.")
        await pilot.pause()

        table = screen.query_one("#sources-table", DataTable)
        assert "describing image 3" in str(table.get_row("s1")[2])
        assert str(table.get_row("s2")[2]) == "✖ failed"


async def test_escape_from_a_project_returns_to_the_projects_list():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_project(app, pilot)

        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ProjectsScreen)


async def test_empty_project_is_not_polled_repeatedly():
    class EmptySources(FakeClient):
        @override
        def list_sources(self, project_id: str) -> list[SourceOut]:
            self.source_list_calls += 1
            return []

    client = EmptySources()
    app = ThinkShelf(client=client, autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        screen = await open_project(app, pilot)
        calls = client.source_list_calls

        screen._poll()
        await pilot.pause(0.1)

        assert calls == 1
        assert client.source_list_calls == calls


async def test_source_status_colors_survive_the_cursor():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        screen = await open_project(app, pilot)
        table = screen.query_one("#sources-table", DataTable)
        table.focus()
        await pilot.pause()
        assert table.cursor_row == 0
        styles = [str(segment.style) for segment in table.render_line(1)]
        assert any("green" in style for style in styles)  # indexed stays green
        # The cursor row is still highlighted: its background differs from row 2's.
        cursor_bg = {style.split(" on ")[-1] for style in styles if " on " in style}
        plain_bg = {
            str(segment.style).split(" on ")[-1]
            for segment in table.render_line(3)
            if " on " in str(segment.style)
        }
        assert cursor_bg and plain_bg and cursor_bg != plain_bg


async def test_search_prompt_pushes_a_results_screen():

    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_project(app, pilot)

        await pilot.press("/")
        assert app.screen.query_one("#prompt", Input).size.height == 1
        assert "enter run" in str(app.screen.query_one("#hints", Static).content)
        await pilot.press(*"attention", "enter")
        for _ in range(60):
            await pilot.pause(0.05)
            results = on_results(app)
            if (
                results is not None
                and results.query_one("#results-list", ListView).children
            ):
                break

        results = app.screen
        assert isinstance(results, ResultsScreen)
        row = results.query_one("#result-1")
        assert "paper.pdf · p. 4" in str(row.query_one(".result-meta", Static).content)
        assert "attention" in str(row.query_one(".result-excerpt", Static).content)
        assert "attention" in str(results.query_one("#crumb", Static).content)

        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ProjectScreen)
        assert app.screen.query_one("#sources-table", DataTable).row_count == 2


async def test_searching_twice_opens_two_results_screens_without_crashing():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_project(app, pilot)

        for _round in range(2):
            await pilot.press("/", *"attention", "enter")
            for _ in range(60):
                await pilot.pause(0.05)
                results = on_results(app)
                if (
                    results is not None
                    and results.query_one("#results-list", ListView).children
                ):
                    break
            assert len(app.screen.query_one("#results-list", ListView).children) == 1
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, ProjectScreen)


async def test_search_result_excerpt_wraps_instead_of_scrolling_horizontally():
    class LongExcerptClient(FakeClient):
        @override
        def search(
            self,
            project_id: str,
            query: str,
            limit: int = 10,
            source_types: list[str] | None = None,
        ) -> SearchOut:
            response = super().search(project_id, query, limit, source_types)
            response["results"][0]["excerpt"] = (
                "A long excerpt with readable words. " * 12
            )
            return response

    app = ThinkShelf(client=LongExcerptClient(), autostart=False)
    async with app.run_test(size=(72, 32)) as pilot:
        await open_project(app, pilot)
        await pilot.press("/", *"attention", "enter")

        for _ in range(60):
            await pilot.pause(0.05)
            results = on_results(app)
            if (
                results is not None
                and results.query_one("#results-list", ListView).children
            ):
                break

        results = app.screen
        excerpt = results.query_one("#result-1 .result-excerpt", Static)
        assert excerpt.size.height > 1
        assert results.query_one("#results-list", ListView).max_scroll_x == 0


async def test_d_removes_the_selected_source_after_confirmation():
    client = FakeClient()
    app = ThinkShelf(client=client, autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        screen = await open_project(app, pilot)

        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
        assert client.deleted == []
        # every popup sits centered in the screen (BaseModal)
        dialog = app.screen.query_one("#dialog")
        assert dialog.region.x == (120 - dialog.region.width) // 2
        assert dialog.region.y > 0

        await pilot.click("#ok")
        table = screen.query_one("#sources-table", DataTable)
        for _ in range(60):
            await pilot.pause(0.05)
            if table.row_count == 1:
                break

        assert client.deleted == [("p1", "s1")]
        assert table.get_row("s2")[0] == "broken.pdf"
    assert client.closed


async def test_source_keys_do_nothing_while_settings_is_open():
    client = FakeClient()
    app = ThinkShelf(client=client, autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_project(app, pilot)
        await pilot.press("s")
        await pilot.pause(0.2)
        assert isinstance(app.screen, SettingsScreen)

        await pilot.press("a")
        await pilot.pause()
        assert not isinstance(app.screen, AddSourceScreen)

        await pilot.press("d")
        await pilot.pause()
        assert not isinstance(app.screen, ConfirmScreen)
        assert client.deleted == []


async def test_d_does_not_delete_a_source_from_results():
    client = FakeClient()
    app = ThinkShelf(client=client, autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_project(app, pilot)
        await pilot.press("/", *"attention", "enter")
        for _ in range(60):
            await pilot.pause(0.05)
            results = on_results(app)
            if (
                results is not None
                and results.query_one("#results-list", ListView).children
            ):
                break

        await pilot.press("d")
        await pilot.pause()

        assert not isinstance(app.screen, ConfirmScreen)
        assert client.deleted == []


async def test_help_is_built_from_the_screen_hints():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_projects(app, pilot)

        await pilot.press("question_mark")
        await pilot.pause()

        assert isinstance(app.screen, HelpScreen)
        text = "\n".join(
            str(section.render()) for section in app.screen.query(".help-section")
        )
        # Every screen section gets a heading and aligned key/action rows.
        for heading in ("Projects", "Project", "Results", "Chat", "Settings", "Search"):
            assert heading in text
        for key, action in (
            ("a", "add"),
            ("ctrl+s", "save"),
            ("enter", "read"),
            ("c", "chat"),
            ("g", "related"),
        ):
            assert any(
                line.startswith(f"{key:<{len(key) + 2}}") and action in line
                for line in text.splitlines()
            )


async def test_toasts_are_compact():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32), notifications=True) as pilot:
        await open_projects(app, pilot)

        app.notify("Saved")
        await pilot.pause(0.2)

        toast = app.screen.query_one("Toast")
        assert toast.outer_size.width <= 36
        assert toast.size.height == 1


async def test_file_dialog_lists_only_supported_files_and_adds_with_copy(tmp_path):
    (tmp_path / "paper.pdf").write_bytes(b"%PDF-1.7")
    (tmp_path / "notes.txt").write_text("not a source")
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await open_projects(app, pilot)
        results: list[AddSourceRequest | None] = []
        app.push_screen(
            AddSourceScreen(["paper"], [".pdf"], root=tmp_path),
            results.append,
        )
        await pilot.pause()
        dialog = app.screen
        assert isinstance(dialog, AddSourceScreen)
        tree = dialog.query_one(SourceTree)
        for _ in range(60):
            await pilot.pause(0.05)
            if tree.root.children:
                break

        assert [str(child.label) for child in tree.root.children] == ["paper.pdf"]

        dialog.query_one(Checkbox).value = True
        await pilot.press("down", "enter")
        await pilot.pause()

        assert results == [
            {"path": str(tmp_path / "paper.pdf"), "source_type": "paper", "copy": True}
        ]


async def test_file_dialog_escape_adds_nothing(tmp_path):
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await open_projects(app, pilot)
        results: list[AddSourceRequest | None] = []
        app.push_screen(
            AddSourceScreen(["paper"], [".pdf"], root=tmp_path),
            results.append,
        )
        await pilot.pause()

        await pilot.press("escape")
        await pilot.pause()

        assert results == [None]


async def test_file_dialog_does_not_add_the_root_folder(tmp_path):
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await open_projects(app, pilot)
        results: list[AddSourceRequest | None] = []
        app.push_screen(
            AddSourceScreen(["paper"], [".pdf"], root=tmp_path),
            results.append,
        )
        await pilot.pause()

        await pilot.press("enter")
        await pilot.pause()

        assert results == []


async def test_a_opens_the_file_dialog():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_project(app, pilot)

        await pilot.press("a")
        await pilot.pause()

        assert isinstance(app.screen, AddSourceScreen)


def test_answer_text_styles_only_markers_that_match_the_citations():
    text = answer_text("A [1] and [2], not [9] or [1, 9].", 2)

    styled = {str(text[span.start : span.end]) for span in text.spans}
    assert styled == {"[1]", "[2]"}


async def test_chat_transport_failure_does_not_crash_the_tui():
    class FailingChat(FakeClient):
        @override
        def chat(
            self, project_id: str, question: str, request_id: str
        ) -> ChatMessageOut:
            raise DaemonError("daemon request failed: timeout")

    app = ThinkShelf(client=FailingChat(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_project(app, pilot)
        await pilot.press("c")
        chat = app.screen
        assert isinstance(chat, ChatScreen)
        for _ in range(60):
            await pilot.pause(0.05)
            if not chat.query_one("#chat-input", Input).disabled:
                break

        await pilot.press(*"slow answer", "enter")
        for _ in range(60):
            await pilot.pause(0.05)
            if not chat.query_one("#chat-input", Input).disabled:
                break

        assert isinstance(app.screen, ChatScreen)
        assert len(app._notifications) > 0


async def test_chat_shows_thinking_and_cancel_restores_the_question():
    class SlowChat(FakeClient):
        def __init__(self) -> None:
            super().__init__()
            self.release = threading.Event()
            self.cancelled: list[tuple[str, str]] = []

        @override
        def chat(
            self, project_id: str, question: str, request_id: str
        ) -> ChatMessageOut:
            self.chat_questions.append((project_id, question))
            self.release.wait(timeout=10)
            raise DaemonError("chat request cancelled")

        @override
        def cancel_chat(self, project_id: str, request_id: str) -> None:
            self.cancelled.append((project_id, request_id))
            self.release.set()

    client = SlowChat()
    app = ThinkShelf(client=client, autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_project(app, pilot)
        await pilot.press("c")
        chat = app.screen
        assert isinstance(chat, ChatScreen)
        for _ in range(60):
            await pilot.pause(0.05)
            if not chat.query_one("#chat-input", Input).disabled:
                break

        await pilot.press(*"draft question", "enter")
        for _ in range(60):
            await pilot.pause(0.05)
            if chat.query(".chat-status"):
                break
        status = chat.query_one(".chat-status", Static)
        assert "Thinking" in str(status.content)

        await pilot.press("escape")
        for _ in range(60):
            await pilot.pause(0.05)
            if client.cancelled and chat.query_one("#chat-input", Input).value:
                break

        assert client.cancelled
        assert chat.query_one("#chat-input", Input).value == "draft question"
        assert not chat.query(".chat-status")
        assert not chat.query("#chat-messages > Horizontal")


async def test_project_chat_uses_history_and_opens_citations():
    client = FakeClient()
    app = ThinkShelf(client=client, autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_project(app, pilot)

        await pilot.press("c")
        chat = app.screen
        assert isinstance(chat, ChatScreen)
        for _ in range(60):
            await pilot.pause(0.05)
            if not chat.query_one("#chat-input", Input).disabled:
                break
        await pilot.press(*"explain concept", "enter")
        for _ in range(60):
            await pilot.pause(0.05)
            # Citations only appear once the answer is back, so they imply the ask ran.
            if chat.query(".chat-citations"):
                break

        assert client.chat_questions == [("p1", "explain concept")]
        message_rows = list(chat.query("#chat-messages > Horizontal"))
        assert len(message_rows) == 2
        assert message_rows[0].has_class("user-message")
        assert message_rows[1].has_class("assistant-message")
        assert chat.query_one("#chat-log").styles.padding.right == 2
        user_bubble, assistant_bubble = (row.children[0] for row in message_rows)
        assert user_bubble.has_class("chat-bubble")
        assert assistant_bubble.has_class("chat-bubble")
        assert user_bubble.styles.background == Color.parse("#141414")
        assert user_bubble.styles.border_left[0] == "wide"
        assert assistant_bubble.styles.background.a == 0
        assert assistant_bubble.styles.border_left[0] == ""
        body = message_rows[1].query_one(".chat-content", Static).content
        assert isinstance(body, Text)
        start = str(body).index("[1]")
        assert any(span.start == start and span.end == start + 3 for span in body.spans)
        citations = message_rows[1].query_one(ListView)
        assert citations.children
        citations.focus()
        citations.index = 0
        await pilot.press("enter")
        await pilot.pause()

        assert isinstance(app.screen, ReaderScreen)
        assert app.screen.record["record_id"] == 1


async def test_enter_on_a_search_result_opens_its_reader():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_project(app, pilot)
        await pilot.press("/", *"attention", "enter")
        for _ in range(60):
            await pilot.pause(0.05)
            results = on_results(app)
            if (
                results is not None
                and results.query_one("#results-list", ListView).children
            ):
                break
        assert isinstance(app.screen, ResultsScreen)

        await pilot.press("enter")
        for _ in range(60):
            await pilot.pause(0.05)
            if isinstance(app.screen, ReaderScreen):
                break

        assert isinstance(app.screen, ReaderScreen)
        assert app.screen.record["record_id"] == 1
        assert app.screen.record["text"] == "Full extracted section text for reading."
        assert "paper.pdf · p. 4" in str(
            app.screen.query_one("#reader-meta", Static).content
        )


async def test_g_on_a_search_result_pushes_related_material_and_escape_pops_back():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_project(app, pilot)
        await pilot.press("/", *"attention", "enter")
        for _ in range(60):
            await pilot.pause(0.05)
            results = on_results(app)
            if (
                results is not None
                and results.query_one("#results-list", ListView).children
            ):
                break
        first = app.screen
        assert isinstance(first, ResultsScreen)

        await pilot.press("g")
        for _ in range(60):
            await pilot.pause(0.05)
            if on_results(app) is not first:
                break
        related = app.screen
        assert isinstance(related, ResultsScreen)
        assert "related material" in str(related.query_one("#crumb", Static).content)

        row = related.query_one("#result-2")
        assert "notes.pdf" in str(row.query_one(".result-meta", Static).content)
        assert "graph" in str(row.query_one(".result-meta", Static).content)
        assert "shares entities" in str(
            row.query_one(".result-excerpt", Static).content
        )

        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is first
        assert "attention" in str(first.query_one("#crumb", Static).content)
        assert "paper.pdf" in str(
            first.query_one("#result-1").query_one(".result-meta", Static).content
        )


async def test_graph_with_no_neighbours_shows_an_empty_state():
    class NoRelated(FakeClient):
        @override
        def related(self, project_id: str, record_id: int) -> RelatedOut:
            return {"results": []}

    app = ThinkShelf(client=NoRelated(), autostart=False)
    async with app.run_test(size=(120, 32)) as pilot:
        await open_project(app, pilot)
        await pilot.press("/", *"attention", "enter")
        for _ in range(60):
            await pilot.pause(0.05)
            results = on_results(app)
            if (
                results is not None
                and results.query_one("#results-list", ListView).children
            ):
                break

        await pilot.press("g")
        for _ in range(60):
            await pilot.pause(0.05)
            related = on_results(app)
            if related is not None and "related material" in str(
                related.query_one("#crumb", Static).content
            ):
                break
        related = app.screen
        assert isinstance(related, ResultsScreen)

        assert len(related.query_one("#results-list", ListView).children) == 0
        assert "No matching records." in str(
            related.query_one("#results-empty", Static).content
        )


async def test_settings_pane_preselects_the_saved_discovered_model():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await open_project(app, pilot)
        await pilot.press("s")
        screen = app.screen
        assert isinstance(screen, SettingsScreen)
        for _ in range(60):
            await pilot.pause(0.05)
            if screen.query_one("#chat-model", Input).value:
                break

        assert screen.query_one("#chat-pick", Select).value == (
            "http://127.0.0.1:1234/v1",
            "qwen2.5:14b",
        )
        assert screen.query_one("#chat-model", Input).value == "qwen2.5:14b"
        assert screen.query_one("#chat-model", Input).disabled is True
        assert screen.query_one("#chat-url", Input).display is False
        assert screen.query_one("#chat-model", Input).display is False


async def test_settings_pane_falls_back_to_manual_for_an_undiscovered_model():
    class Undiscovered(FakeClient):
        @override
        def get_settings(self) -> SettingsOut:
            return {
                "roles": {
                    "chat": {
                        "base_url": "http://127.0.0.1:11434/v1",
                        "model": "gone:1b",
                        "api_key_env": None,
                    }
                }
            }

    app = ThinkShelf(client=Undiscovered(), autostart=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await open_project(app, pilot)
        await pilot.press("s")
        screen = app.screen
        assert isinstance(screen, SettingsScreen)
        for _ in range(60):
            await pilot.pause(0.05)
            if screen.query_one("#chat-model", Input).value:
                break

        assert screen.query_one("#chat-pick", Select).value == MANUAL
        assert screen.query_one("#chat-model", Input).value == "gone:1b"
        assert screen.query_one("#chat-model", Input).disabled is False
        assert screen.query_one("#chat-url", Input).display is True
        assert screen.query_one("#chat-model", Input).display is True


async def test_choosing_a_model_fills_the_fields_and_manual_unlocks_them():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await open_project(app, pilot)
        await pilot.press("s")
        screen = app.screen
        assert isinstance(screen, SettingsScreen)
        for _ in range(60):
            await pilot.pause(0.05)
            if screen.query_one("#chat-model", Input).value:
                break

        chat = screen.query_one("#chat-pick", Select)
        chat.value = MANUAL
        chat.post_message(Select.Changed(chat, MANUAL))
        await pilot.pause()
        assert screen.query_one("#chat-url", Input).disabled is False
        assert screen.query_one("#chat-model", Input).disabled is False

        embedding = screen.query_one("#embedding-pick", Select)
        embedding.value = ("http://127.0.0.1:1234/v1", "text-embedding-nomic")
        embedding.post_message(Select.Changed(embedding, embedding.value))
        await pilot.pause()
        assert (
            screen.query_one("#embedding-url", Input).value
            == "http://127.0.0.1:1234/v1"
        )
        assert screen.query_one("#embedding-model", Input).disabled is True


async def test_settings_is_reachable_without_opening_a_project():
    app = ThinkShelf(client=FakeClient(), autostart=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await open_projects(app, pilot)

        await pilot.press("s")
        await pilot.pause(0.2)

        assert isinstance(app.screen, SettingsScreen)
        assert "ctrl+s save" in str(
            app.screen.query_one("#settings-hints", Static).content
        )
