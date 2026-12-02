"""Model roles and app settings (FR-19)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from urllib.parse import urlparse

from thinkshelf.wire import Role

ROLES: tuple[Role, ...] = ("embedding", "small", "large")
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class NotConfigured(RuntimeError):
    """A required model role has no endpoint yet."""


class RemoteProviderBlocked(ValueError):
    """A non-local endpoint was configured without explicit opt-in (FR-23)."""


def is_local_endpoint(base_url: str) -> bool:
    host = (urlparse(base_url).hostname or "").lower()
    if not host:
        raise ValueError(f"invalid base_url: {base_url!r}")
    return host in LOCAL_HOSTS


def check_endpoint(base_url: str, remote_enabled: bool) -> None:
    if not remote_enabled and not is_local_endpoint(base_url):
        raise RemoteProviderBlocked(
            f"{base_url} is not a local endpoint; enable the remote provider first"
        )


def openai_base_url(base_url: str) -> str:
    """Use the OpenAI-compatible API root, accepting LM Studio's bare server URL."""
    endpoint = base_url.strip().rstrip("/")
    if urlparse(endpoint).path.rstrip("/").endswith("/v1"):
        return endpoint
    return f"{endpoint}/v1"


@dataclass(frozen=True)
class ModelRole:
    base_url: str
    model: str
    api_key_env: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "base_url", openai_base_url(self.base_url))


@dataclass(frozen=True)
class Settings:
    embedding: ModelRole | None = None
    small: ModelRole | None = None
    large: ModelRole | None = None
    remote_enabled: bool = False

    def roles(self) -> dict[Role, ModelRole | None]:
        return {name: getattr(self, name) for name in ROLES}


def load_settings(conn: sqlite3.Connection) -> Settings:
    stored = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM setting")}
    try:
        raw_roles = json.loads(stored.get("model_roles", "{}"))
    except json.JSONDecodeError:
        raw_roles = {}  # a corrupt row must not brick /health and the settings screen
    if not isinstance(raw_roles, dict):
        raw_roles = {}
    known = {
        name: ModelRole(**raw_roles[name])
        for name in ROLES
        if isinstance(raw_roles.get(name), dict)
    }
    return Settings(**known, remote_enabled=stored.get("remote_enabled") == "true")


def save_settings(conn: sqlite3.Connection, settings: Settings) -> None:
    """Persist roles and the remote flag; endpoints are validated by the caller."""
    roles = {name: role for name in ROLES if (role := getattr(settings, name))}
    payload = {name: role.__dict__ for name, role in roles.items()}
    with conn:
        for key, value in (
            ("model_roles", json.dumps(payload)),
            ("remote_enabled", "true" if settings.remote_enabled else "false"),
        ):
            conn.execute(
                "INSERT INTO setting (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
