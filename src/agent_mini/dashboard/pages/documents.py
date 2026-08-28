# 功能：渲染 Dashboard 文档浏览、删除与重建页面。
from __future__ import annotations

from typing import Any


def render(st: Any, service: Any) -> None:
    st.title("数据浏览器")
    collection = st.text_input("Collection（留空表示全部）", value="")
    documents = service.list_documents(collection or None)
    st.dataframe(documents, use_container_width=True)
    if not documents:
        st.info("没有匹配文档。")
        return
    by_id = {item["document_id"]: item for item in documents}
    document_id = st.selectbox(
        "文档", list(by_id), format_func=lambda key: by_id[key]["source_path"]
    )
    document = service.get_document(document_id)
    st.json(document.to_dict())

    selected = by_id[document_id]
    with st.form("delete_document"):
        confirmed = st.checkbox("确认删除该文档的 vector、BM25、history 和 manifest")
        if st.form_submit_button("删除文档"):
            result = service.delete_document(
                selected["source_path"], selected["collection"], confirmed=confirmed
            )
            _show_result(st, result)
    with st.form("rebuild_document"):
        confirmed = st.checkbox("确认强制重建该文档")
        if st.form_submit_button("重建文档"):
            if not confirmed:
                st.warning("请先确认重建。")
            else:
                _show_result(
                    st,
                    service.rebuild_document(selected["source_path"], selected["collection"]),
                )


def _show_result(st: Any, result: Any) -> None:
    getattr(st, "success" if result.status == "ok" else "warning")(result.message)
    st.json(result.to_dict())
