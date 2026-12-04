"""A local OpenAI-compatible stub, so the pipeline is tested over real HTTP."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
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
        summary = " ".join(body.split())[:120]
        records.append({"ordinal": int(ordinal), "summary": summary})
    return {"records": records}


def _graph_from() -> dict[str, Any]:
    """One shared pair, so every stub record links to the others in a small project."""
    return {
        "entities": [
            {
                "entity_name": "Stub Entity",
                "entity_type": "Concept",
                "entity_description": "A shared stub entity.",
            },
            {
                "entity_name": "Stub Topic",
                "entity_type": "Concept",
                "entity_description": "A second stub entity.",
            },
        ],
        "relationships": [
            {
                "source_entity": "Stub Entity",
                "target_entity": "Stub Topic",
                "relation": "relates to",
                "relationship_description": "The stub links them.",
            }
        ],
    }


class StubModel:
    """Holds the small state the tests need to steer the stub."""

    def __init__(self) -> None:
        self.fail_next_chat = False
        self.reject_json = False
        self.bad_graph = False
        self.bad_chat_citation = False
        self.bad_marker = False
        self.null_content = False
        self.chat_calls = 0
        self.graph_calls = 0
        self.embed_calls = 0
        self.last_chat: dict[str, Any] | None = None
        self.base_url = ""

    def app(self) -> FastAPI:
        app = FastAPI()

        @app.post("/v1/chat/completions")
        def chat(body: dict[str, Any]) -> dict[str, Any]:
            self.chat_calls += 1
            prompt = body["messages"][-1]["content"]
            system = body["messages"][0]["content"]
            if self.null_content:
                return {"choices": [{"message": {"content": None}}]}
            if "current research project" in system:
                self.last_chat = json.loads(prompt)
                citations = [999_999] if self.bad_chat_citation else [
                    record["record_id"] for record in self.last_chat["evidence"][:1]
                ]
                content = {
                    "answer": (
                        "The evidence supports this conclusion [1] and [3]."
                        if self.bad_marker
                        else "The evidence supports this conclusion [1]."
                    ),
                    "citations": citations,
                    "insufficient": False,
                }
                return {"choices": [{"message": {"content": json.dumps(content)}}]}
            if "entity-relation triplets" in system:
                self.graph_calls += 1
                if self.bad_graph:
                    return {"choices": [{"message": {"content": "not json at all"}}]}
                return {"choices": [{"message": {"content": json.dumps(_graph_from())}}]}
            if self.fail_next_chat:
                self.fail_next_chat = False
                return {"choices": [{"message": {"content": "not json at all"}}]}
            if self.reject_json:
                return {"choices": [{"message": {"content": "{broken"}}]}
            content = _records_from(prompt)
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
