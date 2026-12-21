# 功能：提供无外部依赖的确定性文本向量化实现，支持英文词项与中文二元组分词，供本地默认流程使用。
from __future__ import annotations

import hashlib
import math
import re

from agent_mini.libs.embedding.base import BaseEmbedding

_TOKEN_PATTERN = re.compile(
    r"[A-Za-z][A-Za-z0-9_]*|\d+(?:\.\d+)?|[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]+"
)
_CJK_TOKEN_PATTERN = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]+$")


class HashEmbedding(BaseEmbedding):
    """Deterministic hashing embedding used as the local MVP default."""

    def __init__(self, *, dimension: int = 128, model_name: str = "hash-embedding-v1") -> None:
        if dimension <= 0:
            raise ValueError("dimension must be positive")
        self.dimension = dimension
        self.model_name = model_name

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for token in _tokenize(text):
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[bucket] += sign

        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            return vector
        return [value / norm for value in vector]


def _tokenize(text: str) -> list[str]:
    terms: list[str] = []
    for match in _TOKEN_PATTERN.finditer(text):
        token = match.group(0).lower()
        if _CJK_TOKEN_PATTERN.fullmatch(token):
            if len(token) == 1:
                terms.append(token)
            else:
                terms.extend(token[idx : idx + 2] for idx in range(len(token) - 1))
        else:
            terms.append(token)
    return terms
