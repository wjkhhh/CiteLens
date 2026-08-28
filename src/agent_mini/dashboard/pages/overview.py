# 功能：渲染 Dashboard 系统总览页面。
from __future__ import annotations

from typing import Any


def render(st: Any, service: Any) -> None:
    st.title("系统总览")
    overview = service.system_overview()
    columns = st.columns(4)
    columns[0].metric("文档", overview.get("documents", 0))
    columns[1].metric("预期 chunks", overview.get("expected_chunks", 0))
    columns[2].metric("Vector records", overview.get("present_vector_records", 0))
    columns[3].metric("BM25 records", overview.get("present_bm25_records", 0))
    if overview.get("consistent"):
        st.success("跨存储索引一致")
    else:
        st.warning("检测到索引不一致，请在 Ingestion 管理页执行 reconcile。")
    st.subheader("Provider")
    st.json(overview.get("providers", {}))
    st.subheader("一致性详情")
    st.json(overview.get("reconcile", {}))
