"""Model roles and app settings (FR-19)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

ROLES = ("embedding", "small", "large")


@dataclass(frozen=True)
class ModelRole:
    base_url: str
    model: str
    api_key_env: str | None = None


@dataclass(frozen=True)
class Settings:
    embedding: ModelRole | None = None
    small: ModelRole | None = None
    large: ModelRole | None = None
    remote_enabled: bool = False

    def roles(self) -> dict[str, ModelRole | None]:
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
