# 功能：验证 MCP 正式入口可显式加载安全 env 文件并传入检索配置。
from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "mcp_server.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("runtime_mcp", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_mcp_cli_loads_explicit_env_before_creating_pipeline(tmp_path, monkeypatch) -> None:
    """MCP 入口无法接收 env 路径或加载顺序错误时，本测试必须失败。"""
    module = _load_script()
    monkeypatch.delenv("EMBED_API_KEY", raising=False)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("project:\n  name: mcp-runtime\n", encoding="utf-8")
    env_path = tmp_path / "runtime.env"
    env_path.write_text("EMBED_API_KEY=mcp-secret\n", encoding="utf-8")
    captured: dict[str, object] = {}

    def fake_create_pipeline(settings):
        captured["api_key"] = settings.embedding_api_key
        return object()

    class FakeServer:
        def __init__(
            self,
            pipeline_factory,
            *,
            default_top_k: int,
            default_collection: str,
            list_documents_fn=None,
            get_document_fn=None,
        ) -> None:
            captured["default_top_k"] = default_top_k
            captured["default_collection"] = default_collection
            captured["has_document_tools"] = callable(list_documents_fn) and callable(
                get_document_fn
            )
            self.pipeline_factory = pipeline_factory

    def fake_run_stdio_server(server: FakeServer) -> int:
        server.pipeline_factory()
        return 0

    monkeypatch.setattr(module, "create_retrieval_pipeline", fake_create_pipeline)
    monkeypatch.setattr(module, "McpServer", FakeServer)
    monkeypatch.setattr(module, "run_stdio_server", fake_run_stdio_server)

    exit_code = module.main(
        [
            "--settings",
            str(settings_path),
            "--env-file",
            str(env_path),
        ]
    )

    assert exit_code == 0
    assert captured == {
        "api_key": "mcp-secret",
        "default_top_k": 5,
        "default_collection": "default",
        "has_document_tools": True,
    }
