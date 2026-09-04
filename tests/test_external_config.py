# 功能：验证外部配置密钥拒绝和 env 白名单加载。
import os
import traceback
from pathlib import Path

import pytest

from agent_mini.external_config import load_external_env_file, validate_external_url

ROOT = Path(__file__).resolve().parents[1]


def test_external_env_loader_ignores_unknown_keys(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "AGENT_MINI_PDF_PARSER=pymupdf\n"
        "AGENT_MINI_RERANKER_FUSION_RANK_WEIGHT=0.6\n"
        "EMBED_API_KEY=embed-secret\n"
        "EMBED_MAX_RETRIES=4\n"
        "EMBED_RETRY_BACKOFF_SECONDS=0.25\n"
        "UNRELATED_SECRET=must-not-load\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("EMBED_API_KEY", raising=False)
    monkeypatch.delenv("AGENT_MINI_PDF_PARSER", raising=False)
    monkeypatch.delenv("AGENT_MINI_RERANKER_FUSION_RANK_WEIGHT", raising=False)
    monkeypatch.delenv("EMBED_MAX_RETRIES", raising=False)
    monkeypatch.delenv("EMBED_RETRY_BACKOFF_SECONDS", raising=False)
    monkeypatch.delenv("UNRELATED_SECRET", raising=False)

    report = load_external_env_file(env_file)

    assert report.loaded_keys == (
        "AGENT_MINI_PDF_PARSER",
        "AGENT_MINI_RERANKER_FUSION_RANK_WEIGHT",
        "EMBED_API_KEY",
        "EMBED_MAX_RETRIES",
        "EMBED_RETRY_BACKOFF_SECONDS",
    )
    assert report.ignored_keys == ("UNRELATED_SECRET",)
    assert os.environ["EMBED_API_KEY"] == "embed-secret"
    assert os.environ["AGENT_MINI_PDF_PARSER"] == "pymupdf"
    assert os.environ["AGENT_MINI_RERANKER_FUSION_RANK_WEIGHT"] == "0.6"
    assert os.environ["EMBED_MAX_RETRIES"] == "4"
    assert os.environ["EMBED_RETRY_BACKOFF_SECONDS"] == "0.25"
    assert "UNRELATED_SECRET" not in os.environ


def test_external_verification_wrapper_allows_fusion_rank_weight():
    wrapper = (ROOT / "scripts" / "verify_external_qdrant_embedding.ps1").read_text(
        encoding="utf-8"
    )

    assert "AGENT_MINI_RERANKER_FUSION_RANK_WEIGHT" in wrapper


@pytest.mark.parametrize(
    "value",
    [
        "https://provider.example/v1",
        "http://localhost:8080/v1",
        "http://127.0.0.1:6333",
        "http://[::1]:6333",
    ],
)
def test_validate_external_url_allows_https_and_loopback_http(value):
    assert validate_external_url(value, field_name="provider URL") == value


@pytest.mark.parametrize(
    "value",
    [
        "http://provider.example/v1",
        "file:///tmp/provider",
        "https:///v1",
        "https://provider.example/v1#fragment",
        "https://api-secret@provider.example/v1",
    ],
)
def test_validate_external_url_rejects_unsafe_provider_urls(value):
    with pytest.raises(ValueError, match="provider URL"):
        validate_external_url(value, field_name="provider URL")


def test_validate_external_url_suppresses_raw_parser_cause():
    value = "https://provider.example:SENTINEL_PORT_SECRET/v1?token=SENTINEL_QUERY_SECRET"

    with pytest.raises(ValueError, match="provider URL") as caught:
        validate_external_url(value, field_name="provider URL")

    rendered = "".join(traceback.format_exception(caught.value))
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ is True
    assert "SENTINEL_PORT_SECRET" not in rendered
    assert "SENTINEL_QUERY_SECRET" not in rendered
    assert "token=" not in rendered
