# 功能：组装六页 Streamlit Dashboard，并延迟创建本地业务服务。
from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from agent_mini.runtime_config import (
    RUNTIME_ENV_FILE_ENV,
    harden_third_party_dotenv,
    load_runtime_settings,
)

harden_third_party_dotenv()

from agent_mini.dashboard.pages import (  # noqa: E402
    documents,
    evaluation,
    ingestion,
    ingestion_trace,
    overview,
    query_trace,
)
from agent_mini.dashboard.services import DashboardService  # noqa: E402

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
    settings = load_runtime_settings(env_file=os.environ.get(RUNTIME_ENV_FILE_ENV))
    service_factory = st.cache_resource(show_spinner=False)(DashboardService)
    service = service_factory(settings)
    page = st.sidebar.radio("页面", list(PAGE_RENDERERS))
    PAGE_RENDERERS[page](st, service)


if __name__ == "__main__":
    main()
