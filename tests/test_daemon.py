from typing import Any

from fastapi.testclient import TestClient

from tests.support.stub_model import StubModel, serve
from thinkshelf import paths
from thinkshelf.core import db, providers
from thinkshelf.daemon.app import create_app


def seed_roles(roles_json: str) -> None:
    """Write settings the way a second process would; the daemon re-reads on each request."""
    conn = db.open_app_db(paths.app_db_path())
    with conn:
        conn.execute(
            "INSERT INTO setting (key, value) VALUES ('model_roles', ?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (roles_json,),
        )
    conn.close()


def readiness(client: TestClient) -> dict[str, Any]:
    response = client.get("/health")
    assert response.status_code == 200
    return response.json()


def test_health_reports_unconfigured_models(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as client:
        body = readiness(client)
    assert body["status"] == "ok"
    assert body["data_dir"] == str(tmp_path)
    assert body["extensions"] == [".docx", ".markdown", ".md", ".pdf", ".pptx", ".txt"]
    assert body["models"] == {
        "embedding": {"configured": False, "reachable": None, "model_available": None},
        "chat": {"configured": False, "reachable": None, "model_available": None},
        "vision": {"configured": False, "reachable": None, "model_available": None},
    }


def test_health_probes_configured_role(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as client:
        seed_roles(
            '{"chat": {"base_url": "http://127.0.0.1:1/v1", "model": "dead:1b"}}'
        )
        body = readiness(client)
    chat = body["models"]["chat"]
    assert chat["configured"] is True
    assert chat["reachable"] is False
    assert chat["model_available"] is None
    assert chat["model"] == "dead:1b"


def test_health_checks_every_role(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as client:
        seed_roles(
            """{
              "embedding": {"base_url": "http://127.0.0.1:11434/v1", "model": "nomic-embed-text"},
              "chat": {"base_url": "http://127.0.0.1:1234/v1", "model": "qwen2.5:14b"},
              "vision": {"base_url": "http://127.0.0.1:1234/v1", "model": "qwen2.5:14b"}
            }"""
        )
        body = readiness(client)
    assert set(body["models"]) == {"embedding", "chat", "vision"}
    assert all(info["configured"] for info in body["models"].values())


def test_malformed_model_url_does_not_break_health(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path))
    with TestClient(create_app()) as client:
        seed_roles('{"chat": {"base_url": "http://", "model": "whatever"}}')
        body = readiness(client)

    assert body["status"] == "ok"
    assert body["models"]["chat"]["configured"] is True
    assert body["models"]["chat"]["reachable"] is False


def test_health_checks_the_selected_model_is_available(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path))
    base_url, server, thread = serve(StubModel())
    try:
        with TestClient(create_app()) as client:
            seed_roles(
                f'{{"chat": {{"base_url": "{base_url}", "model": "stub-small"}}, '
                f'"embedding": {{"base_url": "{base_url}", "model": "missing"}}}}'
            )
            body = readiness(client)
    finally:
        server.should_exit = True
        thread.join(timeout=5)

    assert body["models"]["chat"]["reachable"] is True
    assert body["models"]["chat"]["model_available"] is True
    assert body["models"]["embedding"]["reachable"] is True
    assert body["models"]["embedding"]["model_available"] is False


def test_providers_route_offers_each_model_only_to_the_roles_that_can_use_it(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path))
    found = [
        {
            "name": "LM Studio",
            "base_url": "http://127.0.0.1:1234/v1",
            "reachable": True,
            "error": None,
            "models": [
                {"model": "chat-9b", "type": "llm", "vision": True, "loaded": True},
                {
                    "model": "embed-a",
                    "type": "embedding",
                    "vision": False,
                    "loaded": False,
                },
            ],
        }
    ]
    monkeypatch.setattr(providers, "discover", lambda client: found)

    with TestClient(create_app()) as client:
        response = client.get("/providers")

    assert response.status_code == 200
    body = response.json()
    assert body["providers"] == [
        {"name": "LM Studio", "reachable": True, "error": None}
    ]
    assert [model["model"] for model in body["roles"]["embedding"]] == ["embed-a"]
    assert [model["model"] for model in body["roles"]["chat"]] == ["chat-9b"]
    assert body["roles"]["chat"][0]["provider"] == "LM Studio"
    assert body["roles"]["chat"][0]["vision"] is True
