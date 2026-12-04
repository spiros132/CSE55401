"""Search hits with their source location, plus the related-material view (FR-10, FR-12)."""

from __future__ import annotations

from typing import ClassVar, override

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import ListItem, ListView, Static

from thinkshelf.tui.panes.base import BasePane
from thinkshelf.wire import SearchHit


class ResultsPane(BasePane):
    """Owns the hit rows and the previous view that ``esc`` restores."""

    HINTS: ClassVar[str] = "enter read · g related · ↑↓ result · c chat · esc back · / new search · ? help"

    query_text = ""
    results: list[SearchHit] = []
    semantic_used = True
    previous: tuple[str, list[SearchHit], bool] | None = None

    @override
    def compose(self) -> ComposeResult:
        yield ListView(id="results-list")
        yield Static("", id="results-empty")

    async def on_mount(self) -> None:
        await self.show("", [], True)

    async def show(self, query: str, results: list[SearchHit], semantic_used: bool) -> None:
        """A new search replaces the stack, so ``esc`` no longer goes further back."""
        self.previous = None
        await self._render_results(query, results, semantic_used)

    async def show_related(self, results: list[SearchHit]) -> None:
        self.previous = (self.query_text, self.results, self.semantic_used)
        await self._render_results("related material", results, True)

    async def back(self) -> bool:
        if self.previous is None:
            return False
        query, results, semantic_used = self.previous
        self.previous = None
        await self._render_results(query, results, semantic_used)
        return True

    async def _render_results(self, query: str, results: list[SearchHit], semantic_used: bool) -> None:
        self.query_text = query
        self.results = results
        self.semantic_used = semantic_used
        view = self.query_one("#results-list", ListView)
        # clear() removes rows asynchronously; await it or re-appending result-N ids
        # collides with rows still pending removal.
        await view.clear()
        for result in results:
            location = f"p. {result['page_no']}" if result["page_no"] is not None else "source"
            meta = f"{result['source_name']} · {location} · {result['matched']}"
            view.append(
                ListItem(
                    Vertical(
                        Static(Text(meta), classes="result-meta"),
                        Static(Text(result["excerpt"].replace("\n", " ")), classes="result-excerpt"),
                        classes="result-card",
                    ),
                    id=f"result-{result['record_id']}",
                )
            )
        if results:
            view.index = 0
        view.display = bool(results)
        if not results:
            found = (
                "No matching records."
                if semantic_used
                else "No matching records (lexical search; no embeddings yet)."
            )
            message = f"“{query}” · {found}" if query else found
        else:
            message = ""
        empty = self.query_one("#results-empty", Static)
        empty.update(message)
        empty.display = not results

    def selected(self) -> SearchHit | None:
        index = self.query_one("#results-list", ListView).index
        if index is None or not (0 <= index < len(self.results)):
            return None
        return self.results[index]

    @override
    def focus_first(self) -> None:
        self.query_one("#results-list", ListView).focus()

    DEFAULT_CSS = """
    ResultsPane { height: 1fr; }
    #results-list { height: 1fr; background: transparent; }
    #results-list > ListItem {
        height: auto;
        width: 1fr;
        padding: 0 1 1 1;
    }
    .result-card { height: auto; width: 1fr; }
    .result-meta { height: auto; color: $text-muted; }
    .result-excerpt { height: auto; }
    #results-empty { height: 1; color: $text-muted; padding: 0 1; }
    """
