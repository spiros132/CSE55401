"""HTTP client for the daemon, plus the on-demand daemon start."""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

import httpx2

from thinkshelf import paths

BASE_URL = "http://thinkshelf"


class DaemonError(RuntimeError):
    """A readable message from the daemon, safe to show in the UI."""


class DaemonClient:
    def __init__(self, sock: Path | None = None, timeout: float = 30.0) -> None:
        self.sock = sock or paths.socket_path()
        self._http = httpx2.Client(
            base_url=BASE_URL,
            transport=httpx2.HTTPTransport(uds=str(self.sock)),
            timeout=timeout,
        )

    def _call(self, method: str, path: str, **kwargs) -> dict | None:
        response = self._http.request(method, path, **kwargs)
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise DaemonError(str(detail))
        return response.json() if response.content else None

    def _json(self, method: str, path: str, **kwargs) -> dict:
        body = self._call(method, path, **kwargs)
        if body is None:
            raise DaemonError(f"daemon returned no body for {method} {path}")
        return body

    def health(self) -> dict:
        return self._json("GET", "/health")

    def list_projects(self) -> list[dict]:
        return self._json("GET", "/projects")["projects"]

    def create_project(self, name: str, description: str = "") -> dict:
        return self._json("POST", "/projects", json={"name": name, "description": description})

    def rename_project(self, project_id: str, name: str) -> dict:
        return self._json("PATCH", f"/projects/{project_id}", json={"name": name})

    def delete_project(self, project_id: str) -> None:
        self._call("DELETE", f"/projects/{project_id}")

    def list_sources(self, project_id: str) -> list[dict]:
        return self._json("GET", f"/projects/{project_id}/sources")["sources"]

    def search(
        self, project_id: str, query: str, limit: int = 10, source_types: list[str] | None = None
    ) -> dict:
        return self._json(
            "POST",
            f"/projects/{project_id}/search",
            json={"query": query, "limit": limit, "source_types": source_types},
        )

    def get_settings(self) -> dict:
        return self._json("GET", "/settings")

    def save_settings(self, roles: dict, remote_enabled: bool = False) -> dict:
        return self._json(
            "PUT", "/settings", json={"roles": roles, "remote_enabled": remote_enabled}
        )

    def add_sources(self, project_id: str, paths: list[str], source_type: str) -> dict:
        return self._json(
            "POST",
            f"/projects/{project_id}/sources",
            json={"paths": paths, "source_type": source_type},
        )

    def retry_source(self, project_id: str, source_id: str) -> dict:
        return self._json("POST", f"/projects/{project_id}/sources/{source_id}/retry")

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
        raise RuntimeError("thinkshelf-daemon not found on PATH; run `uv sync --all-extras`")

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
