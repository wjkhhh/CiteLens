# 功能：将切分后的 Chunk 批量编码为可写入向量库和稀疏索引的 ChunkRecord。
from __future__ import annotations

from agent_mini.core.types import Chunk, ChunkRecord
from agent_mini.ingestion.image_captions import build_index_text
from agent_mini.libs.embedding.base import BaseEmbedding


class DenseEncoder:
    """Encodes chunks with an embedding provider while preserving metadata."""

    def __init__(
        self,
        embedding: BaseEmbedding,
        *,
        include_image_captions: bool = False,
        max_caption_chars: int = 500,
    ) -> None:
        self.embedding = embedding
        self.include_image_captions = include_image_captions
        self.max_caption_chars = max_caption_chars

    def encode(self, chunks: list[Chunk]) -> list[ChunkRecord]:
        index_texts = [
            build_index_text(
                chunk,
                enabled=self.include_image_captions,
                max_chars=self.max_caption_chars,
            )
            for chunk in chunks
        ]
        vectors = self.embedding.embed_texts(index_texts)
        records: list[ChunkRecord] = []
        model_name = getattr(self.embedding, "model_name", self.embedding.__class__.__name__)

        for chunk, index_text, vector in zip(chunks, index_texts, vectors, strict=True):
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
                    index_text=index_text if index_text != chunk.text else None,
                    metadata=metadata,
                    embedding=vector,
                    embedding_model=str(model_name),
                    embedding_dim=len(vector),
                )
            )

        return records
