"""OpenAI-compatible client for one configured model role (FR-19)."""

from __future__ import annotations

import base64
import json
import os
from typing import Any, cast

import httpx2

from thinkshelf.core.config import ModelRole

CHAT_TIMEOUT = httpx2.Timeout(180.0, connect=5.0)


class LLMError(RuntimeError):
    """A model call failed in a way the user can act on."""


def _chat_content(body: dict[str, Any], model: str) -> dict[str, Any]:
    """The parsed JSON object inside a chat completion's message content."""
    try:
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"unexpected chat response shape from {model}") from exc
    if not isinstance(content, str):
        # A reasoning model may answer with a null message; that is a model fault, not a crash.
        raise LLMError(f"{model} returned no text to parse as JSON")
    return parse_json_object(content)


def parse_json_object(content: str) -> dict[str, Any]:
    """Models like to wrap JSON in prose or fences; take the outermost object."""
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        text = text.rsplit("```", 1)[0]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise LLMError(f"model did not return JSON: {content[:200]!r}")
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LLMError(f"model returned invalid JSON ({exc}): {text[:200]!r}") from exc
    if not isinstance(parsed, dict):
        raise LLMError(f"model returned {type(parsed).__name__}, expected an object")
    return parsed


class ModelClient:
    def __init__(self, role: ModelRole, http: httpx2.Client | None = None) -> None:
        self.role = role
        self._http = http or httpx2.Client(
            base_url=role.base_url.rstrip("/"), timeout=CHAT_TIMEOUT
        )
        if role.api_key_env is not None and (
            key := os.environ.get(role.api_key_env, "")
        ):
            self._http.headers["Authorization"] = f"Bearer {key}"

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._http.post(path, json=payload)
        except (httpx2.HTTPError, httpx2.InvalidURL) as exc:
            raise LLMError(f"{self.role.model} at {self.role.base_url}: {exc}") from exc
        if response.status_code >= 400:
            raise LLMError(
                f"{self.role.model} returned HTTP {response.status_code}: "
                f"{response.text[:200].strip()}"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise LLMError(f"{self.role.model} returned a non-JSON body") from exc

    def chat_json(self, system: str, user: str) -> dict[str, Any]:
        body = self._post(
            "/chat/completions",
            {
                "model": self.role.model,
                "temperature": 0,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
        return _chat_content(body, self.role.model)

    def vision_json(
        self, system: str, user_text: str, image: bytes, mime: str
    ) -> dict[str, Any]:
        """One image plus text, as an OpenAI-compatible multimodal request."""
        url = f"data:{mime};base64,{base64.b64encode(image).decode()}"
        body = self._post(
            "/chat/completions",
            {
                "model": self.role.model,
                "temperature": 0,
                "messages": [
                    {"role": "system", "content": system},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": user_text},
                            {"type": "image_url", "image_url": {"url": url}},
                        ],
                    },
                ],
            },
        )
        return _chat_content(body, self.role.model)

    def close(self) -> None:
        self._http.close()

    def embed(self, texts: list[str]) -> list[list[float]]:
        body = self._post("/embeddings", {"model": self.role.model, "input": texts})
        try:
            vectors = [item["embedding"] for item in body["data"]]
        except (KeyError, TypeError) as exc:
            raise LLMError(
                f"unexpected embeddings response from {self.role.model}"
            ) from exc
        if len(vectors) != len(texts):
            raise LLMError(
                f"{self.role.model} returned {len(vectors)} embeddings for {len(texts)} inputs"
            )
        return cast(list[list[float]], vectors)
