# 功能：验证阶段 D evaluate 命令能读取 golden JSONL 并输出轻量检索指标。
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from agent_mini.core.types import ChunkRecord
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.libs.embedding.hash import HashEmbedding
from agent_mini.libs.vector_store.chroma import ChromaStore

SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "evaluate.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("runtime_evaluate", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_evaluate_cli_runs_against_golden_jsonl(tmp_path):
    data_dir = tmp_path / "data"
    embedding = HashEmbedding(dimension=128)
    vector_store = ChromaStore(data_dir / "db" / "chroma")
    bm25 = BM25Indexer(data_dir / "db" / "bm25")
    text = "Alpha handbook explains retrieval evaluation."
    record = ChunkRecord(
        chunk_id="chunk-alpha",
        text=text,
        metadata={"source": "guide.pdf", "page": "1", "collection": "manuals"},
        embedding=embedding.embed_texts([text])[0],
        embedding_model=embedding.model_name,
        embedding_dim=128,
    )
    vector_store.upsert([record])
    bm25.upsert([record])

    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"paths:\n  data_dir: {data_dir.as_posix()}\nno_answer:\n  min_score: 0.0\n",
        encoding="utf-8",
    )
    golden_path = tmp_path / "golden.jsonl"
    golden_path.write_text(
        json.dumps(
            {
                "query": "alpha evaluation",
                "expected_chunk_ids": ["chunk-alpha"],
                "expected_sources": ["guide.pdf"],
                "expected_answerable": True,
                "collection": "manuals",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            sys.executable,
            "scripts/evaluate.py",
            "--golden",
            str(golden_path),
            "--settings",
            str(settings_path),
        ],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["case_count"] == 1
    assert payload["averages"]["hit"] == 1.0
    assert payload["averages"]["mrr"] == 1.0
    assert payload["averages"]["no_answer_correct"] == 1.0
    assert "quality" not in payload


def test_evaluate_cli_exposes_help():
    result = subprocess.run(
        [sys.executable, "scripts/evaluate.py", "--help"],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    assert "--golden" in result.stdout
    assert "--env-file" in result.stdout
    assert "--quality-provider" in result.stdout


def test_evaluate_cli_loads_explicit_env_before_creating_pipeline(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    """评测入口绕过安全 env 加载器时，本测试必须失败。"""
    module = _load_script()
    monkeypatch.delenv("EMBED_API_KEY", raising=False)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("project:\n  name: evaluate-runtime\n", encoding="utf-8")
    env_path = tmp_path / "runtime.env"
    env_path.write_text("EMBED_API_KEY=evaluate-secret\n", encoding="utf-8")
    golden_path = tmp_path / "golden.jsonl"
    golden_path.write_text("", encoding="utf-8")
    captured: dict[str, str] = {}

    def fake_create_pipeline(settings):
        captured["api_key"] = settings.embedding_api_key
        return object()

    monkeypatch.setattr(module, "create_retrieval_pipeline", fake_create_pipeline)

    exit_code = module.main(
        [
            "--golden",
            str(golden_path),
            "--settings",
            str(settings_path),
            "--env-file",
            str(env_path),
        ]
    )

    assert exit_code == 0
    assert captured == {"api_key": "evaluate-secret"}
    assert '"case_count": 0' in capsys.readouterr().out


def test_evaluate_cli_waits_for_warmable_reranker_before_first_case(
    tmp_path,
    monkeypatch,
) -> None:
    """批量评测未等待 CrossEncoder 时，开头用例会回退到 RRF。"""
    module = _load_script()
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("project:\n  name: evaluate-warmup\n", encoding="utf-8")
    env_path = tmp_path / "runtime.env"
    env_path.write_text("# no external providers\n", encoding="utf-8")
    golden_path = tmp_path / "golden.jsonl"
    golden_path.write_text(
        json.dumps({"query": "warm evaluation", "expected_answerable": False}) + "\n",
        encoding="utf-8",
    )
    events: list[object] = []

    class FakeReranker:
        def warm_up(self, *, wait: bool, retry_failed: bool = False) -> str:
            events.append(("warm_up", wait, retry_failed))
            return "ready"

    class FakeResponse:
        query = "warm evaluation"
        results = []
        answerable = False
        answer = None

    class FakePipeline:
        reranker = FakeReranker()

        def query(self, query: str, *, top_k: int, collection: str | None) -> FakeResponse:
            events.append(("query", query, top_k, collection))
            return FakeResponse()

    monkeypatch.setattr(module, "create_retrieval_pipeline", lambda _settings: FakePipeline())

    exit_code = module.main(
        [
            "--golden",
            str(golden_path),
            "--settings",
            str(settings_path),
            "--env-file",
            str(env_path),
        ]
    )

    assert exit_code == 0
    assert events == [
        ("warm_up", True, True),
        ("query", "warm evaluation", 5, None),
    ]


def test_evaluate_cli_unavailable_quality_provider_degrades_to_skip(tmp_path):
    golden_path = tmp_path / "golden.jsonl"
    golden_path.write_text(
        json.dumps({"query": "missing topic", "expected_answerable": False}) + "\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            sys.executable,
            "scripts/evaluate.py",
            "--golden",
            str(golden_path),
            "--quality-provider",
            "ragas",
        ],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["case_count"] == 1
    assert payload["quality"]["provider"] == "ragas"
    assert payload["quality"]["status"] == "skip"
    assert "reason" in payload["quality"]


def test_evaluate_cli_rejects_unknown_quality_provider(tmp_path):
    golden_path = tmp_path / "golden.jsonl"
    golden_path.write_text("", encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "scripts/evaluate.py",
            "--golden",
            str(golden_path),
            "--quality-provider",
            "unknown",
        ],
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode != 0
