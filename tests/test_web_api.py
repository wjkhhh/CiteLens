# 功能：全面验证 FastAPI Web API、只读保护、SSE、MCP、评估、SPA 与启动脚本。
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tomllib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agent_mini.config import Settings
from agent_mini.dashboard.services import DashboardFactories, DashboardService
from agent_mini.ingestion.document_manager import DocumentManager
from agent_mini.ingestion.file_integrity import SQLiteFileIntegrityStore
from agent_mini.ingestion.loaders.pdf import PdfLoader
from agent_mini.ingestion.pipeline import IngestionPipeline
from agent_mini.ingestion.trace import JsonlTraceLogger
from agent_mini.libs.llm.base import BaseLLM
from agent_mini.libs.reranker import NoneReranker
from agent_mini.libs.splitter.recursive import RecursiveSplitter
from agent_mini.providers.factory import (
    create_bm25,
    create_embedding,
    create_ingestion_wal,
    create_manifest_store,
    create_retrieval_pipeline,
    create_vector_store,
)
from agent_mini.retrieval.pipeline import RetrievalPipeline

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "start_web_api.py"
TINY_PDF = b"%PDF-1.4\n%%EOF\n"
FAKE_PDF_TEXT = (
    "Photosynthesis converts sunlight into chemical energy using chlorophyll in plant cells. "
    "Chlorophyll absorbs red and blue light for photosynthesis.\n"
    "\fMitochondria generate ATP through cellular respiration and the Krebs cycle in cells."
)
ANSWERABLE_QUERY = "Photosynthesis chlorophyll sunlight"
UNANSWERABLE_QUERY = "zebra spacecraft quantum orbit"
READONLY_PAYLOAD = {
    "status": "forbidden",
    "code": "demo_readonly_mode",
    "message": "当前为公网只读演示环境，写操作已锁定",
}


