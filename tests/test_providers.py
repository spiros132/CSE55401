import httpx2

from thinkshelf.core import providers
from thinkshelf.wire import DiscoveredModel


def client_for(routes: dict[str, httpx2.Response]) -> httpx2.Client:
    def handle(request: httpx2.Request) -> httpx2.Response:
        for prefix, response in routes.items():
            if str(request.url).startswith(prefix):
                return response
        raise httpx2.ConnectError(f"nothing listening at {request.url}")

    return httpx2.Client(transport=httpx2.MockTransport(handle), base_url="http://test")


LM_STUDIO = providers.PROVIDERS[0][1]
OLLAMA = providers.PROVIDERS[1][1]


def test_lm_studio_native_listing_reports_type_state_and_vision():
    routes = {
        f"{LM_STUDIO}/api/v1/models": httpx2.Response(
            200,
            json={
                "models": [
                    {
                        "type": "llm",
                        "key": "google/gemma-4-e2b",
                        "loaded_instances": [{"id": "gemma"}],
                        "capabilities": {"vision": True},
                    },
                    {
                        "type": "embedding",
                        "key": "text-embedding-nomic",
                        "loaded_instances": [],
                        "capabilities": {},
                    },
                ]
            },
        )
    }

    entry = providers.discover(client_for(routes))[0]

    assert entry["name"] == "LM Studio"
    assert entry["base_url"] == "http://127.0.0.1:1234/v1"
    assert entry["reachable"] is True
    assert entry["models"] == [
        {"model": "google/gemma-4-e2b", "type": "llm", "vision": True, "loaded": True},
        {
            "model": "text-embedding-nomic",
            "type": "embedding",
            "vision": False,
            "loaded": False,
        },
    ]


def test_lm_studio_malformed_capabilities_do_not_crash_discovery():
    routes = {
        f"{LM_STUDIO}/api/v1/models": httpx2.Response(
            200,
            json={"models": [{"key": "model-a", "capabilities": ["vision"]}]},
        )
    }

    entry = providers.discover(client_for(routes))[0]

    assert entry["reachable"] is True
    assert entry["models"] == [
        {"model": "model-a", "type": "llm", "vision": False, "loaded": False}
    ]


def test_ollama_listing_infers_embedding_models_from_the_name():
    routes = {
        f"{OLLAMA}/api/tags": httpx2.Response(
            200,
            json={
                "models": [{"name": "qwen2.5:3b"}, {"name": "nomic-embed-text:latest"}]
            },
        )
    }

    entry = providers.discover(client_for(routes))[1]

    assert entry["name"] == "Ollama"
    assert entry["base_url"] == "http://127.0.0.1:11434/v1"
    assert [model["model"] for model in entry["models"]] == [
        "qwen2.5:3b",
        "nomic-embed-text:latest",
    ]
    assert [model["type"] for model in entry["models"]] == ["llm", "embedding"]


def test_dead_providers_are_reported_not_raised():
    found = providers.discover(client_for({}))

    assert [entry["name"] for entry in found] == ["LM Studio", "Ollama"]
    assert [entry["reachable"] for entry in found] == [False, False]
    assert all(entry["error"] for entry in found)
    assert all(entry["models"] == [] for entry in found)


def test_lm_studio_error_body_with_status_200_is_not_taken_for_a_model_list():
    routes = {
        f"{LM_STUDIO}/api/v1/models": httpx2.Response(
            200, json={"error": "Unexpected endpoint or method."}
        )
    }

    entry = providers.discover(client_for(routes))[0]

    assert entry["reachable"] is False
    assert "unexpected" in (entry["error"] or "")


def test_lm_studio_without_the_native_route_points_at_manual_config():
    routes = {f"{LM_STUDIO}/api/v1/models": httpx2.Response(404)}

    entry = providers.discover(client_for(routes))[0]

    assert entry["reachable"] is False
    assert "manually" in (entry["error"] or "")


def test_roles_reject_the_wrong_model_type():
    models: list[DiscoveredModel] = [
        {"model": "chat", "type": "llm", "vision": True, "loaded": True},
        {"model": "emb", "type": "embedding", "vision": False, "loaded": False},
    ]

    assert [model["model"] for model in providers.for_role(models, "embedding")] == [
        "emb"
    ]
    assert [model["model"] for model in providers.for_role(models, "chat")] == ["chat"]
    assert [model["model"] for model in providers.for_role(models, "vision")] == [
        "chat"
    ]
    assert providers.for_role(
        [{"model": "chat", "type": "llm", "vision": False, "loaded": True}], "vision"
    ) == []
