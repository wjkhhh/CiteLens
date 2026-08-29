# 功能：以真实项目对象离线验收 PDF 图片说明从摄取到 MCP 与 Dashboard 的完整闭环。
from __future__ import annotations

from pathlib import Path

import pymupdf

from agent_mini.config import Settings
from agent_mini.dashboard.services import DashboardService
from agent_mini.mcp.server import McpServer
from agent_mini.providers import factory as provider_factory

CAPTION = "架构图展示摄取、检索和回答流程"
PDF_BODY = "This PDF body documents offline access controls only."


class OfflineVisionCaptioner:
    provider_name = "offline-vision-fixture"

    def caption_image(self, content: bytes, mime_type: str) -> str:
        assert content.startswith(b"\x89PNG\r\n\x1a\n")
        assert mime_type == "image/png"
        return CAPTION


def test_real_pdf_caption_query_mcp_and_dashboard_flow(
    tmp_path: Path,
    monkeypatch,
) -> None:
    pdf_path = tmp_path / "vision-flow.pdf"
    _write_pdf_with_text_and_image(pdf_path)
    settings = Settings(
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
        default_collection="manuals",
        no_answer_min_score=0.0,
        vision_enabled=True,
        vision_provider="volcengine",
        vision_base_url="https://ark.cn-beijing.volces.com/api/v3",
        vision_model_id="vision-endpoint",
        vision_api_key="offline-test-key",
        image_captions_include_in_retrieval=True,
    )
    monkeypatch.setattr(
        provider_factory,
        "create_vision_captioner",
        lambda _settings: OfflineVisionCaptioner(),
    )
    ingestion = provider_factory.create_ingestion_pipeline(settings).run(
        pdf_path,
        collection="manuals",
    )

    assert ingestion.document is not None
    assert PDF_BODY in ingestion.document.text
    assert CAPTION not in ingestion.document.text

    result = provider_factory.create_retrieval_pipeline(settings).query(
        "摄取、检索和回答流程",
        collection="manuals",
        top_k=1,
    )

    assert result.answerable is True
    assert result.results[0].metadata["image_captions"][0]["page"] == 1
    assert result.results[0].sparse_score is not None
    assert result.results[0].sparse_score > 0
    assert CAPTION not in result.results[0].text
    assert PDF_BODY in result.results[0].text
    assert result.citations[0].image_captions[0]["caption"].startswith("架构图")

    server = McpServer(
        lambda: provider_factory.create_retrieval_pipeline(settings),
        default_top_k=1,
        default_collection="manuals",
    )
    mcp_response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "query_knowledge_hub",
                "arguments": {
                    "query": "摄取、检索和回答流程",
                    "top_k": 1,
                    "collection": "manuals",
                },
            },
        }
    )
    assert mcp_response is not None
    rendered_mcp_text = mcp_response["result"]["content"][0]["text"]
    assert "Image captions:" in rendered_mcp_text
    assert CAPTION in rendered_mcp_text

    dashboard_result = DashboardService(settings).get_document(ingestion.document.id)
    assert dashboard_result.status == "ok"
    dashboard_document = dashboard_result.payload["chunks"][0]
    assert dashboard_document["image_captions"][0]["source_ref"] == ("pdf://page/1/image/1")
    assert dashboard_document["text"] == result.results[0].text


def _write_pdf_with_text_and_image(path: Path) -> None:
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 128, 128), False)
    pixmap.clear_with(96)
    image_bytes = pixmap.tobytes("png")

    document = pymupdf.open()
    try:
        page = document.new_page(width=360, height=360)
        page.insert_text((36, 48), PDF_BODY)
        page.insert_image(pymupdf.Rect(36, 72, 164, 200), stream=image_bytes)
        document.save(path)
    finally:
        document.close()
