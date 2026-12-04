"""A local OpenAI-compatible stub, so the chat path is tested over real HTTP."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from typing import Any

import uvicorn
from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse

DIM = 32


def _vector(text: str) -> list[float]:
    """Deterministic bag-of-words embedding: shared words mean shared directions."""
    buckets = [0.0] * DIM
    for token in re.findall(r"[a-z]{3,}", text.lower()):
        index = int(hashlib.sha256(token.encode()).hexdigest(), 16) % DIM
        buckets[index] += 1.0
    norm = sum(value * value for value in buckets) ** 0.5 or 1.0
    return [value / norm for value in buckets]


class StubModel:
    """Holds the small state the tests need to steer the stub."""

    def __init__(self) -> None:
        self.bad_chat_citation = False
        self.bad_marker = False
        self.smalltalk = False
        self.bad_smalltalk = False
        self.vision_calls = 0
        self.vision_fails = False
        self.vision_skips = False
        self.vision_contexts: list[str] = []
        self.embed_failures = 0
        self.last_vision_image_url = ""
        self.chat_calls = 0
        self.embed_calls = 0
        self.last_chat: dict[str, Any] | None = None
        self.base_url = ""

    def app(self) -> FastAPI:
        app = FastAPI()

        @app.post("/v1/chat/completions")
        def chat(body: dict[str, Any]) -> dict[str, Any]:
            self.chat_calls += 1
            prompt = body["messages"][-1]["content"]
            if isinstance(prompt, list):  # a multimodal (vision) request
                self.vision_calls += 1
                self.vision_contexts.append(
                    next(part["text"] for part in prompt if part["type"] == "text")
                )
                self.last_vision_image_url = next(
                    part["image_url"]["url"]
                    for part in prompt
                    if part["type"] == "image_url"
                )
                if self.vision_skips:
                    return {
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(
                                        {"important": False, "description": ""}
                                    )
                                }
                            }
                        ]
                    }
                if self.vision_fails:
                    return {"choices": [{"message": {"content": "not json at all"}}]}
                return {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "description": "A diagram showing the data "
                                        "flow of sparse attention between blocks."
                                    }
                                )
                            }
                        }
                    ]
                }
            system = body["messages"][0]["content"]
            if "current research project" not in system:
                # Ingest is model-free now; only the answer prompt should ever arrive.
                return {"choices": [{"message": {"content": "not json at all"}}]}
            self.last_chat = json.loads(prompt)
            if self.smalltalk or self.bad_smalltalk:
                content = {
                    "mode": "smalltalk",
                    "answer": "Hi there! Ask me about the project material.",
                    "citations": (
                        [record["record_id"] for record in self.last_chat["evidence"][:1]]
                        if self.bad_smalltalk
                        else []
                    ),
                    "insufficient": False,
                }
            elif not self.last_chat["evidence"]:
                content = {
                    "answer": "The project has no indexed material to cite.",
                    "citations": [],
                    "insufficient": True,
                }
            else:
                citations = (
                    [999_999]
                    if self.bad_chat_citation
                    else [record["record_id"] for record in self.last_chat["evidence"][:1]]
                )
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

        @app.post("/v1/embeddings", response_model=None)
        def embeddings(body: dict[str, Any]) -> Response | dict[str, Any]:
            self.embed_calls += 1
            if self.embed_failures:
                # LM Studio's answer when a JIT model load is canceled mid-swap.
                self.embed_failures -= 1
                return JSONResponse(
                    status_code=400,
                    content={"error": 'Failed to load model. Error: Operation canceled.'},
                )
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
