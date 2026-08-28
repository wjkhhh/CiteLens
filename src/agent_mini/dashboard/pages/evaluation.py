# 功能：渲染 Dashboard 轻量与可选生成质量评估页面。
from __future__ import annotations

from typing import Any


def render(st: Any, service: Any) -> None:
    st.title("评估面板")
    with st.form("evaluation"):
        golden_path = st.text_input("Golden JSONL 路径", value="data/golden/minimal.jsonl")
        top_k = st.number_input("Top K", min_value=1, value=5)
        provider = st.selectbox("质量 Provider", ["none", "ragas", "deepeval"])
        confirmed = st.checkbox("确认可选 provider 可能访问网络并消耗 tokens")
        if st.form_submit_button("运行评估"):
            result = service.run_evaluation(
                golden_path,
                top_k=int(top_k),
                quality_provider=provider,
                confirmed_external=confirmed,
            )
            getattr(st, "success" if result.status == "ok" else "warning")(result.message)
            st.json(result.to_dict())
