# 功能：渲染 Dashboard Ingestion Trace 阶段和 fallback 详情页面。
from __future__ import annotations

from typing import Any

from agent_mini.dashboard.trace_reader import read_trace_jsonl


def render(st: Any, service: Any) -> None:
    st.title("Ingestion 追踪")
    traces = read_trace_jsonl(
        service.settings.log_dir / "ingestion_trace.jsonl", trace_type="ingestion"
    )
    if traces.missing:
        st.info("尚无 ingestion trace。")
    if traces.invalid_lines:
        st.warning(f"忽略损坏行：{list(traces.invalid_lines)}")
    for trace in traces.records:
        with st.expander(str(trace.get("trace_id", "N/A"))):
            st.write(f"started_at: {trace.get('started_at', 'N/A')}")
            for stage in trace.get("stages", []):
                if isinstance(stage, dict):
                    st.write(
                        {
                            "stage": stage.get("stage", "N/A"),
                            "method": stage.get("method", "N/A"),
                            "elapsed_ms": stage.get("elapsed_ms", "N/A"),
                            "details": stage.get("details", {}),
                            "error": stage.get("error"),
                        }
                    )
