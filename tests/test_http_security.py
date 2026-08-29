# 功能：验证外部 HTTP 错误不会泄露服务正文或密钥。
from http.client import InvalidURL
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest

from agent_mini.libs.http import JsonHttpClient, JsonHttpError


class FakeResponse:
    def __init__(self, body: bytes = b"{}", *, error: Exception | None = None) -> None:
        self.body = body
        self.error = error

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        if self.error is not None:
            raise self.error
        return self.body


def _assert_safe_error(
    error: JsonHttpError,
    *,
    reason: str,
    host: str = "provider.example",
) -> None:
    assert error.reason == reason
    assert error.host == host
    message = str(error)
    assert host in message
    for forbidden in (
        "SENTINEL_QUERY_SECRET",
        "SENTINEL_HEADER_SECRET",
        "SENTINEL_PAYLOAD_SECRET",
        "SENTINEL_TRANSPORT_SECRET",
        "SENTINEL_RESPONSE_BODY",
        "token=",
        "/private/path",
    ):
        assert forbidden not in message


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


def test_timeout_is_normalized_without_leaking_query_or_request_secrets(monkeypatch):
    def fail(*_args, **_kwargs):
        raise TimeoutError("SENTINEL_TRANSPORT_SECRET")

    monkeypatch.setattr("agent_mini.libs.http.urlopen", fail)

    with pytest.raises(JsonHttpError) as caught:
        JsonHttpClient().request_json(
            "POST",
            "https://provider.example/private/path?token=SENTINEL_QUERY_SECRET",
            headers={"Authorization": "Bearer SENTINEL_HEADER_SECRET"},
            payload={"input": "SENTINEL_PAYLOAD_SECRET"},
        )

    _assert_safe_error(caught.value, reason="timeout")


@pytest.mark.parametrize(
    ("transport_error", "reason"),
    [
        (URLError(TimeoutError("SENTINEL_TRANSPORT_SECRET")), "timeout"),
        (URLError(OSError("SENTINEL_TRANSPORT_SECRET")), "url_error"),
        (ValueError("invalid URL /private/path?token=SENTINEL_QUERY_SECRET"), "url_error"),
        (OSError("SENTINEL_TRANSPORT_SECRET"), "url_error"),
        (InvalidURL("invalid URL /private/path?token=SENTINEL_QUERY_SECRET"), "url_error"),
    ],
)
def test_transport_failures_are_normalized_and_redacted(
    monkeypatch,
    transport_error,
    reason,
):
    def fail(*_args, **_kwargs):
        raise transport_error

    monkeypatch.setattr("agent_mini.libs.http.urlopen", fail)

    with pytest.raises(JsonHttpError) as caught:
        JsonHttpClient().request_json(
            "GET",
            "https://provider.example/private/path?token=SENTINEL_QUERY_SECRET",
        )

    _assert_safe_error(caught.value, reason=reason)


def test_request_construction_value_error_is_normalized_before_transport(monkeypatch):
    def fail_request(*_args, **_kwargs):
        raise ValueError("invalid URL /private/path?token=SENTINEL_QUERY_SECRET")

    def unexpected_transport(*_args, **_kwargs):
        raise AssertionError("transport must not run when request construction fails")

    monkeypatch.setattr("agent_mini.libs.http.Request", fail_request)
    monkeypatch.setattr("agent_mini.libs.http.urlopen", unexpected_transport)

    with pytest.raises(JsonHttpError) as caught:
        JsonHttpClient().request_json(
            "GET",
            "https://provider.example/private/path?token=SENTINEL_QUERY_SECRET",
        )

    _assert_safe_error(caught.value, reason="url_error")


def test_request_payload_json_encoding_failure_is_normalized_before_transport(monkeypatch):
    def unexpected_transport(*_args, **_kwargs):
        raise AssertionError("transport must not run when payload encoding fails")

    monkeypatch.setattr("agent_mini.libs.http.urlopen", unexpected_transport)
    payload = {"secret": "SENTINEL_PAYLOAD_SECRET"}
    payload["self"] = payload

    with pytest.raises(JsonHttpError) as caught:
        JsonHttpClient().request_json(
            "POST",
            "https://provider.example/private/path?token=SENTINEL_QUERY_SECRET",
            payload=payload,
        )

    _assert_safe_error(caught.value, reason="invalid_json")


def test_response_read_oserror_is_normalized_and_redacted(monkeypatch):
    monkeypatch.setattr(
        "agent_mini.libs.http.urlopen",
        lambda *_args, **_kwargs: FakeResponse(
            error=OSError("SENTINEL_RESPONSE_BODY /private/path")
        ),
    )

    with pytest.raises(JsonHttpError) as caught:
        JsonHttpClient().request_json(
            "GET",
            "https://provider.example/private/path?token=SENTINEL_QUERY_SECRET",
        )

    _assert_safe_error(caught.value, reason="url_error")


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (b"", "empty_response"),
        (b'{"secret":"SENTINEL_RESPONSE_BODY"', "invalid_json"),
        (b'["SENTINEL_RESPONSE_BODY"]', "non_object_response"),
    ],
)
def test_response_shape_failures_are_normalized_and_redacted(monkeypatch, body, reason):
    monkeypatch.setattr(
        "agent_mini.libs.http.urlopen",
        lambda *_args, **_kwargs: FakeResponse(body),
    )

    with pytest.raises(JsonHttpError) as caught:
        JsonHttpClient().request_json(
            "GET",
            "https://provider.example/private/path?token=SENTINEL_QUERY_SECRET",
        )

    _assert_safe_error(caught.value, reason=reason)


def test_invalid_response_bytes_are_reported_as_safe_json_error(monkeypatch):
    monkeypatch.setattr(
        "agent_mini.libs.http.urlopen",
        lambda *_args, **_kwargs: FakeResponse(b"\xffprovider-secret-response"),
    )
    with pytest.raises(JsonHttpError) as captured:
        JsonHttpClient().request_json("GET", "https://provider.example/v1/models")

    assert captured.value.reason == "invalid_json"
    assert "provider-secret-response" not in str(captured.value)
