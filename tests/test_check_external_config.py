# 功能：验证外部 Provider 配置诊断只输出安全字段。
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from agent_mini.config import Settings

SCRIPT_PATH = Path("scripts/check_external_config.py")


def _load_script_module():
    spec = importlib.util.spec_from_file_location("check_external_config", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_build_safe_diagnostic_redacts_query_and_credentials():
    module = _load_script_module()
    settings = Settings(
        embedding_provider="dashscope",
        embedding_dimension=2048,
        embedding_model="embedding-endpoint",
        embedding_base_url="https://embed-secret@ark.cn-beijing.volces.com/api/v3?token=hidden",
        embedding_api_key="embed-secret",
        embedding_max_retries=4,
        embedding_retry_backoff_seconds=0.25,
        vector_store_provider="qdrant",
        qdrant_url="https://qdrant.example/collections?api_key=hidden",
        qdrant_api_key="qdrant-secret",
        qdrant_vector_size=2048,
        vision_enabled=True,
        vision_provider="volcengine",
        vision_base_url="https://ark.cn-beijing.volces.com/api/v3?secret=hidden",
        vision_model_id="vision-endpoint",
        vision_api_key="vision-secret",
        vision_timeout=60,
        vision_max_images_per_pdf=20,
        vision_min_width=64,
        vision_min_height=64,
        vision_max_image_bytes=4194304,
    )

    diagnostic = module.build_safe_diagnostic(settings)
    encoded = json.dumps(diagnostic, ensure_ascii=False)

    assert diagnostic["embedding"]["provider"] == "dashscope"
    assert diagnostic["embedding"]["url"] == {
        "scheme": "https",
        "host": "ark.cn-beijing.volces.com",
    }
    assert diagnostic["embedding"]["api_key_configured"] is True
    assert diagnostic["embedding"]["max_retries"] == 4
    assert diagnostic["embedding"]["retry_backoff_seconds"] == 0.25
    assert set(diagnostic["vector_store"]) == {
        "provider",
        "url",
        "dimension",
        "timeout",
        "api_key_configured",
    }
    assert diagnostic["vector_store"]["url"] == {"scheme": "https", "host": "qdrant.example"}
    assert set(diagnostic["llm"]) == {
        "provider",
        "url",
        "model",
        "timeout",
        "api_key_configured",
    }
    assert set(diagnostic["vision"]) == {
        "provider",
        "url",
        "model",
        "api_key_configured",
        "limits",
    }
    assert diagnostic["vision"]["provider"] == "volcengine"
    assert diagnostic["vision"]["url"] == {
        "scheme": "https",
        "host": "ark.cn-beijing.volces.com",
    }
    assert diagnostic["vision"]["model"] == "vision-endpoint"
    assert diagnostic["vision"]["api_key_configured"] is True
    assert diagnostic["vision"]["limits"] == {
        "timeout": 60,
        "max_images_per_pdf": 20,
        "min_width": 64,
        "min_height": 64,
        "max_image_bytes": 4194304,
    }
    assert "vision-secret" not in encoded
    assert "embed-secret" not in encoded
    assert "qdrant-secret" not in encoded
    assert "token=hidden" not in encoded
    assert "secret=hidden" not in encoded
    assert "api_key=hidden" not in encoded


def test_cli_outputs_safe_diagnostic_json(tmp_path, monkeypatch):
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        "providers:\n"
        "  embedding: openai_compatible\n"
        "  embedding_dimension: 2048\n"
        "  vector_store: qdrant\n"
        "  vision: volcengine\n"
        "embedding:\n"
        "  base_url: https://ark.cn-beijing.volces.com/api/v3?token=hidden\n"
        "  model: embedding-endpoint\n"
        "vision:\n"
        "  enabled: true\n"
        "  base_url: https://ark.cn-beijing.volces.com/api/v3?secret=hidden\n"
        "  model: vision-endpoint\n"
        "qdrant:\n"
        "  url: https://qdrant.example?api_key=hidden\n"
        "  vector_size: 2048\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("VISION_API_KEY", "vision-secret")

    result = subprocess.run(
        [sys.executable, "scripts/check_external_config.py", "--settings", str(settings_path)],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    diagnostic = json.loads(result.stdout)
    assert diagnostic["vision"]["api_key_configured"] is True
    assert "enabled" not in diagnostic["vision"]
    assert "answer_enabled" not in diagnostic["llm"]
    assert "collection" not in diagnostic["vector_store"]
    assert diagnostic["vision"]["url"] == {
        "scheme": "https",
        "host": "ark.cn-beijing.volces.com",
    }
    assert "vision-secret" not in result.stdout
    assert "secret=hidden" not in result.stdout
    assert "api_key=hidden" not in result.stdout
