# 功能：验证加权 RRF 会按配置优先保留语义检索结果。
from agent_mini.core.types import RetrievalResult
from agent_mini.retrieval.fusion import reciprocal_rank_fusion


def _result(chunk_id: str) -> RetrievalResult:
    return RetrievalResult(chunk_id=chunk_id, text=chunk_id, metadata={})


def test_weighted_rrf_prioritizes_dense_results_when_sparse_channel_is_downweighted():
    fused = reciprocal_rank_fusion(
        [[_result("dense-hit")], [_result("sparse-noise")]],
        top_k=2,
        weights=[0.7, 0.3],
    )

    assert [result.chunk_id for result in fused] == ["dense-hit", "sparse-noise"]
