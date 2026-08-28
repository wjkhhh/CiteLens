# 功能：组装六页 Streamlit Dashboard，并延迟创建本地业务服务。
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agent_mini.config import Settings
from agent_mini.dashboard.pages import (
    documents,
    evaluation,
    ingestion,
    ingestion_trace,
    overview,
    query_trace,
)
from agent_mini.dashboard.services import DashboardService

PageRenderer = Callable[[Any, DashboardService], None]

PAGE_RENDERERS: dict[str, PageRenderer] = {
    "系统总览": overview.render,
    "数据浏览器": documents.render,
    "Ingestion 管理": ingestion.render,
    "Query 追踪": query_trace.render,
    "Ingestion 追踪": ingestion_trace.render,
    "评估面板": evaluation.render,
}


def main() -> None:
    import streamlit as st

    st.set_page_config(page_title="agent-mini", layout="wide")
    settings = Settings.load()
    service_factory = st.cache_resource(show_spinner=False)(DashboardService)
    service = service_factory(settings)
    page = st.sidebar.radio("页面", list(PAGE_RENDERERS))
    PAGE_RENDERERS[page](st, service)


if __name__ == "__main__":
    main()
