"""Filesystem locations. Shared by core, daemon and tui, so it stays free of domain logic."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "thinkshelf"


def data_dir() -> Path:
    """Everything ThinkShelf writes lives under one directory (FR-23)."""
    override = os.environ.get("THINKSHELF_DATA_DIR")
    if override is not None and override != "":
        # Absolute, so a daemon started from another directory still finds the same store.
        return Path(override).expanduser().resolve()
    base = os.environ.get("XDG_DATA_HOME")
    root = Path(base).expanduser() if base is not None and base != "" else Path.home() / ".local" / "share"
    return root / APP_NAME


def app_db_path() -> Path:
    return data_dir() / "app.db"


def project_dir(project_id: str) -> Path:
    return data_dir() / "projects" / project_id


def index_db_path(project_id: str) -> Path:
    return project_dir(project_id) / "index.db"


def socket_path() -> Path:
    return data_dir() / "daemon.sock"


def log_path() -> Path:
    return data_dir() / "daemon.log"


def lock_path() -> Path:
    return data_dir() / "daemon.lock"


def ensure_data_dir() -> Path:
    target = data_dir()
    target.mkdir(parents=True, exist_ok=True)
    target.chmod(0o700)
    return target
