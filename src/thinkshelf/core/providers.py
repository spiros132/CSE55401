"""Model discovery on locally running providers (FR-19).

Read-only: listing models never loads, unloads or downloads one, and nothing
here leaves the loopback interface (FR-23).
"""

from __future__ import annotations

import httpx2

from thinkshelf.core.config import ModelRole, openai_base_url
from thinkshelf.wire import DiscoveredModel, ModelProbe, ModelType, ProviderOut, Role

TIMEOUT = 1.5

# The providers this project supports, at their default loopback ports.
PROVIDERS = (
    ("LM Studio", "http://127.0.0.1:1234"),
    ("Ollama", "http://127.0.0.1:11434"),
)

# Which discovered model type may fill a role. Vision is an extra flag on llm.
ROLE_TYPES: dict[Role, tuple[ModelType, ...]] = {
    "embedding": ("embedding",),
    "chat": ("llm",),
    "vision": ("llm",),
}


def _lm_studio(client: httpx2.Client, base_url: str) -> list[DiscoveredModel]:
    response = client.get(f"{base_url}/api/v1/models")
    if response.status_code == 404:
        raise ValueError("no /api/v1/models; configure this role manually")
    response.raise_for_status()
    try:
        raw = response.json()["models"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("unexpected /api/v1/models response") from exc
    if not isinstance(raw, list):
        raise TypeError("unexpected /api/v1/models response")

    models: list[DiscoveredModel] = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("key"), str):
            continue
        capabilities = item.get("capabilities")
        models.append(
            {
                "model": item["key"],
                "type": "embedding" if item.get("type") == "embedding" else "llm",
                "vision": bool(capabilities.get("vision"))
                if isinstance(capabilities, dict)
                else False,
                "loaded": bool(item.get("loaded_instances")),
            }
        )
    return models


def _ollama(client: httpx2.Client, base_url: str) -> list[DiscoveredModel]:
    response = client.get(f"{base_url}/api/tags")
    response.raise_for_status()
    try:
        raw = response.json()["models"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("unexpected /api/tags response") from exc
    if not isinstance(raw, list):
        raise TypeError("unexpected /api/tags response")
    return [
        {
            "model": item["name"],
            # Ollama reports no type or vision flag; an embedding model is named like one.
            "type": "embedding" if "embed" in item["name"].lower() else "llm",
            "vision": False,
            "loaded": None,
        }
        for item in raw
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    ]


PARSERS = {"LM Studio": _lm_studio, "Ollama": _ollama}


def discover(client: httpx2.Client) -> list[ProviderOut]:
    """One entry per known provider, reachable or not. Never raises for a dead server."""
    found: list[ProviderOut] = []
    for name, base_url in PROVIDERS:
        entry: ProviderOut = {
            "name": name,
            "base_url": openai_base_url(base_url),
            "reachable": False,
            "error": None,
            "models": [],
        }
        try:
            entry["models"] = PARSERS[name](client, base_url)
            entry["reachable"] = True
        except (httpx2.HTTPError, httpx2.InvalidURL) as exc:
            entry["error"] = str(exc)[:160]
        except (ValueError, TypeError) as exc:
            entry["error"] = str(exc)
        found.append(entry)
    return found


def for_role(models: list[DiscoveredModel], role: Role) -> list[DiscoveredModel]:
    """Models a role may use: embedding models never fill a chat role, or the reverse.

    The vision role additionally requires a reported vision capability; providers
    that cannot report one (Ollama) leave manual entry as the way in.
    """
    if role == "vision":
        return [
            model
            for model in models
            if model["type"] in ROLE_TYPES[role] and model["vision"]
        ]
    return [model for model in models if model["type"] in ROLE_TYPES[role]]


def probe_role(role: ModelRole | None) -> ModelProbe:
    """Report whether an endpoint answers and exposes its configured model (FR-24)."""
    if role is None:
        return {"configured": False, "reachable": None, "model_available": None}
    url = role.base_url.rstrip("/") + "/models"
    try:
        with httpx2.Client(timeout=TIMEOUT) as client:
            response = client.get(url)
        if response.status_code != 200:
            return {
                "configured": True,
                "reachable": False,
                "model_available": None,
                "base_url": role.base_url,
                "model": role.model,
                "error": f"/models returned HTTP {response.status_code}",
            }
        try:
            models = response.json()["data"]
            available = role.model in {
                item["id"]
                for item in models
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            }
        except (KeyError, TypeError, ValueError):
            return {
                "configured": True,
                "reachable": True,
                "model_available": None,
                "base_url": role.base_url,
                "model": role.model,
                "error": "/models returned an invalid response",
            }
        return {
            "configured": True,
            "reachable": True,
            "model_available": available,
            "base_url": role.base_url,
            "model": role.model,
        }
    except (httpx2.HTTPError, httpx2.InvalidURL) as exc:
        return {
            "configured": True,
            "reachable": False,
            "model_available": None,
            "base_url": role.base_url,
            "model": role.model,
            "error": str(exc)[:160],
        }
