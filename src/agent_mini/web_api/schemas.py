# 功能：定义 Web API 请求体、响应契约及只读演示模式异常类型。
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from agent_mini.web_api import DEMO_READONLY_PAYLOAD


class DemoReadOnlyError(RuntimeError):
    """Raised when a mutating endpoint is invoked in public read-only demo mode."""

    def __init__(self, payload: dict[str, str] | None = None) -> None:
        self.payload = dict(payload or DEMO_READONLY_PAYLOAD)
        super().__init__(self.payload["message"])


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1, description="检索或问答问题")
    top_k: int = Field(default=5, ge=1, le=50, description="返回最大分块数")
    collection: str | None = Field(default=None, description="可选集合过滤")
    mode: Literal["standard", "agentic"] = Field(
        default="standard",
        description="检索模式：standard（单跳）或 agentic（可控多跳）",
    )
    max_steps: int = Field(
        default=3,
        ge=2,
        le=4,
        description="Agentic 多跳模式最大执行步数上限（2~4）",
    )
    verify_claims: bool = Field(
        default=False,
        description="是否启用离线抽取式摘要与句级引证核验",
    )


class IngestRequest(BaseModel):
    source_path: str = Field(..., min_length=1, description="待摄取 PDF 文件路径")
    collection: str = Field(default="default", min_length=1, description="目标集合")
    force: bool = Field(default=False, description="是否忽略文件哈希跳过检查强制重摄取")


class DeleteDocumentRequest(BaseModel):
    source: str = Field(..., min_length=1, description="文档 source_path")
    collection: str = Field(default="default", min_length=1, description="文档所属集合")
    confirmed: bool = Field(default=False, description="删除操作显式二次确认")


class RebuildDocumentRequest(BaseModel):
    source: str = Field(..., min_length=1, description="文档 source_path")
    collection: str = Field(default="default", min_length=1, description="文档所属集合")


class ReconcileRequest(BaseModel):
    repair: bool = Field(default=False, description="是否执行 best-effort 修复")
    confirmed: bool = Field(default=False, description="修复操作显式二次确认")


class RecoverRequest(BaseModel):
    confirmed: bool = Field(default=False, description="WAL 恢复显式二次确认")


class EvaluationRunRequest(BaseModel):
    golden_path: str = Field(
        default="data/golden/minimal.jsonl",
        min_length=1,
        description="Golden JSONL 文件路径",
    )
    top_k: int = Field(default=5, ge=1, le=50, description="检索 Top-K")
    quality_provider: str = Field(
        default="none",
        description="可选生成质量评估器：none / ragas / deepeval",
    )
    confirmed_external: bool = Field(
        default=False,
        description="使用外部付费质量评估器时的显式确认",
    )
    dense_weight: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="可选：本次评测临时覆盖的语义检索权重（仅内存生效）",
    )
    sparse_weight: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="可选：本次评测临时覆盖的关键词检索权重（仅内存生效）",
    )
    min_score: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="可选：本次评测临时覆盖的拒答最低相关度门槛（仅内存生效）",
    )
    candidate_multiplier: int | None = Field(
        default=None,
        ge=1,
        le=10,
        description="可选：本次评测临时覆盖的初筛放大倍数（仅内存生效）",
    )
    reranker_provider: str | None = Field(
        default=None,
        description="可选：本次评测临时切换的精排模式（none / cross_encoder，仅内存生效）",
    )
    retrieval_mode: str | None = Field(
        default=None,
        description="可选：本次评测临时切换检索模式（standard / agentic，仅内存生效）",
    )
    agentic_max_steps: int | None = Field(
        default=None,
        ge=2,
        le=4,
        description="可选：Agentic 多跳模式最大步数（2~4，仅内存生效）",
    )


class McpRpcResponse(BaseModel):
    response: dict[str, Any] | None
    elapsed_ms: float
    stderr_logs: list[str] = Field(default_factory=list)
