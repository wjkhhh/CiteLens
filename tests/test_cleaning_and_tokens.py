# 功能：验证 PDF 规则去噪（重复页眉页脚与孤立页码）以及零依赖中英文轻量停用词分词。
from __future__ import annotations

from agent_mini.core.text_tokens import tokenize_bilingual
from agent_mini.ingestion.cleaning import clean_pdf_pages


def test_clean_pdf_pages_strips_repeating_headers_footers_and_page_numbers() -> None:
    pages = [
        "第6 章哈希表   www.hello-algo.com   115\n\n开放寻址线性探测正文。\n   115",
        "第6 章哈希表   www.hello-algo.com   116\n\n懒删除使用 TOMBSTONE 标记。\n   116",
        "第6 章哈希表   www.hello-algo.com   117\n\n负载因子超过阈值会触发扩容。\n   117",
    ]

    cleaned = clean_pdf_pages(pages)

    assert len(cleaned) == 3
    for idx, page in enumerate(cleaned):
        assert "www.hello-algo.com" not in page
        assert f"{115 + idx}" not in page
    assert "开放寻址线性探测正文。" in cleaned[0]
    assert "TOMBSTONE" in cleaned[1]
    assert "负载因子超过阈值会触发扩容。" in cleaned[2]


def test_clean_pdf_pages_preserves_short_two_page_documents_and_unique_headings() -> None:
    pages = ["第一页标题\n正文内容", "第二页标题\n更多正文"]

    cleaned = clean_pdf_pages(pages)

    assert cleaned == pages


def test_tokenize_bilingual_filters_chinese_and_english_stopwords_with_fallback() -> None:
    tokens = tokenize_bilingual("为什么开放寻址哈希表不能直接删除元素吗？What is RAG?")

    assert "开放" in tokens
    assert "哈希" in tokens
    assert "删除" in tokens
    assert "rag" in tokens
    assert "什么" not in tokens
    assert "为什" not in tokens
    assert "what" not in tokens
    assert "is" not in tokens

    # 极端纯停用词查询应优雅回退，避免返回空词项
    fallback = tokenize_bilingual("什么怎么")
    assert fallback
