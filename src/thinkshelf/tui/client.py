"""HTTP client for the daemon, plus the on-demand daemon start."""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Protocol, cast

import httpx2

from thinkshelf import paths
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

BASE_URL = "http://thinkshelf"
CHAT_TIMEOUT = httpx2.Timeout(400.0, connect=5.0)


class DaemonError(RuntimeError):
    """A readable message from the daemon, safe to show in the UI."""


class ClientProtocol(Protocol):
    """What the TUI needs from a daemon. Tests implement this instead of the socket."""

    sock: Path | None

    def health(self) -> HealthOut: ...

    def list_projects(self) -> list[ProjectOut]: ...

    def create_project(self, name: str, description: str = "") -> ProjectOut: ...

    def rename_project(self, project_id: str, name: str) -> ProjectOut: ...

    def delete_project(self, project_id: str) -> None: ...

    def list_sources(self, project_id: str) -> list[SourceOut]: ...

    def delete_source(self, project_id: str, source_id: str) -> None: ...

    def search(
        self,
        project_id: str,
        query: str,
        limit: int = 10,
        source_types: list[str] | None = None,
    ) -> SearchOut: ...

    def get_settings(self) -> SettingsOut: ...

    def get_providers(self) -> ProvidersOut: ...

    def save_settings(self, roles: dict[str, dict[str, str]]) -> SettingsOut: ...

    def add_sources(
        self, project_id: str, paths: list[str], source_type: str, copy: bool = False
    ) -> AddSourcesOut: ...

    def retry_source(self, project_id: str, source_id: str) -> SourceOut: ...

    def related(self, project_id: str, record_id: int) -> RelatedOut: ...

    def get_record(self, project_id: str, record_id: int) -> RecordDetail: ...

    def chat_history(self, project_id: str) -> ChatMessagesOut: ...

    def chat(
        self, project_id: str, question: str, request_id: str
    ) -> ChatMessageOut: ...

    def cancel_chat(self, project_id: str, request_id: str) -> None: ...

    def close(self) -> None: ...


class DaemonClient:
    def __init__(self, sock: Path | None = None, timeout: float = 30.0) -> None:
        self.sock: Path | None = sock or paths.socket_path()
        self._http = httpx2.Client(
            base_url=BASE_URL,
            transport=httpx2.HTTPTransport(uds=str(self.sock)),
            timeout=timeout,
        )

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._http.request(method, path, **kwargs)
        except (httpx2.HTTPError, httpx2.InvalidURL) as exc:
            raise DaemonError(f"daemon request failed: {exc}") from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise DaemonError(str(detail))
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise DaemonError(
                f"daemon returned invalid JSON for {method} {path}"
            ) from exc

    def _json(self, method: str, path: str, **kwargs: Any) -> Any:
        body = self._call(method, path, **kwargs)
        if body is None:
            raise DaemonError(f"daemon returned no body for {method} {path}")
        return body

    def health(self) -> HealthOut:
        return cast(HealthOut, self._json("GET", "/health"))

    def list_projects(self) -> list[ProjectOut]:
        return cast(list[ProjectOut], self._json("GET", "/projects")["projects"])

    def create_project(self, name: str, description: str = "") -> ProjectOut:
        return cast(
            ProjectOut,
            self._json(
                "POST", "/projects", json={"name": name, "description": description}
            ),
        )

    def rename_project(self, project_id: str, name: str) -> ProjectOut:
        return cast(
            ProjectOut,
            self._json("PATCH", f"/projects/{project_id}", json={"name": name}),
        )

    def delete_project(self, project_id: str) -> None:
        self._call("DELETE", f"/projects/{project_id}")

    def list_sources(self, project_id: str) -> list[SourceOut]:
        return cast(
            list[SourceOut],
            self._json("GET", f"/projects/{project_id}/sources")["sources"],
        )

    def delete_source(self, project_id: str, source_id: str) -> None:
        self._call("DELETE", f"/projects/{project_id}/sources/{source_id}")

    def search(
        self,
        project_id: str,
        query: str,
        limit: int = 10,
        source_types: list[str] | None = None,
    ) -> SearchOut:
        return cast(
            SearchOut,
            self._json(
                "POST",
                f"/projects/{project_id}/search",
                json={"query": query, "limit": limit, "source_types": source_types},
            ),
        )

    def get_settings(self) -> SettingsOut:
        return cast(SettingsOut, self._json("GET", "/settings"))

    def get_providers(self) -> ProvidersOut:
        return cast(ProvidersOut, self._json("GET", "/providers"))

    def save_settings(self, roles: dict[str, dict[str, str]]) -> SettingsOut:
        return cast(
            SettingsOut,
            self._json(
                "PUT",
                "/settings",
                json={"roles": roles},
            ),
        )

    def add_sources(
        self, project_id: str, paths: list[str], source_type: str, copy: bool = False
    ) -> AddSourcesOut:
        return cast(
            AddSourcesOut,
            self._json(
                "POST",
                f"/projects/{project_id}/sources",
                json={"paths": paths, "source_type": source_type, "copy_into": copy},
            ),
        )

    def retry_source(self, project_id: str, source_id: str) -> SourceOut:
        return cast(
            SourceOut,
            self._json("POST", f"/projects/{project_id}/sources/{source_id}/retry"),
        )

    def related(self, project_id: str, record_id: int) -> RelatedOut:
        return cast(
            RelatedOut,
            self._json("GET", f"/projects/{project_id}/records/{record_id}/related"),
        )

    def get_record(self, project_id: str, record_id: int) -> RecordDetail:
        return cast(
            RecordDetail,
            self._json("GET", f"/projects/{project_id}/records/{record_id}"),
        )

    def chat_history(self, project_id: str) -> ChatMessagesOut:
        return cast(ChatMessagesOut, self._json("GET", f"/projects/{project_id}/chat"))

    def chat(self, project_id: str, question: str, request_id: str) -> ChatMessageOut:
        return cast(
            ChatMessageOut,
            self._json(
                "POST",
                f"/projects/{project_id}/chat",
                json={"question": question, "request_id": request_id},
                timeout=CHAT_TIMEOUT,
            ),
        )

    def cancel_chat(self, project_id: str, request_id: str) -> None:
        self._call(
            "POST", f"/projects/{project_id}/chat/{request_id}/cancel", timeout=5.0
        )

    def close(self) -> None:
        self._http.close()


def daemon_is_up(sock: Path | None = None) -> bool:
    sock = sock or paths.socket_path()
    try:
        with httpx2.Client(
            base_url=BASE_URL,
            transport=httpx2.HTTPTransport(uds=str(sock)),
            timeout=1.0,
        ) as client:
            return client.get("/health").status_code == 200
    except httpx2.HTTPError:
        return False


def ensure_daemon(sock: Path | None = None, timeout: float = 15.0) -> str:
    """Return 'running' or 'started'; raise RuntimeError with a readable reason."""
    sock = sock or paths.socket_path()
    if daemon_is_up(sock):
        return "running"

    executable = shutil.which("thinkshelf-daemon")
    if executable is None:
        raise RuntimeError("thinkshelf-daemon not found on PATH; run `uv sync`")

    log = paths.log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "ab") as handle:
        subprocess.Popen(
            [executable],
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=handle,
            start_new_session=True,
        )

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if daemon_is_up(sock):
            return "started"
        time.sleep(0.15)
    raise RuntimeError(f"daemon did not come up within {timeout:g}s; see {log}")
