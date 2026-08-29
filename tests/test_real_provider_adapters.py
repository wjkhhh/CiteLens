# 功能：验证真实服务 provider adapter 的 HTTP 请求与响应解析契约。
from __future__ import annotations

import pytest

from agent_mini.libs.embedding.openai_compatible import OpenAICompatibleEmbedding
from agent_mini.libs.llm.openai_compatible import OpenAICompatibleLLM


class FakeJsonHttpClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def request_json(self, method, url, *, headers=None, payload=None, timeout=30):
        self.requests.append(
            {"method": method, "url": url, "headers": headers or {}, "payload": payload}
        )
        return self.responses.pop(0)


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
