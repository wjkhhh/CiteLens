# 功能：渲染 Dashboard PDF 摄取、reconcile、repair 与恢复页面。
from __future__ import annotations

from typing import Any


def render(st: Any, service: Any) -> None:
    st.title("Ingestion 管理")
    with st.form("upload_ingest"):
        collection = st.text_input("Collection", value=service.settings.default_collection)
        uploaded = st.file_uploader("PDF", type=["pdf"])
        force = st.checkbox("强制重新摄取")
        if st.form_submit_button("保存并摄取"):
            if uploaded is None:
                st.warning("请选择 PDF。")
            else:
                try:
                    path = service.save_upload(uploaded.name, uploaded.getvalue(), collection)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    _show_result(st, service.ingest_pdf(path, collection, force=force))

    if st.button("只读 Reconcile"):
        _show_result(st, service.reconcile())
    with st.form("repair_indexes"):
        confirmed = st.checkbox("确认对不一致文档执行 repair")
        if st.form_submit_button("Repair"):
            _show_result(st, service.reconcile(repair=True, confirmed=confirmed))
    with st.form("recover_transactions"):
        confirmed = st.checkbox("确认恢复未完成摄取事务")
        if st.form_submit_button("Recover"):
            _show_result(st, service.recover(confirmed=confirmed))


def _show_result(st: Any, result: Any) -> None:
    getattr(st, "success" if result.status == "ok" else "warning")(result.message)
    st.json(result.to_dict())
