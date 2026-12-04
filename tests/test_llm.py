import json
from typing import Any

import httpx2
import pytest

from thinkshelf.core.config import ModelRole
from thinkshelf.core.llm import LLMError, ModelClient


def test_chat_json_uses_prompt_and_validation_not_vendor_specific_json_mode():
    seen: dict[str, Any] = {}

    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.update(json.loads(request.content))
        return httpx2.Response(
            200,
            json={"choices": [{"message": {"content": '{"records": []}'}}]},
        )

    client = ModelClient(
        ModelRole("http://127.0.0.1:1234/v1", "local"),
        httpx2.Client(transport=httpx2.MockTransport(handle), base_url="http://test"),
    )

    assert client.chat_json("JSON only.", "No prose.") == {"records": []}
    assert "response_format" not in seen


def test_chat_json_reports_a_null_message_instead_of_crashing():
    client = ModelClient(
        ModelRole("http://127.0.0.1:1234/v1", "local"),
        httpx2.Client(
            transport=httpx2.MockTransport(
                lambda request: httpx2.Response(
                    200, json={"choices": [{"message": {"content": None}}]}
                )
            ),
            base_url="http://test",
        ),
    )

    with pytest.raises(LLMError, match="no text"):
        client.chat_json("JSON only.", "No prose.")