def _load_launcher() -> Any:
    spec = importlib.util.spec_from_file_location("start_web_api", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    src = str(REPO_ROOT / "src")
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = f"{src}{os.pathsep}{existing}" if existing else src
    return env


def _settings(tmp_path: Path) -> Settings:
    return replace(Settings(), data_dir=tmp_path / "data", log_dir=tmp_path / "logs")


def _fake_pdf_converter(_path: Path) -> str:
    return FAKE_PDF_TEXT


def _build_ingestion_pipeline(settings: Settings) -> IngestionPipeline:
    return IngestionPipeline(
        loader=PdfLoader(converter=_fake_pdf_converter),
        splitter=RecursiveSplitter(),
        embedding=create_embedding(settings),
        vector_store=create_vector_store(settings),
        bm25=create_bm25(settings),
        integrity_store=SQLiteFileIntegrityStore(settings.data_dir / "ingestion_history.sqlite3"),
        manifest_store=create_manifest_store(settings),
        trace_logger=JsonlTraceLogger(settings.log_dir / "ingestion_trace.jsonl"),
        transaction_wal=create_ingestion_wal(settings),
        include_image_captions=settings.image_captions_include_in_retrieval,
        max_caption_chars=settings.image_caption_max_chars,
    )


def _build_document_manager(settings: Settings) -> DocumentManager:
    vector_store = create_vector_store(settings)
    bm25 = create_bm25(settings)
    integrity_store = SQLiteFileIntegrityStore(settings.data_dir / "ingestion_history.sqlite3")
    manifest_store = create_manifest_store(settings)
    return DocumentManager(
        vector_store=vector_store,
        bm25=bm25,
        integrity_store=integrity_store,
        manifest_store=manifest_store,
        ingestion_pipeline=_build_ingestion_pipeline(settings),
    )


def _build_llm_retrieval_pipeline(settings: Settings, llm: BaseLLM) -> RetrievalPipeline:
    return RetrievalPipeline(
        embedding=create_embedding(settings),
        vector_store=create_vector_store(settings),
        bm25=create_bm25(settings),
        min_score=settings.no_answer_min_score,
        min_rerank_score=settings.no_answer_min_rerank_score,
        min_sources=settings.no_answer_min_sources,
        citation_required=settings.citation_required,
        candidate_multiplier=settings.retrieval_candidate_multiplier,
        rrf_rank_constant=settings.retrieval_rrf_rank_constant,
        dense_weight=settings.retrieval_dense_weight,
        sparse_weight=settings.retrieval_sparse_weight,
        query_expansion_profile=settings.retrieval_query_expansion_profile,
        query_expansion_collections=settings.retrieval_query_expansion_collections,
        candidate_selection_profile=settings.retrieval_candidate_selection_profile,
        candidate_selection_collections=settings.retrieval_candidate_selection_collections,
        reranker=NoneReranker(),
        rerank_top_m=settings.reranker_top_m,
        reranker_fusion_rank_weight=settings.reranker_fusion_rank_weight,
        rerank_timeout_seconds=settings.reranker_timeout_seconds,
        rerank_failure_threshold=settings.reranker_failure_threshold,
        rerank_cooldown_seconds=settings.reranker_cooldown_seconds,
        trace_logger=JsonlTraceLogger(settings.log_dir / "query_trace.jsonl"),
        llm=llm,
        enable_answer_synthesis=settings.llm_answer_enabled,
    )


def _make_service(settings: Settings, *, llm: BaseLLM | None = None) -> DashboardService:
    def retrieval_factory(factory_settings: Settings) -> RetrievalPipeline:
        if llm is None:
            return create_retrieval_pipeline(factory_settings)
        return _build_llm_retrieval_pipeline(factory_settings, llm)

    factories = DashboardFactories(
        ingestion_pipeline=_build_ingestion_pipeline,
        document_manager=_build_document_manager,
        retrieval_pipeline=retrieval_factory,
    )
    return DashboardService(settings, factories=factories)


def _make_client(
    service: DashboardService,
    *,
    demo_readonly: bool = False,
    frontend_dist: Path | None = None,
    reranker_capability_probe: Any = None,
    cross_encoder_factory: Any = None,
) -> Any:
    from fastapi.testclient import TestClient

    from agent_mini.web_api.app import create_app

    app = create_app(
        service=service,
        demo_readonly=demo_readonly,
        frontend_dist=frontend_dist,
        cors_origins=[],
        reranker_capability_probe=reranker_capability_probe,
        cross_encoder_factory=cross_encoder_factory,
    )
    return TestClient(app)


def _parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    frames: list[tuple[str, dict[str, Any]]] = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_lines.append(line.split(":", 1)[1].strip())
        assert event_name
        assert data_lines
        frames.append((event_name, json.loads("\n".join(data_lines))))
    return frames


def _write_jsonl(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_golden(data_dir: Path) -> Path:
    golden = data_dir / "golden" / "web_cases.jsonl"
    golden.parent.mkdir(parents=True, exist_ok=True)
    golden.write_text(
        "\n".join(
            [
                json.dumps({"query": ANSWERABLE_QUERY, "expected_answerable": True}),
                json.dumps({"query": UNANSWERABLE_QUERY, "expected_answerable": False}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return golden


class _FakeLLM(BaseLLM):
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.calls: list[tuple[str, str | None]] = []

    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        self.calls.append((prompt, system_prompt))
        return self.answer


@pytest.fixture
def web_env(tmp_path: Path) -> SimpleNamespace:
    settings = _settings(tmp_path)
    return SimpleNamespace(
        tmp_path=tmp_path,
        settings=settings,
        service=_make_service(settings),
    )


@pytest.fixture
def indexed_env(web_env: SimpleNamespace) -> SimpleNamespace:
    pdf_path = web_env.service.save_upload("guide.pdf", TINY_PDF, "default")
    result = web_env.service.ingest_pdf(pdf_path, "default", force=True)
    assert result.status == "ok", result.to_dict()
    document = result.payload["document"]
    assert isinstance(document, dict)
    return SimpleNamespace(
        tmp_path=web_env.tmp_path,
        settings=web_env.settings,
        service=web_env.service,
        pdf_path=pdf_path,
        source_path=str(pdf_path),
        document_id=document["id"],
        chunk_ids=list(result.payload["chunk_ids"]),
    )


def test_web_extra_is_optional_and_core_dependencies_stay_empty() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject["project"]

    assert project["dependencies"] == []
    web_extra = project["optional-dependencies"]["web"]
    for package in ("fastapi", "uvicorn", "python-multipart", "httpx"):
        assert any(requirement.startswith(package) for requirement in web_extra)


def test_web_api_package_import_does_not_require_fastapi(monkeypatch) -> None:
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys\n"
                "from agent_mini import web_api\n"
                "assert 'fastapi' not in sys.modules\n"
                "assert web_api.DEMO_READONLY_PAYLOAD['code'] == 'demo_readonly_mode'\n"
                "assert web_api.is_demo_readonly() is False\n"
            ),
        ],
        cwd=REPO_ROOT,
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr

    from agent_mini import web_api

    assert web_api.DEMO_READONLY_PAYLOAD == READONLY_PAYLOAD
    monkeypatch.delenv(web_api.DEMO_READONLY_ENV, raising=False)
    assert web_api.is_demo_readonly() is False
    for raw in ("1", "true", "TRUE", " yes ", "on", "On"):
        monkeypatch.setenv(web_api.DEMO_READONLY_ENV, raw)
        assert web_api.is_demo_readonly() is True
    for raw in ("", "0", "false", "no", "off", "anything"):
        monkeypatch.setenv(web_api.DEMO_READONLY_ENV, raw)
        assert web_api.is_demo_readonly() is False
    monkeypatch.setenv(web_api.DEMO_READONLY_ENV, "true")
    assert web_api.is_demo_readonly(False) is False
    assert web_api.is_demo_readonly(True) is True

    if importlib.util.find_spec("fastapi") is None:
        with pytest.raises(ImportError) as exc_info:
            web_api.create_app()
        assert 'pip install -e ".[web]"' in str(exc_info.value)


def test_start_web_api_launcher_help_does_not_require_fastapi() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--help"],
        cwd=REPO_ROOT,
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    for flag in ("--settings", "--env-file", "--demo-readonly", "--reload", "--host", "--port"):
        assert flag in result.stdout


def test_start_web_api_launcher_missing_dependencies_returns_2(tmp_path, capsys) -> None:
    module = _load_launcher()
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("project:\n  name: test\n", encoding="utf-8")
    calls: list[Any] = []

    def fake_runner(command, *, env):
        calls.append((command, env))
        return SimpleNamespace(returncode=0)

    exit_code = module.main(
        ["--settings", str(settings_path), "--host", "127.0.0.1", "--port", "8000"],
        runner=fake_runner,
        dependency_probe=lambda: False,
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert calls == []
    assert (
        'Web API requires FastAPI and Uvicorn. Install with: pip install -e ".[web]"'
        in captured.out
    )


def test_start_web_api_launcher_builds_uvicorn_command_and_forwards_flags(tmp_path) -> None:
    module = _load_launcher()
    calls: list[Any] = []

    def fake_runner(command, *, env):
        calls.append((command, env))
        return SimpleNamespace(returncode=0)

    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("project:\n  name: test\n", encoding="utf-8")
    env_path = tmp_path / "runtime.env"
    env_path.write_text("EMBED_API_KEY=web-secret\n", encoding="utf-8")

    exit_code = module.main(
        [
            "--settings",
            str(settings_path),
            "--env-file",
            str(env_path),
            "--demo-readonly",
            "--reload",
            "--host",
            "0.0.0.0",
            "--port",
            "8123",
        ],
        runner=fake_runner,
        dependency_probe=lambda: True,
    )

    assert exit_code == 0
    command, environment = calls[0]
    assert command == [
        sys.executable,
        "-m",
        "uvicorn",
        "agent_mini.web_api.app:create_default_app",
        "--factory",
        "--host",
        "0.0.0.0",
        "--port",
        "8123",
        "--reload",
    ]
    assert environment["AGENT_MINI_SETTINGS"] == str(settings_path.resolve())
    assert environment["AGENT_MINI_RUNTIME_ENV_FILE"] == str(env_path.resolve())
    assert environment["AGENT_MINI_DEMO_READONLY"] == "true"
    assert environment["EMBED_API_KEY"] == "web-secret"
    assert environment["DEEPEVAL_DISABLE_DOTENV"] == "1"
    assert environment["PYTHON_DOTENV_DISABLED"] == "1"


def test_start_web_api_launcher_rejects_invalid_port(tmp_path, capsys) -> None:
    module = _load_launcher()
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("project:\n  name: test\n", encoding="utf-8")
    calls: list[Any] = []

    def fake_runner(command, *, env):
        calls.append((command, env))
        return SimpleNamespace(returncode=0)

    exit_code = module.main(
        ["--settings", str(settings_path), "--port", "70000"],
        runner=fake_runner,
        dependency_probe=lambda: True,
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert calls == []
    assert "Web API port must be between 1 and 65535." in captured.out


def test_health_and_overview_report_runtime_state(indexed_env: SimpleNamespace) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(indexed_env.service) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {
            "status": "ok",
            "project": indexed_env.settings.project_name,
            "demo_readonly": False,
        }

        overview = client.get("/api/overview")
        assert overview.status_code == 200
        body = overview.json()
        assert body["project"] == indexed_env.settings.project_name
        assert body["demo_readonly"] is False
        assert body["default_collection"] == indexed_env.settings.default_collection
        assert body["collections"] == [indexed_env.settings.default_collection]
        assert body["pdf_parser"] == indexed_env.settings.pdf_parser
        assert body["providers"] == {
            "embedding": indexed_env.settings.embedding_provider,
            "vector_store": indexed_env.settings.vector_store_provider,
            "sparse_store": indexed_env.settings.sparse_store_provider,
            "reranker": indexed_env.settings.reranker_provider,
            "llm": indexed_env.settings.llm_provider,
        }
        assert body["documents"] == 1
        assert body["consistent"] is True
        assert body["retrieval"]["top_k"] == indexed_env.settings.retrieval_top_k
        assert body["reranker"]["provider"] == indexed_env.settings.reranker_provider
        assert body["no_answer"]["min_score"] == indexed_env.settings.no_answer_min_score
        assert body["sqlite"]["exists"] is True
        assert body["sqlite"]["total"] >= 1
        assert body["wal"]["exists"] is True
        assert body["wal"]["pending_count"] == 0
        assert body["wal"]["error"] is None


def test_upload_accepts_valid_pdf_and_auto_ingests(web_env: SimpleNamespace) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(web_env.service) as client:
        response = client.post(
            "/api/documents/upload",
            files={"file": ("guide.pdf", TINY_PDF, "application/pdf")},
            data={"collection": "default", "auto_ingest": "true"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["message"] == "upload_complete"
        payload = body["payload"]
        assert payload["filename"] == "guide.pdf"
        assert payload["collection"] == "default"
        assert payload["size_bytes"] == len(TINY_PDF)
        assert Path(payload["saved_path"]).is_file()
        assert payload["ingestion"]["status"] == "ok"
        assert payload["ingestion"]["message"] == "ingestion_complete"
        assert payload["ingestion"]["payload"]["chunk_ids"]

        listing = client.get("/api/documents")
        assert listing.status_code == 200
        listing_body = listing.json()
        assert listing_body["total"] == 1
        assert listing_body["demo_readonly"] is False
        document = listing_body["documents"][0]
        assert document["source_name"] == "guide.pdf"
        assert document["pdf_available"] is True
        assert document["parser_meta"]["parser"] == "injected-converter"
        assert document["parser_meta"]["page_count"] == 2
        assert document["chunk_count"] == 1


def test_upload_rejects_non_pdf_content_and_path_traversal(web_env: SimpleNamespace) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(web_env.service) as client:
        invalid = client.post(
            "/api/documents/upload",
            files={"file": ("notes.pdf", b"not a pdf", "application/pdf")},
            data={"collection": "default", "auto_ingest": "true"},
        )
        assert invalid.status_code == 400
        assert invalid.json() == {"detail": "Uploaded file must be a valid PDF."}

        wrong_extension = client.post(
            "/api/documents/upload",
            files={"file": ("notes.txt", TINY_PDF, "text/plain")},
            data={"collection": "default", "auto_ingest": "true"},
        )
        assert wrong_extension.status_code == 400
        assert wrong_extension.json() == {"detail": "Only PDF uploads are supported."}

        traversal = client.post(
            "/api/documents/upload",
            files={"file": ("../secret.pdf", TINY_PDF, "application/pdf")},
            data={"collection": "default", "auto_ingest": "true"},
        )
        assert traversal.status_code == 400
        assert traversal.json() == {"detail": "filename must be a local basename."}

        listing = client.get("/api/documents").json()
        assert listing["total"] == 0
        assert not (web_env.settings.data_dir / "uploads" / "default" / "notes.pdf").exists()
        assert not (web_env.settings.data_dir / "secret.pdf").exists()


def test_document_detail_returns_metadata_and_404_for_unknown_id(
    indexed_env: SimpleNamespace,
) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(indexed_env.service) as client:
        detail = client.get(f"/api/documents/{indexed_env.document_id}")
        assert detail.status_code == 200
        body = detail.json()
        assert body["status"] == "ok"
        assert body["message"] == "document_loaded"
        payload = body["payload"]
        assert payload["manifest"]["document_id"] == indexed_env.document_id
        assert payload["source_name"] == "guide.pdf"
        assert payload["pdf_available"] is True
        assert payload["parser_meta"]["parser"] == "injected-converter"
        assert payload["parser_meta"]["page_count"] == 2
        assert len(payload["chunks"]) == 1
        assert payload["chunks"][0]["chunk_id"] == indexed_env.chunk_ids[0]
        assert payload["chunks"][0]["metadata"]["pages"] == ["1", "2"]

        missing = client.get("/api/documents/does-not-exist")
        assert missing.status_code == 404
        assert missing.json() == {"detail": "Document not found."}


def test_document_pdf_serves_registered_pdf_and_404_for_unknown(
    indexed_env: SimpleNamespace,
) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(indexed_env.service) as client:
        response = client.get(f"/api/documents/{indexed_env.document_id}/pdf")
        assert response.status_code == 200
        assert response.content == TINY_PDF
        assert response.headers["content-type"].startswith("application/pdf")
        disposition = response.headers["content-disposition"]
        assert "inline" in disposition
        assert "guide.pdf" in disposition
        assert response.headers["x-content-type-options"] == "nosniff"

        missing = client.get("/api/documents/unknown-id/pdf")
        assert missing.status_code == 404
        assert missing.json() == {"detail": "Document not found."}


def test_document_pdf_never_leaks_non_pdf_or_missing_files(
    indexed_env: SimpleNamespace,
) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    manifest_store = indexed_env.service.factories.manifest_store(indexed_env.settings)
    manifest = manifest_store.get_by_document_id(indexed_env.document_id)
    assert manifest is not None
    secret_value = "TOP_SECRET_DO_NOT_LEAK"
    txt_path = indexed_env.tmp_path / "notes.txt"
    txt_path.write_text(f"secret={secret_value}\n", encoding="utf-8")
    env_path = indexed_env.tmp_path / "secret.env"
    env_path.write_text(f"SECRET={secret_value}\n", encoding="utf-8")
    spoofed_pdf = indexed_env.tmp_path / "spoofed.pdf"
    spoofed_pdf.write_text(f"secret={secret_value}\n", encoding="utf-8")
    missing_path = indexed_env.tmp_path / "missing.pdf"
    bad_sources = [
        str(txt_path),
        str(env_path),
        str(spoofed_pdf),
        str(missing_path),
        f"{missing_path}\x00",
    ]
    with _make_client(indexed_env.service) as client:
        for bad_source in bad_sources:
            manifest_store.upsert(replace(manifest, source_path=bad_source))
            response = client.get(f"/api/documents/{indexed_env.document_id}/pdf")
            assert response.status_code == 404
            assert response.json() == {"detail": "PDF file is unavailable."}
            assert secret_value not in response.text


def test_query_returns_answerable_results_with_citations_and_no_answer(
    indexed_env: SimpleNamespace,
) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(indexed_env.service) as client:
        response = client.post(
            "/api/query",
            json={"query": ANSWERABLE_QUERY, "top_k": 3, "collection": "default"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["message"] == "query_complete"
        payload = body["payload"]
        assert payload["query"] == ANSWERABLE_QUERY
        assert payload["answerable"] is True
        assert payload["results"]
        assert payload["citations"]
        first = payload["results"][0]
        assert first["document_id"] == indexed_env.document_id
        assert first["pdf_available"] is True
        assert first["source_name"] == "guide.pdf"
        assert first["pages"]
        assert all(isinstance(page, int) for page in first["pages"])
        assert first["page"] == first["pages"][0]
        citation = payload["citations"][0]
        assert citation["chunk_id"] == first["chunk_id"]
        assert citation["document_id"] == indexed_env.document_id
        assert citation["pdf_available"] is True
        assert citation["source_name"] == "guide.pdf"
        assert citation["pages"] == first["pages"]

        no_answer = client.post(
            "/api/query",
            json={"query": UNANSWERABLE_QUERY, "top_k": 3},
        )
        assert no_answer.status_code == 200
        no_answer_body = no_answer.json()
        assert no_answer_body["status"] == "ok"
        no_answer_payload = no_answer_body["payload"]
        assert no_answer_payload["answerable"] is False
        assert no_answer_payload["results"] == []
        assert no_answer_payload["citations"] == []
        assert no_answer_payload["no_answer_reason"] == "low_score"


def test_query_stream_emits_expected_offline_events(indexed_env: SimpleNamespace) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(indexed_env.service) as client:
        response = client.post(
            "/api/query/stream",
            json={"query": ANSWERABLE_QUERY, "top_k": 3, "collection": "default"},
        )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"

    frames = _parse_sse(response.text)
    names = [name for name, _ in frames]
    stage_payloads = [data for name, data in frames if name == "stage"]
    stage_names = [data["stage"] for data in stage_payloads]
    assert stage_names == [
        "started",
        "dense_retrieve",
        "sparse_retrieve",
        "fusion",
        "candidate_selection",
        "rerank",
        "no_answer",
    ]
    assert names[:-3] == ["stage"] * len(stage_payloads)
    assert stage_payloads[0]["status"] == "running"
    assert stage_payloads[0]["details"]["query"] == ANSWERABLE_QUERY
    assert stage_payloads[0]["details"]["top_k"] == 3
    assert stage_payloads[0]["details"]["collection"] == "default"
    assert all(data["status"] == "done" for data in stage_payloads[1:])
    assert names[-3:] == ["results", "synthesis_skipped", "done"]

    results_payload = frames[-3][1]
    skipped_payload = frames[-2][1]
    done_payload = frames[-1][1]
    assert results_payload["answerable"] is True
    assert results_payload["trace_id"]
    assert results_payload["trace_summary"]["trace_id"] == results_payload["trace_id"]
    assert results_payload["trace_summary"]["stage_timings"]
    assert [stage["stage"] for stage in results_payload["stages"]] == stage_names[1:]
    result = results_payload["results"][0]
    assert result["document_id"] == indexed_env.document_id
    assert result["pages"]
    assert result["pdf_available"] is True
    assert result["source_name"] == "guide.pdf"
    assert skipped_payload["reason"] == "llm_answer_disabled"
    assert skipped_payload["evidence_count"] == len(results_payload["results"])
    assert done_payload["trace_id"] == results_payload["trace_id"]
    assert done_payload["answerable"] is True
    assert done_payload["no_answer_reason"] is None
    assert done_payload["stage_count"] == len(stage_names[1:])


def test_query_stream_with_fake_llm_emits_answer_deltas(tmp_path: Path) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    settings = replace(_settings(tmp_path), llm_answer_enabled=True)
    fake_answer = "Photosynthesis uses chlorophyll to capture sunlight and create energy."
    llm = _FakeLLM(fake_answer)
    service = _make_service(settings, llm=llm)
    pdf_path = service.save_upload("guide.pdf", TINY_PDF, "default")
    ingested = service.ingest_pdf(pdf_path, "default", force=True)
    assert ingested.status == "ok"

    with _make_client(service) as client:
        response = client.post(
            "/api/query/stream",
            json={"query": ANSWERABLE_QUERY, "top_k": 3, "collection": "default"},
        )
    assert response.status_code == 200
    frames = _parse_sse(response.text)
    names = [name for name, _ in frames]
    stage_names = [data["stage"] for name, data in frames if name == "stage"]
    assert stage_names[-1] == "answer_synthesis"
    deltas = [data for name, data in frames if name == "answer_delta"]
    assert deltas
    assert "".join(item["delta"] for item in deltas) == fake_answer
    assert [item["index"] for item in deltas] == list(range(len(deltas)))
    assert deltas[-1]["accumulated_length"] == len(fake_answer)
    assert names[-1] == "done"
    assert "synthesis_skipped" not in names
    assert "no_answer" not in names
    assert llm.calls


def test_query_stream_emits_no_answer_details_and_rejects_blank_query(
    indexed_env: SimpleNamespace,
) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(indexed_env.service) as client:
        response = client.post(
            "/api/query/stream",
            json={"query": UNANSWERABLE_QUERY, "top_k": 3, "collection": "default"},
        )
        blank = client.post(
            "/api/query/stream",
            json={"query": "   ", "top_k": 3, "collection": "default"},
        )
    assert blank.status_code == 400
    assert blank.json() == {"detail": "query must be non-empty."}
    assert response.status_code == 200
    frames = _parse_sse(response.text)
    names = [name for name, _ in frames]
    stage_names = [data["stage"] for name, data in frames if name == "stage"]
    assert stage_names == [
        "started",
        "dense_retrieve",
        "sparse_retrieve",
        "fusion",
        "candidate_selection",
        "rerank",
        "no_answer",
    ]
    assert names[-3:] == ["results", "no_answer", "done"]
    results_payload = frames[-3][1]
    no_answer_payload = frames[-2][1]
    done_payload = frames[-1][1]
    assert results_payload["answerable"] is False
    assert results_payload["results"] == []
    assert results_payload["citations"] == []
    assert results_payload["no_answer_reason"] == "low_score"
    assert no_answer_payload["reason"] == "low_score"
    assert no_answer_payload["explanation"]
    thresholds = no_answer_payload["thresholds"]
    assert set(thresholds) == {
        "min_score",
        "confidence_score",
        "min_rerank_score",
        "rerank_confidence_score",
        "min_sources",
        "citation_required",
    }
    assert thresholds["min_score"] == indexed_env.settings.no_answer_min_score
    assert thresholds["min_sources"] == indexed_env.settings.no_answer_min_sources
    assert thresholds["citation_required"] == indexed_env.settings.citation_required
    assert done_payload["answerable"] is False
    assert done_payload["no_answer_reason"] == "low_score"
    assert done_payload["stage_count"] == len(stage_names[1:])


def test_query_traces_support_filters_pagination_and_invalid_lines(
    web_env: SimpleNamespace,
) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    trace_path = web_env.settings.log_dir / "query_trace.jsonl"
    lines = [
        json.dumps(
            {
                "trace_id": "query-answerable",
                "trace_type": "query",
                "started_at": "2026-01-03T00:00:00+00:00",
                "query": "photosynthesis answerable",
                "stages": [
                    {"stage": "no_answer", "details": {"answerable": True}},
                    {"stage": "rerank", "details": {"fallback": False}},
                ],
            }
        ),
        "{not-json",
        "[]",
        "",
        json.dumps(
            {
                "trace_id": "query-no-answer",
                "trace_type": "query",
                "started_at": "2026-01-02T00:00:00+00:00",
                "query": "planets no answer",
                "stages": [
                    {"stage": "no_answer", "details": {"answerable": False}},
                    {"stage": "rerank", "details": {"fallback": True}},
                ],
            }
        ),
        json.dumps(
            {
                "trace_id": "query-error",
                "trace_type": "query",
                "started_at": "2026-01-01T00:00:00+00:00",
                "query": "broken error",
                "stages": [{"stage": "dense_retrieve", "error": "boom"}],
            }
        ),
        json.dumps(
            {
                "trace_id": "ignored-ingestion",
                "trace_type": "ingestion",
                "started_at": "2026-01-04T00:00:00+00:00",
                "stages": [],
            }
        ),
    ]
    _write_jsonl(trace_path, lines)
    with _make_client(web_env.service) as client:
        response = client.get("/api/traces/query")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 3
        assert body["raw_total"] == 3
        assert [item["trace_id"] for item in body["records"]] == [
            "query-answerable",
            "query-no-answer",
            "query-error",
        ]
        assert body["invalid_lines"] == [2, 3]
        assert body["missing"] is False

        page = client.get("/api/traces/query", params={"limit": 1, "offset": 1}).json()
        assert page["total"] == 3
        assert page["limit"] == 1
        assert page["offset"] == 1
        assert [item["trace_id"] for item in page["records"]] == ["query-no-answer"]

        keyword = client.get("/api/traces/query", params={"q": "planets"}).json()
        assert keyword["total"] == 1
        assert [item["trace_id"] for item in keyword["records"]] == ["query-no-answer"]

        answerable = client.get("/api/traces/query", params={"status": "answerable"}).json()
        assert [item["trace_id"] for item in answerable["records"]] == ["query-answerable"]
        fallback = client.get("/api/traces/query", params={"status": "fallback"}).json()
        assert [item["trace_id"] for item in fallback["records"]] == ["query-no-answer"]
        error = client.get("/api/traces/query", params={"status": "error"}).json()
        assert [item["trace_id"] for item in error["records"]] == ["query-error"]
        no_answer = client.get("/api/traces/query", params={"status": "no_answer"}).json()
        assert [item["trace_id"] for item in no_answer["records"]] == [
            "query-no-answer",
            "query-error",
        ]


def test_ingestion_traces_handle_missing_file_filters_pagination_and_invalid_lines(
    web_env: SimpleNamespace,
) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(web_env.service) as client:
        missing = client.get("/api/traces/ingestion")
        assert missing.status_code == 200
        assert missing.json() == {
            "total": 0,
            "raw_total": 0,
            "limit": 50,
            "offset": 0,
            "records": [],
            "invalid_lines": [],
            "missing": True,
        }

        trace_path = web_env.settings.log_dir / "ingestion_trace.jsonl"
        lines = [
            json.dumps(
                {
                    "trace_id": "ing-ok",
                    "trace_type": "ingestion",
                    "started_at": "2026-01-03T00:00:00+00:00",
                    "source": "first.pdf",
                    "stages": [
                        {"stage": "load", "details": {"fallback_used": False}},
                        {"stage": "embed", "details": {}},
                    ],
                }
            ),
            "{broken",
            json.dumps(
                {
                    "trace_id": "ing-fallback",
                    "trace_type": "ingestion",
                    "started_at": "2026-01-02T00:00:00+00:00",
                    "source": "second.pdf",
                    "stages": [{"stage": "load", "details": {"fallback_used": True}}],
                }
            ),
            json.dumps(
                {
                    "trace_id": "ing-error",
                    "trace_type": "ingestion",
                    "started_at": "2026-01-01T00:00:00+00:00",
                    "source": "third.pdf",
                    "stages": [{"stage": "error", "error": "failed"}],
                }
            ),
            json.dumps(
                {
                    "trace_id": "ignored-query",
                    "trace_type": "query",
                    "started_at": "2026-01-04T00:00:00+00:00",
                    "stages": [],
                }
            ),
        ]
        _write_jsonl(trace_path, lines)

        response = client.get("/api/traces/ingestion")
        assert response.status_code == 200
        body = response.json()
        assert body["missing"] is False
        assert body["total"] == 3
        assert body["raw_total"] == 3
        assert body["invalid_lines"] == [2]
        assert [item["trace_id"] for item in body["records"]] == [
            "ing-ok",
            "ing-fallback",
            "ing-error",
        ]

        page = client.get("/api/traces/ingestion", params={"limit": 1, "offset": 1}).json()
        assert [item["trace_id"] for item in page["records"]] == ["ing-fallback"]
        keyword = client.get("/api/traces/ingestion", params={"q": "second.pdf"}).json()
        assert [item["trace_id"] for item in keyword["records"]] == ["ing-fallback"]
        ok = client.get("/api/traces/ingestion", params={"status": "ok"}).json()
        assert [item["trace_id"] for item in ok["records"]] == ["ing-ok", "ing-fallback"]
        fallback = client.get("/api/traces/ingestion", params={"status": "fallback"}).json()
        assert [item["trace_id"] for item in fallback["records"]] == ["ing-fallback"]
        error = client.get("/api/traces/ingestion", params={"status": "error"}).json()
        assert [item["trace_id"] for item in error["records"]] == ["ing-error"]


def test_mcp_rpc_initialize_tools_list_call_and_unknown_method(
    indexed_env: SimpleNamespace,
) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(indexed_env.service) as client:
        initialized = client.post(
            "/api/mcp/rpc",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            },
        )
        assert initialized.status_code == 200
        init_body = initialized.json()
        assert set(init_body) == {"response", "elapsed_ms", "stderr_logs"}
        assert init_body["elapsed_ms"] >= 0
        assert init_body["stderr_logs"] == []
        init_rpc = init_body["response"]
        assert init_rpc["jsonrpc"] == "2.0"
        assert init_rpc["id"] == 1
        init_result = init_rpc["result"]
        assert init_result["protocolVersion"] == "2025-06-18"
        assert init_result["capabilities"] == {
            "tools": {},
            "resources": {},
            "prompts": {},
        }
        assert init_result["serverInfo"] == {"name": "agent-mini", "version": "0.1.0"}

        listed = client.post(
            "/api/mcp/rpc",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        assert listed.status_code == 200
        tools = listed.json()["response"]["result"]["tools"]
        assert [tool["name"] for tool in tools] == [
            "query_knowledge_hub",
            "list_collections",
            "get_document_summary",
            "get_chunk_context",
            "get_document_pages",
        ]
        schema = tools[0]["inputSchema"]
        assert set(schema["properties"]) == {
            "query",
            "top_k",
            "collection",
            "source",
            "document_id",
        }
        assert schema["required"] == ["query"]

        collections_call = client.post(
            "/api/mcp/rpc",
            json={
                "jsonrpc": "2.0",
                "id": 21,
                "method": "tools/call",
                "params": {"name": "list_collections", "arguments": {}},
            },
        )
        assert collections_call.status_code == 200
        coll_structured = collections_call.json()["response"]["result"]["structuredContent"]
        assert coll_structured["collection_count"] >= 1
        assert coll_structured["total_documents"] >= 1

        summary_call = client.post(
            "/api/mcp/rpc",
            json={
                "jsonrpc": "2.0",
                "id": 22,
                "method": "tools/call",
                "params": {
                    "name": "get_document_summary",
                    "arguments": {"document_id": indexed_env.document_id, "max_chunks": 1},
                },
            },
        )
        assert summary_call.status_code == 200
        summary_structured = summary_call.json()["response"]["result"]["structuredContent"]
        assert summary_structured["found"] is True
        assert summary_structured["document_id"] == indexed_env.document_id

        called = client.post(
            "/api/mcp/rpc",
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "query_knowledge_hub",
                    "arguments": {
                        "query": ANSWERABLE_QUERY,
                        "top_k": 3,
                        "collection": "default",
                    },
                },
            },
        )
        assert called.status_code == 200
        call_result = called.json()["response"]["result"]
        assert call_result["isError"] is False
        assert call_result["content"][0]["type"] == "text"
        assert "## Knowledge Hub" in call_result["content"][0]["text"]
        structured = call_result["structuredContent"]
        assert structured["answerable"] is True
        assert structured["query"] == ANSWERABLE_QUERY
        assert structured["results"]
        assert "Photosynthesis" in structured["results"][0]["text"]
        assert structured["citations"][0]["chunk_id"] == indexed_env.chunk_ids[0]

        unknown = client.post(
            "/api/mcp/rpc",
            json={"jsonrpc": "2.0", "id": 4, "method": "unknown/method", "params": {}},
        )
        assert unknown.status_code == 200
        unknown_body = unknown.json()
        assert "error" not in unknown_body
        rpc_error = unknown_body["response"]["error"]
        assert unknown_body["response"]["id"] == 4
        assert rpc_error["code"] == -32601
        assert rpc_error["message"] == "Method not found: unknown/method"
        assert unknown_body["stderr_logs"] == []


def test_maintenance_reconcile_read_only_and_repair_require_confirmation(
    indexed_env: SimpleNamespace,
) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(indexed_env.service) as client:
        reconcile = client.post("/api/maintenance/reconcile", json={})
        assert reconcile.status_code == 200
        body = reconcile.json()
        assert body["status"] == "ok"
        assert body["message"] == "reconcile_complete"
        assert body["payload"]["manifest_count"] == 1
        assert body["payload"]["missing_vector_ids"] == {}
        assert body["payload"]["missing_bm25_ids"] == {}
        assert body["sqlite"]["exists"] is True
        assert body["wal"]["exists"] is True
        assert body["wal"]["pending_count"] == 0

        unconfirmed = client.post("/api/maintenance/reconcile", json={"repair": True})
        assert unconfirmed.status_code == 200
        assert unconfirmed.json()["status"] == "skip"
        assert unconfirmed.json()["message"] == "confirmation_required"

        repaired = client.post(
            "/api/maintenance/reconcile",
            json={"repair": True, "confirmed": True},
        )
        assert repaired.status_code == 200
        repaired_body = repaired.json()
        assert repaired_body["status"] == "ok"
        assert repaired_body["message"] == "repair_complete"
        assert repaired_body["payload"]["before"]["manifest_count"] == 1
        assert repaired_body["payload"]["after"]["manifest_count"] == 1
        assert repaired_body["payload"]["results"] == []
        assert repaired_body["sqlite"]["exists"] is True
        assert repaired_body["wal"]["pending_count"] == 0


def test_maintenance_recover_requires_confirmation(indexed_env: SimpleNamespace) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(indexed_env.service) as client:
        unconfirmed = client.post("/api/maintenance/recover", json={})
        assert unconfirmed.status_code == 200
        assert unconfirmed.json()["status"] == "skip"
        assert unconfirmed.json()["message"] == "confirmation_required"

        confirmed = client.post("/api/maintenance/recover", json={"confirmed": True})
        assert confirmed.status_code == 200
        body = confirmed.json()
        assert body["status"] == "ok"
        assert body["message"] == "recovery_complete"
        assert body["payload"]["recovered_count"] == 0
        assert body["wal"]["pending_count"] == 0


def test_rebuild_and_delete_document_endpoints(indexed_env: SimpleNamespace) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    with _make_client(indexed_env.service) as client:
        rebuilt = client.post(
            "/api/documents/rebuild",
            json={"source": indexed_env.source_path, "collection": "default"},
        )
        assert rebuilt.status_code == 200
        rebuilt_body = rebuilt.json()
        assert rebuilt_body["status"] == "ok"
        assert rebuilt_body["message"] == "document_rebuilt"
        assert rebuilt_body["payload"]["status"] == "rebuilt"
        assert rebuilt_body["payload"]["document_id"] == indexed_env.document_id

        unconfirmed = client.request(
            "DELETE",
            "/api/documents",
            json={"source": indexed_env.source_path, "collection": "default"},
        )
        assert unconfirmed.status_code == 200
        assert unconfirmed.json()["status"] == "skip"
        assert unconfirmed.json()["message"] == "confirmation_required"

        deleted = client.request(
            "DELETE",
            "/api/documents",
            json={
                "source": indexed_env.source_path,
                "collection": "default",
                "confirmed": True,
            },
        )
        assert deleted.status_code == 200
        deleted_body = deleted.json()
        assert deleted_body["status"] == "ok"
        assert deleted_body["message"] == "document_deleted"
        assert deleted_body["payload"]["found"] is True

        assert client.get(f"/api/documents/{indexed_env.document_id}").status_code == 404
        assert client.get(f"/api/documents/{indexed_env.document_id}/pdf").status_code == 404
        assert client.get("/api/documents").json()["total"] == 0


def test_ingest_document_endpoint_indexes_existing_pdf(web_env: SimpleNamespace) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    saved = web_env.service.save_upload("guide.pdf", TINY_PDF, "default")
    with _make_client(web_env.service) as client:
        response = client.post(
            "/api/documents/ingest",
            json={"source_path": str(saved), "collection": "default", "force": True},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["message"] == "ingestion_complete"
        assert body["payload"]["document"]["id"]
        assert body["payload"]["chunk_ids"]
        assert client.get("/api/documents").json()["total"] == 1


def test_evaluation_datasets_and_offline_run(indexed_env: SimpleNamespace) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    golden = _write_golden(indexed_env.settings.data_dir)
    outside = indexed_env.tmp_path / "outside.jsonl"
    outside.write_text('{"query":"question"}\n', encoding="utf-8")
    with _make_client(indexed_env.service) as client:
        datasets = client.get("/api/evaluation/datasets")
        assert datasets.status_code == 200
        datasets_body = datasets.json()
        assert datasets_body["demo_readonly"] is False
        entries = [item for item in datasets_body["datasets"] if item["name"] == "web_cases.jsonl"]
        assert len(entries) == 1
        assert entries[0]["case_count"] == 2
        assert Path(entries[0]["path"]).resolve() == golden.resolve()

        run = client.post(
            "/api/evaluation/run",
            json={"golden_path": str(golden), "top_k": 3, "quality_provider": "none"},
        )
        assert run.status_code == 200
        result = run.json()
        assert result["status"] == "ok"
        assert result["message"] == "evaluation_complete"
        assert result["payload"]["case_count"] == 2
        assert len(result["payload"]["cases"]) == 2
        assert "averages" in result["payload"]
        assert "quality" not in result["payload"]

        rejected = client.post(
            "/api/evaluation/run",
            json={"golden_path": str(outside), "top_k": 2, "quality_provider": "none"},
        )
        assert rejected.status_code == 400
        assert rejected.json() == {
            "detail": (
                "golden_path must reference a .jsonl file within the allowed data directory."
            )
        }

        wrong_suffix = indexed_env.settings.data_dir / "golden" / "notes.txt"
        wrong_suffix.write_text("query\n", encoding="utf-8")
        rejected_suffix = client.post(
            "/api/evaluation/run",
            json={"golden_path": str(wrong_suffix), "top_k": 2, "quality_provider": "none"},
        )
        assert rejected_suffix.status_code == 400
        assert rejected_suffix.json() == rejected.json()

        unconfirmed = client.post(
            "/api/evaluation/run",
            json={
                "golden_path": str(golden),
                "top_k": 3,
                "quality_provider": "ragas",
                "confirmed_external": False,
            },
        )
        assert unconfirmed.status_code == 200
        assert unconfirmed.json()["status"] == "skip"
        assert unconfirmed.json()["message"] == "confirmation_required"


def test_demo_readonly_allows_read_and_lightweight_operations(
    indexed_env: SimpleNamespace,
) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    golden = _write_golden(indexed_env.settings.data_dir)
    with _make_client(indexed_env.service, demo_readonly=True) as client:
        overview = client.get("/api/overview")
        assert overview.status_code == 200
        assert overview.json()["demo_readonly"] is True

        documents = client.get("/api/documents")
        assert documents.status_code == 200
        assert documents.json()["demo_readonly"] is True
        assert documents.json()["total"] == 1

        detail = client.get(f"/api/documents/{indexed_env.document_id}")
        assert detail.status_code == 200

        pdf = client.get(f"/api/documents/{indexed_env.document_id}/pdf")
        assert pdf.status_code == 200
        assert pdf.content == TINY_PDF

        query = client.post("/api/query", json={"query": ANSWERABLE_QUERY, "top_k": 3})
        assert query.status_code == 200
        assert query.json()["status"] == "ok"

        stream = client.post(
            "/api/query/stream",
            json={"query": ANSWERABLE_QUERY, "top_k": 3},
        )
        assert stream.status_code == 200
        assert "text/event-stream" in stream.headers["content-type"]

        traces = client.get("/api/traces/query")
        assert traces.status_code == 200
        assert traces.json()["missing"] is False

        mcp = client.post(
            "/api/mcp/rpc",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )
        assert mcp.status_code == 200
        assert mcp.json()["response"]["result"]["serverInfo"]["name"] == "agent-mini"

        reconcile = client.post("/api/maintenance/reconcile", json={})
        assert reconcile.status_code == 200
        assert reconcile.json()["message"] == "reconcile_complete"

        evaluation = client.post(
            "/api/evaluation/run",
            json={"golden_path": str(golden), "top_k": 3, "quality_provider": "none"},
        )
        assert evaluation.status_code == 200
        assert evaluation.json()["status"] == "ok"


def test_demo_readonly_blocks_write_operations_with_exact_403_payload(
    indexed_env: SimpleNamespace,
) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    golden = _write_golden(indexed_env.settings.data_dir)
    blocked = [
        (
            "POST",
            "/api/documents/upload",
            {
                "files": {"file": ("blocked.pdf", TINY_PDF, "application/pdf")},
                "data": {"collection": "default", "auto_ingest": "true"},
            },
        ),
        (
            "POST",
            "/api/documents/ingest",
            {"json": {"source_path": indexed_env.source_path, "collection": "default"}},
        ),
        (
            "DELETE",
            "/api/documents",
            {
                "json": {
                    "source": indexed_env.source_path,
                    "collection": "default",
                    "confirmed": True,
                }
            },
        ),
        (
            "POST",
            "/api/documents/rebuild",
            {"json": {"source": indexed_env.source_path, "collection": "default"}},
        ),
        (
            "POST",
            "/api/maintenance/reconcile",
            {"json": {"repair": True, "confirmed": True}},
        ),
        ("POST", "/api/maintenance/recover", {"json": {"confirmed": True}}),
        (
            "POST",
            "/api/evaluation/run",
            {
                "json": {
                    "golden_path": str(golden),
                    "top_k": 3,
                    "quality_provider": "ragas",
                    "confirmed_external": True,
                }
            },
        ),
    ]
    with _make_client(indexed_env.service, demo_readonly=True) as client:
        for method, path, kwargs in blocked:
            response = client.request(method, path, **kwargs)
            assert response.status_code == 403, (path, response.text)
            assert response.json() == READONLY_PAYLOAD
        assert client.get(f"/api/documents/{indexed_env.document_id}").status_code == 200
        assert not (indexed_env.settings.data_dir / "uploads" / "default" / "blocked.pdf").exists()


def test_spa_static_hosting_and_api_404(web_env: SimpleNamespace) -> None:
    fastapi = pytest.importorskip("fastapi")
    assert fastapi is not None
    dist = web_env.tmp_path / "frontend_dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    index_html = "<!doctype html><html><body>Agent Mini SPA</body></html>"
    app_js = "console.log('agent-mini');"
    (dist / "index.html").write_text(index_html, encoding="utf-8")
    (assets / "app.js").write_text(app_js, encoding="utf-8")
    with _make_client(web_env.service, frontend_dist=dist) as client:
        root = client.get("/")
        assert root.status_code == 200
        assert root.text == index_html

        script = client.get("/assets/app.js")
        assert script.status_code == 200
        assert script.text == app_js
        assert "javascript" in script.headers["content-type"]

        spa = client.get("/traces")
        assert spa.status_code == 200
        assert spa.text == index_html

        api_404 = client.get("/api/nonexistent")
        assert api_404.status_code == 404
        assert api_404.json() == {"detail": "Not Found"}


def test_evaluation_datasets_discovers_benchmark_goldens(web_env: SimpleNamespace) -> None:
    pytest.importorskip("fastapi")
    bench_golden = (
        web_env.settings.data_dir / "benchmarks" / "demo_bench" / "retrieval-golden.jsonl"
    )
    bench_golden.parent.mkdir(parents=True, exist_ok=True)
    bench_golden.write_text(
        json.dumps(
            {
                "query": "hybrid retrieval",
                "expected_chunk_ids": [],
                "expected_sources": [],
                "expected_answerable": True,
                "collection": "default",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with _make_client(web_env.service) as client:
        response = client.get("/api/evaluation/datasets")
        assert response.status_code == 200
        body = response.json()
        names = [item["name"] for item in body["datasets"]]
        assert "demo_bench / retrieval-golden.jsonl" in names
        assert body["defaults"] == {
            "dense_weight": web_env.settings.retrieval_dense_weight,
            "sparse_weight": web_env.settings.retrieval_sparse_weight,
            "min_score": web_env.settings.no_answer_min_score,
            "top_k": web_env.settings.retrieval_top_k,
            "candidate_multiplier": web_env.settings.retrieval_candidate_multiplier,
            "reranker_provider": "none",
            "retrieval_mode": "standard",
            "agentic_max_steps": 3,
        }
        assert "available" in body["reranker_capability"]
        assert "warmed_up" in body["reranker_capability"]


def test_evaluation_run_supports_in_memory_overrides_and_readonly_safety(
    indexed_env: SimpleNamespace,
) -> None:
    pytest.importorskip("fastapi")
    golden = indexed_env.settings.data_dir / "golden" / "override_test.jsonl"
    golden.parent.mkdir(parents=True, exist_ok=True)
    golden.write_text(
        json.dumps(
            {
                "query": "alpha beta",
                "expected_chunk_ids": [],
                "expected_sources": [indexed_env.source_path],
                "expected_answerable": True,
                "collection": "default",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    orig_dense = indexed_env.settings.retrieval_dense_weight
    orig_min = indexed_env.settings.no_answer_min_score
    orig_multiplier = indexed_env.settings.retrieval_candidate_multiplier

    with _make_client(indexed_env.service, demo_readonly=True) as client:
        strict_resp = client.post(
            "/api/evaluation/run",
            json={
                "golden_path": str(golden),
                "top_k": 3,
                "quality_provider": "none",
                "dense_weight": 0.4,
                "min_score": 0.99,
                "candidate_multiplier": 6,
            },
        )
        assert strict_resp.status_code == 200, strict_resp.text
        strict_body = strict_resp.json()
        assert strict_body["status"] == "ok"
        assert strict_body["payload"]["retrieval_params"] == {
            "dense_weight": 0.4,
            "sparse_weight": 0.6,
            "min_score": 0.99,
            "top_k": 3,
            "candidate_multiplier": 6,
            "reranker_provider": "none",
            "reranker_model": None,
            "retrieval_mode": "standard",
            "agentic_max_steps": None,
        }
        assert strict_body["payload"]["timing"]["eval_ms"] >= 0.0
        assert strict_body["payload"]["timing"]["warmup_ms"] == 0.0
        assert strict_body["payload"]["timing"]["reranker_cache_hit"] is None
        assert strict_body["payload"]["cases"][0]["answered"] is False

        bad_weights = client.post(
            "/api/evaluation/run",
            json={
                "golden_path": str(golden),
                "top_k": 3,
                "dense_weight": 0.0,
                "sparse_weight": 0.0,
            },
        )
        assert bad_weights.status_code == 400

    assert indexed_env.settings.retrieval_dense_weight == orig_dense
    assert indexed_env.settings.no_answer_min_score == orig_min
    assert indexed_env.settings.retrieval_candidate_multiplier == orig_multiplier


def test_evaluation_reranker_warmup_memory_cache_and_unavailable_guard(
    indexed_env: SimpleNamespace,
) -> None:
    pytest.importorskip("fastapi")
    from agent_mini.libs.reranker.cross_encoder import CrossEncoderReranker

    golden = indexed_env.settings.data_dir / "golden" / "rerank_eval.jsonl"
    golden.parent.mkdir(parents=True, exist_ok=True)
    golden.write_text(
        json.dumps(
            {
                "query": ANSWERABLE_QUERY,
                "expected_chunk_ids": [],
                "expected_sources": [indexed_env.source_path],
                "expected_answerable": True,
                "collection": "default",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    # 1. 无精排依赖时：/datasets 报告不可用，强行开启 /run 返回 400
    unavailable_probe = lambda s: {  # noqa: E731
        "available": False,
        "model": s.reranker_model,
        "cached_locally": False,
        "reason": "当前环境未安装本地精排依赖，无法开启",
    }
    with _make_client(indexed_env.service, reranker_capability_probe=unavailable_probe) as client:
        ds = client.get("/api/evaluation/datasets").json()
        assert ds["reranker_capability"]["available"] is False
        blocked = client.post(
            "/api/evaluation/run",
            json={"golden_path": str(golden), "top_k": 3, "reranker_provider": "cross_encoder"},
        )
        assert blocked.status_code == 400

    # 2. 有依赖时：首次显式预热加载 1 次，第二次直接复用内存缓存（loader 仅调用 1 次）
    load_calls: list[tuple[str, int]] = []

    class _FakeCrossModel:
        def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
            return [float(len(pairs) - i) for i in range(len(pairs))]

    def fake_loader(model_name: str, max_length: int) -> _FakeCrossModel:
        load_calls.append((model_name, max_length))
        return _FakeCrossModel()

    available_probe = lambda s: {  # noqa: E731
        "available": True,
        "model": s.reranker_model,
        "cached_locally": True,
        "reason": None,
    }
    with _make_client(
        indexed_env.service,
        reranker_capability_probe=available_probe,
        cross_encoder_factory=lambda m, ml: CrossEncoderReranker(
            model_name=m, max_length=ml, loader=fake_loader
        ),
    ) as client:
        first = client.post(
            "/api/evaluation/run",
            json={"golden_path": str(golden), "top_k": 3, "reranker_provider": "cross_encoder"},
        )
        assert first.status_code == 200, first.text
        first_payload = first.json()["payload"]
        assert first_payload["retrieval_params"]["reranker_provider"] == "cross_encoder"
        assert first_payload["timing"]["reranker_cache_hit"] is False
        assert len(load_calls) == 1

        ds_after = client.get("/api/evaluation/datasets").json()
        assert ds_after["reranker_capability"]["warmed_up"] is True

        second = client.post(
            "/api/evaluation/run",
            json={"golden_path": str(golden), "top_k": 3, "reranker_provider": "cross_encoder"},
        )
        assert second.status_code == 200, second.text
        second_payload = second.json()["payload"]
        assert second_payload["timing"]["reranker_cache_hit"] is True
        assert len(load_calls) == 1

    assert indexed_env.settings.reranker_provider == "none"


def test_web_api_gzip_static_cache_headers_and_read_cache_invalidation(
    tmp_path: Path, indexed_env: SimpleNamespace
) -> None:
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text(
        "<!doctype html><html><body>CiteLens</body></html>", encoding="utf-8"
    )
    (assets_dir / "app-abc12345.js").write_text("console.log('ok');\n" * 120, encoding="utf-8")

    with _make_client(indexed_env.service, frontend_dist=dist_dir) as client:
        # 1. HTML uses no-cache; content-hashed /assets/* uses immutable caching + gzip
        root_resp = client.get("/", headers={"Accept-Encoding": "gzip"})
        assert root_resp.status_code == 200
        assert root_resp.headers.get("cache-control") == "no-cache"

        asset_resp = client.get("/assets/app-abc12345.js", headers={"Accept-Encoding": "gzip"})
        assert asset_resp.status_code == 200
        assert asset_resp.headers.get("cache-control") == "public, max-age=31536000, immutable"
        assert asset_resp.headers.get("content-encoding") == "gzip"

        # 2. Large JSON payloads are gzip-compressed; PDF gets private short cache
        docs_resp = client.get("/api/documents", headers={"Accept-Encoding": "gzip"})
        assert docs_resp.status_code == 200
        docs_payload = docs_resp.json()
        assert docs_payload["total"] == 1
        doc_id = docs_payload["documents"][0]["document_id"]

        detail_resp = client.get(f"/api/documents/{doc_id}", headers={"Accept-Encoding": "gzip"})
        assert detail_resp.status_code == 200
        assert detail_resp.headers.get("content-encoding") == "gzip"

        pdf_resp = client.get(f"/api/documents/{doc_id}/pdf", headers={"Accept-Encoding": "gzip"})
        assert pdf_resp.status_code == 200
        assert pdf_resp.headers.get("cache-control") == "private, max-age=300"
        assert pdf_resp.headers.get("content-encoding") is None

        # 3. SSE streaming endpoint stays uncompressed text/event-stream
        sse_resp = client.post(
            "/api/query/stream",
            json={"query": ANSWERABLE_QUERY, "top_k": 3},
            headers={"Accept-Encoding": "gzip"},
        )
        assert sse_resp.status_code == 200
        assert "text/event-stream" in sse_resp.headers.get("content-type", "")
        assert sse_resp.headers.get("content-encoding") is None
        frames = _parse_sse(sse_resp.text)
        assert frames[-1][0] == "done"

        # 4. Cached /api/overview & /api/documents immediately invalidate after write mutation
        ov_before = client.get("/api/overview").json()
        assert ov_before["documents"] == 1
        upload = client.post(
            "/api/documents/upload",
            files={"file": ("second.pdf", TINY_PDF + b"%extra\n", "application/pdf")},
            data={"collection": "default", "auto_ingest": "true", "force": "false"},
        )
        assert upload.status_code == 200
        ov_after = client.get("/api/overview").json()
        assert ov_after["documents"] == 2
        docs_after = client.get("/api/documents").json()
        assert docs_after["total"] == 2


def test_web_api_mcp_rpc_exposes_context_pages_resources_and_prompts(
    indexed_env: SimpleNamespace,
) -> None:
    with _make_client(indexed_env.service) as client:
        docs = client.get("/api/documents").json()["documents"]
        doc = docs[0]
        doc_id = doc["document_id"]
        first_chunk_id = doc["chunk_ids"][0]
        source_name = doc["source_name"]

        # 1. Context expansion via get_chunk_context
        ctx_resp = client.post(
            "/api/mcp/rpc",
            json={
                "jsonrpc": "2.0",
                "id": 101,
                "method": "tools/call",
                "params": {
                    "name": "get_chunk_context",
                    "arguments": {"chunk_id": first_chunk_id, "window": 1},
                },
            },
        )
        assert ctx_resp.status_code == 200
        ctx_sc = ctx_resp.json()["response"]["result"]["structuredContent"]
        assert ctx_sc["found"] is True
        assert ctx_sc["chunk_id"] == first_chunk_id

        # 2. Page reader via get_document_pages
        pages_resp = client.post(
            "/api/mcp/rpc",
            json={
                "jsonrpc": "2.0",
                "id": 102,
                "method": "tools/call",
                "params": {
                    "name": "get_document_pages",
                    "arguments": {"source": source_name, "start_page": 1},
                },
            },
        )
        assert pages_resp.status_code == 200
        assert pages_resp.json()["response"]["result"]["structuredContent"]["found"] is True

        # 3. Resources read + Prompts get
        res_resp = client.post(
            "/api/mcp/rpc",
            json={
                "jsonrpc": "2.0",
                "id": 103,
                "method": "resources/read",
                "params": {"uri": f"citelens://documents/{doc_id}"},
            },
        )
        assert res_resp.status_code == 200
        assert source_name in res_resp.json()["response"]["result"]["contents"][0]["text"]

        prompt_resp = client.post(
            "/api/mcp/rpc",
            json={
                "jsonrpc": "2.0",
                "id": 104,
                "method": "prompts/get",
                "params": {
                    "name": "grounded_qa_with_citations",
                    "arguments": {"question": ANSWERABLE_QUERY},
                },
            },
        )
        assert prompt_resp.status_code == 200
        prompt_text = prompt_resp.json()["response"]["result"]["messages"][0]["content"]["text"]
        assert ANSWERABLE_QUERY in prompt_text


def test_query_stream_agentic_and_claim_verification_events(indexed_env: SimpleNamespace) -> None:
    pytest.importorskip("fastapi")
    with _make_client(indexed_env.service, demo_readonly=True) as client:
        # 1. Agentic mode streams live agent_step events, extractive summary, and claim verification
        agentic_resp = client.post(
            "/api/query/stream",
            json={
                "query": (
                    "How does photosynthesis use chlorophyll? How do mitochondria generate ATP?"
                ),
                "top_k": 3,
                "collection": "default",
                "mode": "agentic",
                "max_steps": 3,
                "verify_claims": True,
            },
        )
        assert agentic_resp.status_code == 200
        frames = _parse_sse(agentic_resp.text)
        event_names = [name for name, _ in frames]
        assert "agent_step" in event_names
        assert "results" in event_names
        assert "answer_delta" in event_names
        assert "verification" in event_names
        assert event_names[-1] == "done"

        results_data = next(data for name, data in frames if name == "results")
        assert results_data["mode"] == "agentic"
        assert results_data["answer_source"] == "extractive"
        assert results_data["answerable"] is True

        verification_data = next(data for name, data in frames if name == "verification")
        assert verification_data["answer_source"] == "extractive"
        assert verification_data["total_claims"] >= 1
        assert verification_data["supported_count"] >= 1
        assert verification_data["claims"][0]["matched_document_id"] == indexed_env.document_id

        # 2. Standard mode with verify_claims=True also produces extractive summary + verification
        std_resp = client.post(
            "/api/query/stream",
            json={
                "query": ANSWERABLE_QUERY,
                "top_k": 3,
                "collection": "default",
                "mode": "standard",
                "verify_claims": True,
            },
        )
        assert std_resp.status_code == 200
        std_frames = _parse_sse(std_resp.text)
        std_names = [name for name, _ in std_frames]
        assert "answer_delta" in std_names
        assert "verification" in std_names
        assert "synthesis_skipped" not in std_names


def test_evaluation_run_supports_agentic_mode_and_claim_grounded_rate(
    indexed_env: SimpleNamespace,
) -> None:
    pytest.importorskip("fastapi")
    golden = _write_golden(indexed_env.settings.data_dir)
    with _make_client(indexed_env.service, demo_readonly=True) as client:
        resp = client.post(
            "/api/evaluation/run",
            json={
                "golden_path": str(golden),
                "top_k": 3,
                "quality_provider": "none",
                "retrieval_mode": "agentic",
                "agentic_max_steps": 3,
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "ok"
        payload = body["payload"]
        assert payload["retrieval_params"]["retrieval_mode"] == "agentic"
        assert payload["retrieval_params"]["agentic_max_steps"] == 3
        assert "claim_grounded_rate" in payload["averages"]
        assert payload["averages"]["claim_grounded_rate"] >= 0.5
        assert payload["cases"][0]["agent_steps"] >= 2

        invalid = client.post(
            "/api/evaluation/run",
            json={
                "golden_path": str(golden),
                "top_k": 3,
                "retrieval_mode": "unsupported_mode",
            },
        )
        assert invalid.status_code == 400
