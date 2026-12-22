# 功能：提供零外部依赖的中英文检索分词与轻量停用词过滤，供 BM25 与基础文本处理共用。
"""Lightweight dependency-free bilingual tokenization and stopword filtering."""

from __future__ import annotations

import re

_TOKEN_PATTERN = re.compile(
    r"[A-Za-z][A-Za-z0-9_]*|\d+(?:\.\d+)?|[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]+"
)
_CJK_TOKEN_PATTERN = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]+$")

ENGLISH_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "how",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "should",
        "that",
        "the",
        "these",
        "this",
        "those",
        "to",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
        "would",
    }
)

_CHINESE_MODAL_PARTICLES = frozenset({"吗", "呢", "吧", "啊", "呀", "嘛", "哦", "啦"})
_CHINESE_DE_KEEP = frozenset({"目的", "标的", "的确"})
_CHINESE_STOP_BIGRAMS = frozenset(
    {
        "什么",
        "怎么",
        "怎样",
        "如何",
        "为什",
        "为何",
        "哪些",
        "哪个",
        "多少",
        "是否",
        "能否",
        "可否",
        "请问",
        "我们",
        "你们",
        "他们",
        "它们",
        "这个",
        "那个",
        "这些",
        "那些",
    }
)


def tokenize_bilingual(text: str) -> list[str]:
    """Tokenize English words, numbers, and CJK bigrams with lightweight stopword filtering."""
    raw_terms: list[str] = []
    filtered_terms: list[str] = []

    for match in _TOKEN_PATTERN.finditer(text):
        token = match.group(0).lower()
        if _CJK_TOKEN_PATTERN.fullmatch(token):
            bigrams = _cjk_bigrams(token)
            raw_terms.extend(bigrams)
            filtered_terms.extend(term for term in bigrams if not _is_chinese_stop_term(term))
        else:
            raw_terms.append(token)
            if token not in ENGLISH_STOPWORDS:
                filtered_terms.append(token)

    return filtered_terms if filtered_terms else raw_terms


def _cjk_bigrams(token: str) -> list[str]:
    if len(token) == 1:
        return [token]
    return [token[index : index + 2] for index in range(len(token) - 1)]


def _is_chinese_stop_term(term: str) -> bool:
    if len(term) == 1:
        return term in _CHINESE_MODAL_PARTICLES or term == "的"
    if term in _CHINESE_STOP_BIGRAMS:
        return True
    if any(ch in _CHINESE_MODAL_PARTICLES for ch in term):
        return True
    if ("的" in term) and term not in _CHINESE_DE_KEEP:
        return True
    return False
