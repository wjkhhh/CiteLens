# 功能：验证外部 HTTP 错误不会泄露服务正文或密钥。
from io import BytesIO
from urllib.error import HTTPError

import pytest

from agent_mini.libs.http import JsonHttpClient, JsonHttpError


def test_http_error_redacts_provider_body(monkeypatch):
    error = HTTPError(
        "https://provider.example/v1/embeddings",
        401,
        "unauthorized",
        {},
        BytesIO(b"provider-secret-response"),
    )

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr("agent_mini.libs.http.urlopen", fail)
    with pytest.raises(JsonHttpError) as captured:
        JsonHttpClient().request_json(
            "POST",
            "https://provider.example/v1/embeddings",
            headers={"Authorization": "Bearer api-secret"},
            payload={"input": ["hello"]},
        )

    message = str(captured.value)
    assert "HTTP 401" in message
    assert "provider.example" in message
    assert "provider-secret-response" not in message
    assert "api-secret" not in message


def test_invalid_response_bytes_are_reported_as_safe_json_error(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return b"\xffprovider-secret-response"

    monkeypatch.setattr("agent_mini.libs.http.urlopen", lambda *args, **kwargs: Response())
    with pytest.raises(JsonHttpError) as captured:
        JsonHttpClient().request_json("GET", "https://provider.example/v1/models")

    assert captured.value.reason == "invalid_json"
    assert "provider-secret-response" not in str(captured.value)
