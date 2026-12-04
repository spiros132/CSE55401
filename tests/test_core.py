import sqlite3

from thinkshelf import paths
from thinkshelf.core import config, db


def test_data_dir_honours_env(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path))
    assert paths.data_dir() == tmp_path
    assert paths.ensure_data_dir() == tmp_path
    assert paths.socket_path() == tmp_path / "daemon.sock"


def test_data_dir_is_private(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path / "store"))
    assert paths.ensure_data_dir().stat().st_mode & 0o777 == 0o700


def test_settings_default_to_unconfigured(monkeypatch, tmp_path):
    conn = db.open_app_db(tmp_path / "app.db")
    settings = config.load_settings(conn)
    assert settings.roles() == {"embedding": None, "chat": None, "vision": None}


def test_settings_round_trip(monkeypatch, tmp_path):
    conn = db.open_app_db(tmp_path / "app.db")
    conn.executescript(
        """
        INSERT INTO setting (key, value) VALUES
          ('model_roles', '{"chat": {"base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:3b"}}'),
          ('remote_enabled', 'true');
        """
    )
    settings = config.load_settings(conn)
    # The stale remote_enabled key from an older app.db must be ignored, not crash loading.
    assert settings.chat == config.ModelRole("http://127.0.0.1:11434/v1", "qwen2.5:3b")


def test_migrate_is_idempotent(tmp_path):
    conn = db.open_app_db(tmp_path / "app.db")
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    tables = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {"project", "setting", "job", "chat_message"} <= tables
    assert db.migrate(conn, db.APP_MIGRATIONS) == 2


def test_job_requires_known_project(tmp_path):
    conn = db.open_app_db(tmp_path / "app.db")
    try:
        conn.execute(
            "INSERT INTO job (project_id, kind, created_at) VALUES ('nope', 'extract', 'now')"
        )
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("foreign key was not enforced")


def test_corrupt_model_roles_json_falls_back_to_defaults(tmp_path):
    conn = db.open_app_db(tmp_path / "app.db")
    conn.execute(
        "INSERT INTO setting (key, value) VALUES ('model_roles', 'not json at all')"
    )

    settings = config.load_settings(conn)

    assert settings.roles() == {"embedding": None, "chat": None, "vision": None}


def test_data_dir_overrides_are_made_absolute(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("THINKSHELF_DATA_DIR", "relative-store")

    assert paths.data_dir() == tmp_path / "relative-store"


def test_lm_studio_bare_server_url_uses_its_openai_api(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path))
    conn = db.open_app_db()
    conn.execute(
        "INSERT INTO setting (key, value) VALUES ('model_roles', ?)",
        (
            '{"chat": {"base_url": "http://127.0.0.1:1234", "model": "gemma"}, '
            '"small": {"base_url": "http://127.0.0.1:1/v1", "model": "gone"}}',
        ),
    )

    settings = config.load_settings(conn)

    # Stale small/large keys from an older app.db are ignored; chat is the only llm role.
    assert settings.chat == config.ModelRole("http://127.0.0.1:1234/v1", "gemma")


def test_index_migration_replaces_the_keyword_graph(tmp_path):
    conn = db.connect(tmp_path / "index.db")
    db.migrate(
        conn,
        {1: db.INDEX_SCHEMA_V1, 2: db.INDEX_SCHEMA_V2, 3: db.INDEX_SCHEMA_V3},
    )
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 3

    db.migrate(conn, db.INDEX_MIGRATIONS)

    tables = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {"entity", "record_entity", "relationship", "record_graph"} <= tables
    assert "concept" not in tables
    assert "record_concept" not in tables
    conn.close()
