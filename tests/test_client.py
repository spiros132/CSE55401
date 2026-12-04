from typing import Any, override

import httpx2
import pytest

from thinkshelf.tui.client import CHAT_TIMEOUT, DaemonClient, DaemonError


def test_transport_errors_are_daemon_errors(tmp_path):
    client = DaemonClient(sock=tmp_path / "missing.sock")
    try:
        with pytest.raises(DaemonError, match="daemon request failed"):
            client.health()
    finally:
        client.close()


def test_read_timeout_is_reported_as_a_daemon_error(tmp_path, monkeypatch):
    client = DaemonClient(sock=tmp_path / "unused.sock")

    def timeout(*args, **kwargs):
        raise httpx2.ReadTimeout("slow")

    monkeypatch.setattr(client._http, "request", timeout)
    try:
        with pytest.raises(DaemonError, match="daemon request failed: slow"):
            client.health()
    finally:
        client.close()


def test_chat_timeout_covers_both_model_calls():
    assert CHAT_TIMEOUT.read is not None and CHAT_TIMEOUT.read > 2 * 180

    class CaptureClient(DaemonClient):
        request: tuple[str, str, dict[str, Any]]

        @override
        def _json(self, method: str, path: str, **kwargs: Any) -> Any:
            self.request = method, path, kwargs
            return {
                "id": 1,
                "role": "assistant",
                "content": "ok",
                "created_at": "now",
                "model": "local",
                "citations": [],
            }

    client = CaptureClient()
    client.chat("project", "question", "req-1")
    method, path, kwargs = client.request
    assert method == "POST"
    assert path == "/projects/project/chat"
    assert kwargs["json"] == {"question": "question", "request_id": "req-1"}
    assert kwargs["timeout"] is CHAT_TIMEOUT
