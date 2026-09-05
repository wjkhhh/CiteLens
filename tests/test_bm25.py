# 功能：验证 BM25 的中英文词法分析、持久化索引迁移和查询行为。
from __future__ import annotations

import json

import pytest

from agent_mini.core.types import ChunkRecord
from agent_mini.ingestion.storage.bm25 import BM25Indexer
from agent_mini.retrieval.retrievers import SparseRetriever


def _record(chunk_id: str, text: str) -> ChunkRecord:
    return ChunkRecord(
        chunk_id=chunk_id,
        text=text,
        metadata={"source": f"{chunk_id}.pdf", "collection": "manuals"},
    )


def test_bm25_matches_overlapping_chinese_bigrams_and_filters_english_stopwords(tmp_path):
    indexer = BM25Indexer(tmp_path / "bm25")
    indexer.upsert(
        [
            _record("attention", "The 注意力机制使用缩放点积计算相关性。"),
            _record("storage", "文档管理器负责索引一致性。"),
        ]
    )

    results = indexer.query("注意力公式", top_k=1)

    assert results[0].chunk_id == "attention"
    terms = indexer.get_by_ids(["attention"])[0].sparse_terms
    assert "注意" in terms
    assert "the" not in terms


def test_bm25_rebuilds_legacy_terms_when_tokenizer_version_changes(tmp_path):
    index_path = tmp_path / "bm25" / "index.json"
    index_path.parent.mkdir(parents=True)
    index_path.write_text(
        json.dumps(
            {
                "documents": {
                    "legacy": {
                        "text": "检索增强生成系统",
                        "metadata": {"source": "legacy.pdf", "collection": "manuals"},
                        "terms": {"检索增强生成系统": 1},
                        "length": 1,
                    }
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    indexer = BM25Indexer(index_path.parent)

    assert indexer.query("检索系统", top_k=1)[0].chunk_id == "legacy"
    persisted = json.loads(index_path.read_text(encoding="utf-8"))
    assert persisted["tokenizer_version"] == indexer.tokenizer_version


def test_bm25_indexes_caption_text_but_returns_original_chunk_text(tmp_path):
    indexer = BM25Indexer(tmp_path / "bm25")
    indexer.upsert(
        [
            ChunkRecord(
                chunk_id="captioned",
                text="原始正文",
                index_text="原始正文\n\n[Image caption] 涡轮泵结构示意图",
                metadata={"source": "manual.pdf"},
            )
        ]
    )

    results = indexer.query("涡轮泵结构", top_k=1)

    assert results[0].chunk_id == "captioned"
    assert results[0].text == "原始正文"
    assert BM25Indexer(tmp_path / "bm25").get_by_ids(["captioned"])[0].index_text == (
        "原始正文\n\n[Image caption] 涡轮泵结构示意图"
    )


def test_sparse_retriever_filters_collection_before_top_k_cutoff(tmp_path):
    indexer = BM25Indexer(tmp_path / "bm25")
    records = [
        ChunkRecord(
            chunk_id=f"other-{index}",
            text="needle needle needle",
            metadata={"source": f"other-{index}.pdf", "collection": "other"},
        )
        for index in range(4)
    ]
    records.append(
        ChunkRecord(
            chunk_id="wanted",
            text="needle " + "filler " * 100,
            metadata={"source": "wanted.pdf", "collection": "wanted"},
        )
    )
    indexer.upsert(records)

    results = SparseRetriever(indexer).retrieve(
        "needle",
        top_k=1,
        filters={"collection": "wanted"},
    )

    assert [result.chunk_id for result in results] == ["wanted"]


def test_bm25_filtered_scores_match_an_isolated_collection(tmp_path):
    target_records = [
        ChunkRecord(
            chunk_id="target-a",
            text="alpha beta",
            metadata={"source": "a.pdf", "collection": "target"},
        ),
        ChunkRecord(
            chunk_id="target-b",
            text="alpha alpha",
            metadata={"source": "b.pdf", "collection": "target"},
        ),
    ]
    mixed = BM25Indexer(tmp_path / "mixed")
    mixed.upsert(
        target_records
        + [
            ChunkRecord(
                chunk_id=f"other-{index}",
                text="beta " * 50,
                metadata={"source": f"other-{index}.pdf", "collection": "other"},
            )
            for index in range(10)
        ]
    )
    isolated = BM25Indexer(tmp_path / "isolated")
    isolated.upsert(target_records)

    actual = mixed.query("alpha beta", top_k=2, filters={"collection": "target"})
    expected = isolated.query("alpha beta", top_k=2)

    assert [result.chunk_id for result in actual] == [result.chunk_id for result in expected]
    assert [result.sparse_score for result in actual] == pytest.approx(
        [result.sparse_score for result in expected]
    )
