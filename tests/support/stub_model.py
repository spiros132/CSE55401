"""A local OpenAI-compatible stub, so the pipeline is tested over real HTTP."""

from __future__ import annotations

import hashlib
import re
import threading
import time
from collections import Counter
from typing import Any

import uvicorn
from fastapi import FastAPI

DIM = 32
SECTION = re.compile(r"\[ordinal=(\d+)\] \(([^)]*)\)\n(.+?)(?=\n\n\[ordinal=|\Z)", re.DOTALL)


def _vector(text: str) -> list[float]:
    """Deterministic bag-of-words embedding: shared words mean shared directions."""
    buckets = [0.0] * DIM
    for token in re.findall(r"[a-z]{3,}", text.lower()):
        index = int(hashlib.sha256(token.encode()).hexdigest(), 16) % DIM
        buckets[index] += 1.0
    norm = sum(value * value for value in buckets) ** 0.5 or 1.0
    return [value / norm for value in buckets]


def _records_from(prompt: str) -> dict[str, Any]:
    records = []
    for ordinal, location, body in SECTION.findall(prompt):
        words = re.findall(r"[A-Za-z]{4,}", body)
        summary = " ".join(body.split())[:120]
        keywords = [word.lower() for word, _ in Counter(words).most_common(3)]
        records.append({"ordinal": int(ordinal), "summary": summary, "keywords": keywords})
    return {"records": records}


class StubModel:
    """Holds the small state the tests need to steer the stub."""

    def __init__(self) -> None:
        self.fail_next_chat = False
        self.reject_json = False
        self.chat_calls = 0
        self.embed_calls = 0
        self.base_url = ""

    def app(self) -> FastAPI:
        app = FastAPI()

        @app.post("/v1/chat/completions")
        def chat(body: dict[str, Any]) -> dict[str, Any]:
            self.chat_calls += 1
            prompt = body["messages"][-1]["content"]
            if self.fail_next_chat:
                self.fail_next_chat = False
                return {"choices": [{"message": {"content": "not json at all"}}]}
            if self.reject_json:
                return {"choices": [{"message": {"content": "{broken"}}]}
            content = _records_from(prompt)
            import json

            return {"choices": [{"message": {"content": json.dumps(content)}}]}

        @app.post("/v1/embeddings")
        def embeddings(body: dict[str, Any]) -> dict[str, Any]:
            self.embed_calls += 1
            inputs = body["input"]
            if isinstance(inputs, str):
                inputs = [inputs]
            return {"data": [{"embedding": _vector(text)} for text in inputs]}

        @app.get("/v1/models")
        def models() -> dict[str, Any]:
            return {"data": [{"id": "stub-small"}, {"id": "stub-embed"}]}

        return app


def serve(stub: StubModel) -> tuple[str, uvicorn.Server, threading.Thread]:
    config = uvicorn.Config(stub.app(), host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if server.started:
            break
        time.sleep(0.02)
    else:
        raise RuntimeError("stub model did not start")

    port = server.servers[0].sockets[0].getsockname()[1]
    return f"http://127.0.0.1:{port}/v1", server, thread
