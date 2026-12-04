"""Project chat: local history, evidence-backed answers, and openable citations."""

from __future__ import annotations

import concurrent.futures
import re
import threading
import time
from collections.abc import Callable
from typing import ClassVar, override
from uuid import uuid4

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.timer import Timer
from textual.widgets import Input, ListItem, ListView, Static

from thinkshelf.tui.client import DaemonError
from thinkshelf.tui.panes.base import BasePane
from thinkshelf.tui.screens.reader import ReaderScreen
from thinkshelf.wire import ChatCitation, ChatMessageOut, ProjectOut, RecordDetail

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
PLACEHOLDER = "Ask this project…"
MARKER = re.compile(r"\[\s*\d+(?:\s*,\s*\d+)*\s*\]")


def answer_text(content: str, citation_count: int) -> Text:
    """Style inline citation markers that point at one of the answer's citations."""
    text = Text(content)
    for match in MARKER.finditer(content):
        numbers = [int(number) for number in re.findall(r"\d+", match.group())]
        if all(1 <= number <= citation_count for number in numbers):
            text.stylize("bold", match.start(), match.end())
    return text


class CitationItem(ListItem):
    """A citation line that remembers which record it opens."""

    def __init__(self, citation: ChatCitation, number: int) -> None:
        location = f"p. {citation['page_no']}" if citation["page_no"] is not None else "source"
        super().__init__(Static(Text(f"[{number}] {citation['source_name']} · {location}")))
        self.citation = citation


