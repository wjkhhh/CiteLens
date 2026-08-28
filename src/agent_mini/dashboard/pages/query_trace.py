# 功能：渲染 Dashboard 查询执行与 Query Trace 排名详情页面。
from __future__ import annotations

from typing import Any

from agent_mini.dashboard.trace_reader import read_trace_jsonl


def render(st: Any, service: Any) -> None:
    st.title("Query 追踪")
    with st.form("query"):
        query = st.text_area("问题")
        collection = st.text_input("Collection（留空表示全部）", value="")
        top_k = st.number_input("Top K", min_value=1, value=5)
        if st.form_submit_button("查询"):
            st.json(service.query(query, collection or None, int(top_k)).to_dict())

    traces = read_trace_jsonl(service.settings.log_dir / "query_trace.jsonl", trace_type="query")
    if traces.invalid_lines:
        st.warning(f"忽略损坏行：{list(traces.invalid_lines)}")
    for trace in traces.records:
        with st.expander(str(trace.get("trace_id", "N/A"))):
            st.write(f"started_at: {trace.get('started_at', 'N/A')}")
            for stage in trace.get("stages", []):
                if isinstance(stage, dict):
                    st.subheader(str(stage.get("stage", "N/A")))
                    st.json(stage.get("details", {}))
