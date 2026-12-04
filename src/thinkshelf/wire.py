"""Payload shapes shared by core, the daemon and the TUI.

Typing only — these are ``TypedDict``s, erased at runtime. They exist so a
renamed field fails the type check on both sides of the socket instead of
raising ``KeyError`` inside a worker thread.
"""

from __future__ import annotations

from typing import Literal, NotRequired, TypedDict

SourceType = Literal[
    "paper",
    "slide_deck",
    "personal_note",
    "meeting_note",
    "conference_note",
    "experiment_log",
    "course_material",
    "other",
]
Status = Literal["pending", "processing", "indexed", "partial", "failed", "missing"]
Role = Literal["embedding", "chat", "vision"]
ModelType = Literal["llm", "embedding"]
Match = Literal["lexical", "semantic", "both", "graph"]


class ProjectOut(TypedDict):
    id: str
    name: str
    description: str
    created_at: str
    updated_at: str


class SourceOut(TypedDict):
    id: str
    path: str
    name: str
    source_type: SourceType
    sha256: str
    size: int
    mtime: float
    extractor_version: str
    status: Status
    error: str | None
    note: str
    section_count: int
    imported_at: str


class SectionOut(TypedDict):
    id: int
    source_id: str
    ordinal: int
    kind: str
    title: str
    page_no: int | None
    text: str
    has_text: int  # sqlite stores a flag, not a bool
    image_path: str | None
    model: str


class SearchHit(TypedDict):
    record_id: int
    source_id: str
    source_name: str
    source_type: SourceType
    path: str
    page_no: int | None
    title: str
    summary: str
    excerpt: str
    model: str
    score: float
    matched: Match


class SearchOut(TypedDict):
    results: list[SearchHit]
    semantic_used: bool


class RelatedOut(TypedDict):
    results: list[SearchHit]


class RecordDetail(TypedDict):
    record_id: int
    source_id: str
    source_name: str
    source_type: SourceType
    path: str
    page_no: int | None
    title: str
    text: str
    summary: str
    model: str


class ChatCitation(TypedDict):
    record_id: int
    source_name: str
    source_type: SourceType
    path: str
    page_no: int | None
    title: str


ChatRole = Literal["user", "assistant"]


class ChatMessageOut(TypedDict):
    id: int
    role: ChatRole
    content: str
    created_at: str
    model: str | None
    citations: list[ChatCitation]


class ChatMessagesOut(TypedDict):
    messages: list[ChatMessageOut]


class ProjectsOut(TypedDict):
    projects: list[ProjectOut]


class SourcesOut(TypedDict):
    sources: list[SourceOut]


class AddSourcesOut(TypedDict):
    added: list[SourceOut]
    skipped: list[SourceOut]
    rejected: list[str]


class ModelProbe(TypedDict):
    configured: bool
    reachable: bool | None
    model_available: bool | None
    # Absent on an unconfigured role, and on a daemon older than model_available.
    base_url: NotRequired[str]
    model: NotRequired[str]
    error: NotRequired[str]


class HealthOut(TypedDict):
    status: str
    version: str
    data_dir: str
    extractor_version: str
    models: dict[Role, ModelProbe]
    source_types: list[SourceType]
    extensions: list[str]


class RoleOut(TypedDict):
    base_url: str
    model: str
    api_key_env: str | None


class SettingsOut(TypedDict):
    roles: dict[Role, RoleOut | None]


class DiscoveredModel(TypedDict):
    model: str
    type: ModelType
    vision: bool
    loaded: bool | None


class ProviderOut(TypedDict):
    """One probed provider, as ``providers.discover`` sees it."""

    name: str
    base_url: str
    reachable: bool
    error: str | None
    models: list[DiscoveredModel]


class ProviderSummary(TypedDict):
    name: str
    reachable: bool
    error: str | None


class ProviderModel(TypedDict):
    """A discovered model offered to one role: provider and endpoint included."""

    provider: str
    base_url: str
    model: str
    type: ModelType
    vision: bool
    loaded: bool | None


class ProvidersOut(TypedDict):
    providers: list[ProviderSummary]
    roles: dict[Role, list[ProviderModel]]