class ChatPane(BasePane):
    HINTS: ClassVar[str] = "enter ask · esc cancel/back · tab citations · ? help"
    BINDINGS = [("escape", "cancel", "Cancel request")]

    project: ProjectOut | None = None
    _active_request: str | None = None
    _pending_row: Horizontal | None = None
    _pending_question: str = ""
    _thinking_row: Horizontal | None = None
    _thinking_status: Static | None = None
    _thinking_timer: Timer | None = None
    _thinking_started: float = 0.0
    _thinking_ticks: int = 0

    @override
    def compose(self) -> ComposeResult:
        yield VerticalScroll(
            Vertical(id="chat-messages"),
            Static("", id="chat-empty"),
            id="chat-log",
        )
        yield Input(placeholder=PLACEHOLDER, id="chat-input")

    def on_mount(self) -> None:
        self.query_one("#chat-empty", Static).update(
            "Open a project to start a local, cited chat."
        )

    def open_project(self, project: ProjectOut | None) -> None:
        if self._active_request is not None and self.project is not None:
            self._start_thread(self._cancel_remote, self.project["id"], self._active_request)
        self._reset_request()
        self.project = project
        self.query_one("#chat-messages", Vertical).remove_children()
        empty = self.query_one("#chat-empty", Static)
        empty.display = True
        input_widget = self.query_one("#chat-input", Input)
        input_widget.value = ""
        input_widget.disabled = True
        if project is None:
            empty.update("Open a project to start a local, cited chat.")
        else:
            empty.update("Loading chat history…")
            self._load_history(project["id"])

    @override
    def focus_first(self) -> None:
        self.query_one("#chat-input", Input).focus()

    @override
    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "cancel":
            return self._active_request is not None
        return True

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "chat-input" or self._active_request is not None:
            return
        question = event.value.strip()
        project = self.project
        if not question or project is None:
            return
        event.input.value = ""
        request_id = uuid4().hex
        self._active_request = request_id
        self._pending_question = question
        self._pending_row = self._add_message("user", "You", question)
        self._show_thinking()
        self._start_thread(self._ask, request_id, project["id"], question)

    @work(thread=True, exclusive=True)
    def _load_history(self, project_id: str) -> None:
        try:
            messages = self.app.client.chat_history(project_id)["messages"]
        except DaemonError as exc:
            self.app.call_from_thread(self._history_failed, project_id, str(exc))
            return
        self.app.call_from_thread(self._show_history, project_id, messages)

    def _history_failed(self, project_id: str, message: str) -> None:
        if self.project is not None and self.project["id"] == project_id:
            input_widget = self.query_one("#chat-input", Input)
            input_widget.disabled = False
            if self.display:
                input_widget.focus()
            self._add_message("assistant", "Chat error", message)
            self.app.notify(message, severity="error")

    def _show_history(self, project_id: str, messages: list[ChatMessageOut]) -> None:
        if self.project is None or self.project["id"] != project_id:
            return
        input_widget = self.query_one("#chat-input", Input)
        input_widget.disabled = False
        if self.display:
            input_widget.focus()
        self.query_one("#chat-messages", Vertical).remove_children()
        empty = self.query_one("#chat-empty", Static)
        empty.display = not messages
        if not messages:
            empty.update("Ask a question about this project's indexed material.")
        for message in messages:
            if message["role"] == "user":
                speaker = "You"
                role = "user"
            else:
                speaker = (
                    f"ThinkShelf · {message['model']}"
                    if message["model"] is not None
                    else "ThinkShelf"
                )
                role = "assistant"
            self._add_message(role, speaker, message["content"], message["citations"])

    def _ask(self, request_id: str, project_id: str, question: str) -> None:
        try:
            message = self.app.client.chat(project_id, question, request_id)
        except DaemonError as exc:
            self._from_thread(self._ask_failed, request_id, project_id, str(exc))
            return
        self._from_thread(self._show_answer, request_id, project_id, message)

    def _start_thread(self, target: Callable[..., None], *args: object) -> None:
        threading.Thread(target=target, args=args, daemon=True).start()

    def _from_thread(self, callback: Callable[..., None], *args: object) -> None:
        try:
            self.app.call_from_thread(callback, *args)
        except (RuntimeError, concurrent.futures.CancelledError):
            pass  # the app closed while the request was in flight

    def _is_current(self, request_id: str, project_id: str) -> bool:
        return (
            self._active_request == request_id
            and self.project is not None
            and self.project["id"] == project_id
        )

    def _ask_failed(self, request_id: str, project_id: str, message: str) -> None:
        if not self._is_current(request_id, project_id):
            return
        self._finish_request()
        self._add_message("assistant", "Chat error", message)
        self.app.notify(message, severity="error")

    def _show_answer(self, request_id: str, project_id: str, message: ChatMessageOut) -> None:
        if not self._is_current(request_id, project_id):
            return
        self._finish_request()
        title = (
            f"ThinkShelf · {message['model']}"
            if message["model"] is not None
            else "ThinkShelf"
        )
        self._add_message("assistant", title, message["content"], message["citations"])

    def action_cancel(self) -> None:
        request_id = self._active_request
        if request_id is None:
            return
        question = self._pending_question
        pending = self._pending_row
        self._reset_request()
        if pending is not None:
            pending.remove()
        input_widget = self.query_one("#chat-input", Input)
        input_widget.value = question
        input_widget.focus()
        if self.project is not None:
            self._start_thread(self._cancel_remote, self.project["id"], request_id)

    def _cancel_remote(self, project_id: str, request_id: str) -> None:
        try:
            self.app.client.cancel_chat(project_id, request_id)
        except DaemonError:
            # The UI is already cancelled; losing the remote flag only risks one saved turn.
            pass

    def _reset_request(self) -> None:
        self._active_request = None
        self._pending_row = None
        self._pending_question = ""
        self._stop_thinking()

    def _finish_request(self) -> None:
        self._reset_request()
        if self.display:
            self.query_one("#chat-input", Input).focus()

    def _show_thinking(self) -> None:
        status = Static("", id="chat-status", classes="chat-status")
        row = Horizontal(
            status, Static("", classes="chat-spacer"), classes="chat-row assistant-message"
        )
        self._thinking_row = row
        self._thinking_status = status
        self._thinking_started = time.monotonic()
        self._thinking_ticks = 0
        self.query_one("#chat-messages", Vertical).mount(row)
        self.query_one("#chat-empty", Static).display = False
        self.query_one("#chat-log", VerticalScroll).scroll_end(animate=False, force=True)
        self._thinking_timer = self.set_interval(0.2, self._tick_thinking)
        self._tick_thinking()

    def _tick_thinking(self) -> None:
        if self._thinking_status is None:
            return
        frame = SPINNER[self._thinking_ticks % len(SPINNER)]
        self._thinking_ticks += 1
        elapsed = int(time.monotonic() - self._thinking_started)
        self._thinking_status.update(f"{frame} Thinking… {elapsed}s · esc cancels")

    def _stop_thinking(self) -> None:
        if self._thinking_timer is not None:
            self._thinking_timer.stop()
            self._thinking_timer = None
        if self._thinking_row is not None:
            self._thinking_row.remove()
            self._thinking_row = None
        self._thinking_status = None

    def _add_message(
        self, role: str, speaker: str, content: str, citations: list[ChatCitation] | None = None
    ) -> Horizontal:
        body = (
            answer_text(content, len(citations) if citations is not None else 0)
            if role == "assistant"
            else Text(content)
        )
        children: list[Static | ListView] = [
            Static(Text(speaker), classes="chat-speaker"),
            Static(body, classes="chat-content"),
        ]
        if citations is not None and citations:
            children.append(
                ListView(
                    *(
                        CitationItem(citation, number)
                        for number, citation in enumerate(citations, 1)
                    ),
                    initial_index=0,
                    classes="chat-citations",
                )
            )
        bubble = Vertical(*children, classes=f"chat-bubble {role}-bubble")
        spacer = Static("", classes="chat-spacer")
        row = Horizontal(bubble, spacer, classes=f"chat-row {role}-message")
        self.query_one("#chat-messages", Vertical).mount(row)
        self.query_one("#chat-empty", Static).display = False
        self.query_one("#chat-log", VerticalScroll).scroll_end(animate=False, force=True)
        return row

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if not event.list_view.has_class("chat-citations"):
            return
        item = event.item
        project = self.project
        if project is not None and isinstance(item, CitationItem):
            self._get_record(project["id"], item.citation["record_id"])

    @work(thread=True, exclusive=True)
    def _get_record(self, project_id: str, record_id: int) -> None:
        try:
            record = self.app.client.get_record(project_id, record_id)
        except DaemonError as exc:
            self.app.call_from_thread(self.app.notify, str(exc), severity="error")
            return
        self.app.call_from_thread(self._show_record, project_id, record)

    def _show_record(self, project_id: str, record: RecordDetail) -> None:
        if self.project is not None and self.project["id"] == project_id:
            self.app.push_screen(ReaderScreen(record))

    DEFAULT_CSS = """
    ChatPane { height: 1fr; }
    #chat-log { height: 1fr; padding: 0 2 0 1; background: transparent; }
    #chat-messages { height: auto; width: 1fr; }
    .chat-row { height: auto; width: 1fr; margin-bottom: 1; }
    .chat-spacer { height: 1; width: 1fr; }
    .chat-bubble { height: auto; width: 82%; padding: 1 1; }
    .user-bubble { background: #141414; border-left: thick #fab283; }
    .assistant-bubble { background: transparent; }
    .chat-speaker { height: 1; color: $text-muted; text-style: bold; }
    .chat-content { height: auto; width: 1fr; }
    .chat-citations { height: auto; width: 1fr; margin-top: 1; padding: 0; background: transparent; border: none; }
    .chat-citations > ListItem { height: auto; padding: 0; background: transparent; }
    .chat-citations > ListItem.-highlight { background: #fab283 30%; }
    .chat-status { height: auto; width: auto; padding: 0 1; color: $text-muted; text-style: italic; }
    #chat-empty { height: auto; padding: 1 1; color: $text-muted; }
    #chat-input { margin-top: 1; }
    """
