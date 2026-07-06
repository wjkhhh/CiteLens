# 功能：将切分后的 Chunk 批量编码为可写入向量库和稀疏索引的 ChunkRecord。
from __future__ import annotations

from agent_mini.core.types import Chunk, ChunkRecord
from agent_mini.libs.embedding.base import BaseEmbedding


class DenseEncoder:
    """Encodes chunks with an embedding provider while preserving metadata."""

    def __init__(self, embedding: BaseEmbedding) -> None:
        self.embedding = embedding

    def encode(self, chunks: list[Chunk]) -> list[ChunkRecord]:
        vectors = self.embedding.embed_texts([chunk.text for chunk in chunks])
        records: list[ChunkRecord] = []
        model_name = getattr(self.embedding, "model_name", self.embedding.__class__.__name__)

        for chunk, vector in zip(chunks, vectors, strict=True):
            metadata = dict(chunk.metadata)
            metadata.update(
                {
                    "document_id": chunk.document_id,
                    "chunk_index": chunk.chunk_index,
                    "start_offset": chunk.start_offset,
                    "end_offset": chunk.end_offset,
                }
            )
            records.append(
                ChunkRecord(
                    chunk_id=chunk.id,
                    text=chunk.text,
                    metadata=metadata,
                    embedding=vector,
                    embedding_model=str(model_name),
                    embedding_dim=len(vector),
                )
            )

        return records
