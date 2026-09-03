# 功能：验证真实服务 provider adapter 的 HTTP 请求与响应解析契约。
from __future__ import annotations

from http.client import IncompleteRead

import pytest

import agent_mini.libs.http as http_module
from agent_mini.libs.embedding.openai_compatible import OpenAICompatibleEmbedding
from agent_mini.libs.http import JsonHttpClient, JsonHttpError
from agent_mini.libs.llm.openai_compatible import OpenAICompatibleLLM


class FakeJsonHttpClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def request_json(self, method, url, *, headers=None, payload=None, timeout=30):
        self.requests.append(
            {"method": method, "url": url, "headers": headers or {}, "payload": payload}
        )
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_openai_compatible_embedding_posts_embeddings_and_returns_vectors():
    http = FakeJsonHttpClient(
        [
            {
                "data": [
                    {"embedding": [0.1, 0.2]},
                    {"embedding": [0.3, 0.4]},
                ]
            }
        ]
    )
    embedding = OpenAICompatibleEmbedding(
        api_key="secret",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="text-embedding-v3",
        dimension=2,
        http=http,
    )

    vectors = embedding.embed_texts(["alpha", "beta"])

    assert vectors == [[0.1, 0.2], [0.3, 0.4]]
    request = http.requests[0]
    assert request["method"] == "POST"
    assert request["url"].endswith("/embeddings")
    assert request["headers"]["Authorization"] == "Bearer secret"
    assert request["payload"] == {"model": "text-embedding-v3", "input": ["alpha", "beta"]}


def test_openai_compatible_llm_posts_chat_completion_and_returns_text():
    http = FakeJsonHttpClient([{"choices": [{"message": {"content": "pong"}}]}])
    llm = OpenAICompatibleLLM(
        api_key="secret",
        base_url="https://api.deepseek.com/v1",
        model="deepseek-v4-pro",
        http=http,
    )

    output = llm.generate("ping", system_prompt="You are concise.")

    assert output == "pong"
    request = http.requests[0]
    assert request["method"] == "POST"
    assert request["url"].endswith("/chat/completions")
    assert request["payload"]["model"] == "deepseek-v4-pro"
    assert request["payload"]["messages"] == [
        {"role": "system", "content": "You are concise."},
        {"role": "user", "content": "ping"},
    ]


def test_openai_compatible_embedding_batches_requests_and_preserves_order():
    http = FakeJsonHttpClient(
        [
            {"data": [{"embedding": [0.1]}, {"embedding": [0.2]}]},
            {"data": [{"embedding": [0.3]}]},
        ]
    )
    embedding = OpenAICompatibleEmbedding(
        api_key="secret",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="text-embedding-v3",
        dimension=1,
        batch_size=2,
        http=http,
    )

    vectors = embedding.embed_texts(["alpha", "beta", "gamma"])

    assert vectors == [[0.1], [0.2], [0.3]]
    assert [request["payload"]["input"] for request in http.requests] == [
        ["alpha", "beta"],
        ["gamma"],
    ]


def test_openai_compatible_embedding_retries_transient_failure_with_exponential_backoff():
    http = FakeJsonHttpClient(
        [
            JsonHttpError(reason="timeout", host="embedding.example"),
            JsonHttpError(reason="http_error", host="embedding.example", status_code=503),
            {"data": [{"embedding": [0.1, 0.2]}]},
        ]
    )
    delays: list[float] = []
    embedding = OpenAICompatibleEmbedding(
        api_key="secret",
        base_url="https://embedding.example/v1",
        model="embedding-model",
        dimension=2,
        max_retries=2,
        retry_backoff_seconds=1.0,
        sleeper=delays.append,
        http=http,
    )

    vectors = embedding.embed_texts(["alpha"])

    assert vectors == [[0.1, 0.2]]
    assert len(http.requests) == 3
    assert delays == [1.0, 2.0]


@pytest.mark.parametrize(
    "error",
    [
        JsonHttpError(reason="http_error", host="embedding.example", status_code=401),
        JsonHttpError(reason="invalid_json", host="embedding.example"),
    ],
)
def test_openai_compatible_embedding_does_not_retry_permanent_failure(error):
    http = FakeJsonHttpClient([error])
    delays: list[float] = []
    embedding = OpenAICompatibleEmbedding(
        api_key="secret",
        base_url="https://embedding.example/v1",
        model="embedding-model",
        max_retries=2,
        retry_backoff_seconds=1.0,
        sleeper=delays.append,
        http=http,
    )

    with pytest.raises(JsonHttpError) as caught:
        embedding.embed_texts(["alpha"])

    assert caught.value is error
    assert len(http.requests) == 1
    assert delays == []


@pytest.mark.parametrize(
    "error",
    [
        JsonHttpError(reason="url_error", host="embedding.example"),
        JsonHttpError(reason="http_error", host="embedding.example", status_code=408),
        JsonHttpError(reason="http_error", host="embedding.example", status_code=429),
    ],
)
def test_openai_compatible_embedding_retries_other_transient_failures(error):
    http = FakeJsonHttpClient([error, {"data": [{"embedding": [0.1, 0.2]}]}])
    delays: list[float] = []
    embedding = OpenAICompatibleEmbedding(
        api_key="secret",
        base_url="https://embedding.example/v1",
        model="embedding-model",
        dimension=2,
        max_retries=1,
        retry_backoff_seconds=0.5,
        sleeper=delays.append,
        http=http,
    )

    vectors = embedding.embed_texts(["alpha"])

    assert vectors == [[0.1, 0.2]]
    assert len(http.requests) == 2
    assert delays == [0.5]


def test_openai_compatible_embedding_retries_incomplete_http_response(monkeypatch):
    """响应体传输中断未被 HTTP 层归一化时，本测试必须失败。"""
    responses: list[bytes | Exception] = [
        IncompleteRead(b'{"data":['),
        b'{"data":[{"embedding":[0.1,0.2]}]}',
    ]

    class FakeResponse:
        def __init__(self, payload: bytes | Exception) -> None:
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def read(self) -> bytes:
            if isinstance(self.payload, Exception):
                raise self.payload
            return self.payload

    monkeypatch.setattr(
        http_module,
        "urlopen",
        lambda _request, timeout: FakeResponse(responses.pop(0)),
    )
    delays: list[float] = []
    embedding = OpenAICompatibleEmbedding(
        api_key="secret",
        base_url="https://embedding.example/v1",
        model="embedding-model",
        dimension=2,
        max_retries=1,
        retry_backoff_seconds=0.5,
        sleeper=delays.append,
        http=JsonHttpClient(),
    )

    vectors = embedding.embed_texts(["alpha"])

    assert vectors == [[0.1, 0.2]]
    assert responses == []
    assert delays == [0.5]


@pytest.mark.parametrize(
    ("provider", "base_url"),
    [
        ("embedding", "http://provider.example/v1"),
        ("llm", "https://api-secret@provider.example/v1"),
    ],
)
def test_openai_compatible_adapters_reject_unsafe_base_urls(provider, base_url):
    with pytest.raises(ValueError):
        if provider == "embedding":
            OpenAICompatibleEmbedding(api_key="secret", base_url=base_url, model="test")
        else:
            OpenAICompatibleLLM(api_key="secret", base_url=base_url, model="test")
