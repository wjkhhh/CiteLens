# 功能：生成多页带表格的演示 PDF 并摄取到本地知识库，同时输出配套离线 Golden 评估集。
from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from agent_mini.config import Settings
from agent_mini.providers.factory import create_ingestion_pipeline
from agent_mini.runtime_config import harden_third_party_dotenv, load_runtime_settings

harden_third_party_dotenv()

ARCH_PAGES: list[tuple[str, str]] = [
    (
        "agent-mini Architecture Guide - Page 1: Hybrid Retrieval & Rerank",
        """
        <div style="font-family: sans-serif; color: #0f172a; line-height: 1.55; font-size: 11pt;">
          <h1 style="font-size: 17pt; color: #1d4ed8; margin-bottom: 6px;">
            1. Hybrid Retrieval, RRF Fusion &amp; Cross-Encoder Rerank
          </h1>
          <p style="color: #475569; margin-top: 0;">
            agent-mini 本地优先 RAG 引擎 · 混合检索与精排架构说明 (Page 1)
          </p>
          <p>
            agent-mini combines <b>Dense Semantic Retrieval</b> (Embedding + VectorStore) and
            <b>Sparse Lexical Retrieval</b> (language-aware BM25 with CJK bigrams and English
            stopword filtering). Both channels expand candidates using
            <code>candidate_multiplier * top_k</code> before merging via weighted
            <b>Reciprocal Rank Fusion (RRF)</b>.
          </p>
          <p>
            混合检索 RRF 融合通过加权倒数排名公式综合 Dense 与 BM25 候选池，再将 Top-M 候选送入
            Cross-Encoder 或 LLM Listwise Reranker 精排。Cross-Encoder 支持后台预热状态机
            (idle / warming / ready / failed)，首次查询在 warming_up 阶段立即无阻塞回退至 RRF，
            且不触发熔断器。
          </p>
          <table border="1" cellspacing="0" cellpadding="6"
                 style="width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 10pt;">
            <tr style="background-color: #eff6ff;">
              <th>Stage</th>
              <th>Method</th>
              <th>Default Parameter</th>
              <th>Fallback Policy</th>
            </tr>
            <tr>
              <td>Dense Retrieve</td>
              <td>HashEmbedding / OpenAI-compatible</td>
              <td>weight = 0.7</td>
              <td>Explicit error</td>
            </tr>
            <tr>
              <td>Sparse Retrieve</td>
              <td>BM25Indexer (CJK Bigram)</td>
              <td>weight = 0.3</td>
              <td>Collection pre-filter</td>
            </tr>
            <tr>
              <td>Fusion</td>
              <td>Weighted RRF</td>
              <td>k = 60, multiplier = 3</td>
              <td>Deterministic baseline</td>
            </tr>
            <tr>
              <td>Rerank</td>
              <td>Cross-Encoder / LLM Top-M</td>
              <td>top_m = 8, timeout = 20s</td>
              <td>Non-blocking RRF fallback</td>
            </tr>
          </table>
        </div>
        """,
    ),
    (
        "agent-mini Architecture Guide - Page 2: Consistency & WAL Recovery",
        """
        <div style="font-family: sans-serif; color: #0f172a; line-height: 1.55; font-size: 11pt;">
          <h1 style="font-size: 17pt; color: #047857; margin-bottom: 6px;">
            2. Multi-Storage Consistency, IndexManifest &amp; WAL Crash Recovery
          </h1>
          <p style="color: #475569; margin-top: 0;">
            四方存储对账、事务补偿与写前日志恢复机制 (Page 2)
          </p>
          <p>
            To keep <b>SQLite ingestion history</b>, <b>IndexManifest</b>, <b>Vector Store</b>,
            and <b>BM25</b> synchronized, every ingestion writes a pre-commit snapshot into an
            append-only <b>JSONL Write-Ahead Log (WAL)</b> with <code>os.fsync()</code> before
            mutating any index.
          </p>
          <p>
            当跨存储写入中途失败或发生进程强制退出时，IndexManifest 与 WAL 崩溃恢复机制会自动回滚
            新写入的 chunk_id 并还原事务前快照。运维人员可通过 DocumentManager 的 reconcile、
            repair 与 recover_pending_transactions 对齐四方数据，消除漂移与重复源清单。
          </p>
          <table border="1" cellspacing="0" cellpadding="6"
                 style="width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 10pt;">
            <tr style="background-color: #ecfdf5;">
              <th>Storage Layer</th>
              <th>Responsibility</th>
              <th>Recovery Mechanism</th>
            </tr>
            <tr>
              <td>SQLite History</td>
              <td>SHA256 file integrity &amp; skip check</td>
              <td>Snapshot restore on rollback</td>
            </tr>
            <tr>
              <td>IndexManifest</td>
              <td>Authoritative chunk/vector/BM25 mapping</td>
              <td>Reconcile &amp; duplicate detection</td>
            </tr>
            <tr>
              <td>Vector Store</td>
              <td>Local Chroma JSON or Qdrant REST</td>
              <td>Exact ID delete + snapshot upsert</td>
            </tr>
            <tr>
              <td>BM25 Index</td>
              <td>Sparse terms + tokenizer_version</td>
              <td>Auto rebuild + WAL compensation</td>
            </tr>
          </table>
        </div>
        """,
    ),
    (
        "agent-mini Architecture Guide - Page 3: MCP Stdio & No-Answer Gate",
        """
        <div style="font-family: sans-serif; color: #0f172a; line-height: 1.55; font-size: 11pt;">
          <h1 style="font-size: 17pt; color: #6d28d9; margin-bottom: 6px;">
            3. MCP JSON-RPC 2.0 Server, No-Answer Gate &amp; Observability
          </h1>
          <p style="color: #475569; margin-top: 0;">
            MCP 协议边界、双门拒答机制与全链路 Trace 可观测性 (Page 3)
          </p>
          <p>
            The dependency-free <b>MCP Stdio Server</b> speaks JSON-RPC 2.0 over stdin/stdout,
            handling <code>initialize</code>, <code>tools/list</code>, and
            <code>tools/call</code> for <code>query_knowledge_hub</code>. All diagnostic logs and
            exception details are strictly isolated to stderr so stdout only emits valid frames.
          </p>
          <p>
            拒答门控 (No-Answer Gate) 依据 Dense 最高相似度阈值 <code>min_score</code>、可选精排阈值
            <code>min_rerank_score</code>、最小来源数 <code>min_sources</code> 与强制引用
            <code>citation_required</code> 联合判定。未达门槛时禁止触发 LLM 答案合成，
            并返回结构化拒答原因。所有查询与摄取阶段均持久化至 JSONL Trace 供可观测工作台回放分析。
          </p>
        </div>
        """,
    ),
]

PARSING_PAGES: list[tuple[str, str]] = [
    (
        "PDF Parsing & Evaluation Handbook - Page 1: Parser Modes",
        """
        <div style="font-family: sans-serif; color: #0f172a; line-height: 1.55; font-size: 11pt;">
          <h1 style="font-size: 17pt; color: #b45309; margin-bottom: 6px;">
            1. PDF Parsing Modes: MarkItDown, PyMuPDF &amp; Hybrid Mapping
          </h1>
          <p style="color: #475569; margin-top: 0;">
            PDF 解析策略对比与物理页码映射原理 (Page 1)
          </p>
          <p>
            agent-mini supports three configurable PDF parser modes via <code>pdf.parser</code>
            or <code>AGENT_MINI_PDF_PARSER</code>:
          </p>
          <ul>
            <li><b>markitdown</b> (default): Preserves rich Markdown tables and headings, with
                automatic fallback to PyMuPDF when dependencies fail or text quality is
                rejected.</li>
            <li><b>pymupdf</b>: Extracts exact 1-based physical page boundaries quickly and writes
                <code>pdf-loader-v3:pymupdf</code>.</li>
            <li><b>hybrid</b>: Keeps MarkItDown Markdown structure while monotonically mapping
                content blocks onto PyMuPDF physical pages (<code>pdf-loader-v4:hybrid</code>).</li>
          </ul>
          <table border="1" cellspacing="0" cellpadding="6"
                 style="width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 10pt;">
            <tr style="background-color: #fffbeb;">
              <th>Mode</th>
              <th>Parser Version</th>
              <th>Physical Pages</th>
              <th>Best Use Case</th>
            </tr>
            <tr>
              <td>markitdown</td>
              <td>pdf-loader-v2</td>
              <td>Fallback on failure</td>
              <td>General PDFs with tables</td>
            </tr>
            <tr>
              <td>pymupdf</td>
              <td>pdf-loader-v3:pymupdf</td>
              <td>Exact 1-based pages</td>
              <td>Page-accurate citations &amp; speed</td>
            </tr>
            <tr>
              <td>hybrid</td>
              <td>pdf-loader-v4:hybrid</td>
              <td>Monotonic block mapping</td>
              <td>Long narrative &amp; structured reports</td>
            </tr>
          </table>
        </div>
        """,
    ),
    (
        "PDF Parsing & Evaluation Handbook - Page 2: Golden Evaluation & Public Demo",
        """
        <div style="font-family: sans-serif; color: #0f172a; line-height: 1.55; font-size: 11pt;">
          <h1 style="font-size: 17pt; color: #0369a1; margin-bottom: 6px;">
            2. Golden Set Evaluation &amp; Read-Only Public Demo Mode
          </h1>
          <p style="color: #475569; margin-top: 0;">
            离线检索评测指标与公网只读演示安全策略 (Page 2)
          </p>
          <p>
            Offline lightweight evaluation measures <b>Hit@K</b>, <b>MRR</b>,
            <b>source_coverage</b>, <b>no_answer_correct</b>, <b>page_hit / page_mrr</b>,
            and deterministic token-multiset <b>evidence_text_recall</b> without requiring
            external LLM API keys.
          </p>
          <p>
            When deployed publicly as a hosted demo, setting
            <code>AGENT_MINI_DEMO_READONLY=true</code> enables read-only demo mode: streaming SSE
            Q&amp;A, PDF page previews, trace inspection, MCP RPC debugging, and offline evaluation
            remain open, while upload, ingest, delete, rebuild, repair, WAL recovery, and paid
            external evaluation return structured HTTP 403 responses.
          </p>
        </div>
        """,
    ),
]


def _render_html_pdf(target: Path, pages: list[tuple[str, str]]) -> Path:
    import pymupdf

    target.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as document:
        for _title, html in pages:
            page = document.new_page(width=595, height=842)
            rect = pymupdf.Rect(46, 46, 549, 796)
            page.insert_htmlbox(rect, html)
        document.subset_fonts()
        document.save(str(target), garbage=4, deflate=True)
    return target


def seed_demo_workspace(
    settings: Settings,
    *,
    collection: str = "default",
    force: bool = False,
) -> dict[str, object]:
    """Generate real multi-page PDFs, ingest them with physical pages, and write a golden set."""
    demo_dir = settings.data_dir / "uploads" / collection
    arch_pdf = _render_html_pdf(demo_dir / "agent_mini_architecture_guide.pdf", ARCH_PAGES)
    parsing_pdf = _render_html_pdf(
        demo_dir / "pdf_parsing_and_evaluation_handbook.pdf", PARSING_PAGES
    )

    # 使用 pymupdf 解析器确保每个分块携带精确 1-based 物理页码，便于演示 PDF 联动跳转。
    seeded_settings = Settings(
        project_name=settings.project_name,
        data_dir=settings.data_dir,
        log_dir=settings.log_dir,
        default_collection=settings.default_collection,
        pdf_parser="pymupdf",
        embedding_provider=settings.embedding_provider,
        embedding_dimension=settings.embedding_dimension,
        vector_store_provider=settings.vector_store_provider,
        sparse_store_provider=settings.sparse_store_provider,
        no_answer_min_score=settings.no_answer_min_score,
        no_answer_min_sources=settings.no_answer_min_sources,
        citation_required=settings.citation_required,
    )
    pipeline = create_ingestion_pipeline(seeded_settings)
    results = [
        pipeline.run(arch_pdf, collection=collection, force=force).to_dict(),
        pipeline.run(parsing_pdf, collection=collection, force=force).to_dict(),
    ]

    golden_path = settings.data_dir / "golden" / "web_demo.jsonl"
    golden_path.parent.mkdir(parents=True, exist_ok=True)
    cases = [
        {
            "query": "Hybrid Retrieval RRF Fusion Cross-Encoder Rerank warming_up fallback",
            "expected_chunk_ids": [],
            "expected_sources": [str(arch_pdf)],
            "expected_pages": [1],
            "expected_answerable": True,
            "collection": collection,
        },
        {
            "query": "IndexManifest SQLite JSONL Write-Ahead Log WAL Crash Recovery reconcile",
            "expected_chunk_ids": [],
            "expected_sources": [str(arch_pdf)],
            "expected_pages": [2],
            "expected_answerable": True,
            "collection": collection,
        },
        {
            "query": "MCP Stdio Server JSON-RPC query_knowledge_hub No-Answer Gate min_score",
            "expected_chunk_ids": [],
            "expected_sources": [str(arch_pdf)],
            "expected_pages": [3],
            "expected_answerable": True,
            "collection": collection,
        },
        {
            "query": "PDF parser modes MarkItDown PyMuPDF Hybrid physical pages mapping",
            "expected_chunk_ids": [],
            "expected_sources": [str(parsing_pdf)],
            "expected_pages": [1],
            "expected_answerable": True,
            "collection": collection,
        },
        {
            "query": "Mars orbital colony tax rate 2099 Martian parliament decree",
            "expected_chunk_ids": [],
            "expected_sources": [],
            "expected_answerable": False,
            "collection": collection,
        },
    ]
    golden_path.write_text(
        "\n".join(json.dumps(case, ensure_ascii=False) for case in cases) + "\n",
        encoding="utf-8",
    )

    return {
        "collection": collection,
        "pdfs": [str(arch_pdf), str(parsing_pdf)],
        "golden_path": str(golden_path),
        "ingested": results,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate multi-page demo PDFs and seed the local agent-mini knowledge hub."
    )
    parser.add_argument("--settings", default=None, help="Optional settings YAML path.")
    parser.add_argument("--env-file", default=None, help="Optional allowlisted env file.")
    parser.add_argument("--collection", default="default", help="Target collection name.")
    parser.add_argument("--force", action="store_true", help="Force re-ingestion of demo PDFs.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        import pymupdf  # noqa: F401
    except ImportError:
        print('Demo PDF seeding requires PyMuPDF. Install with: pip install -e ".[pdf]"')
        return 2

    settings = load_runtime_settings(args.settings, env_file=args.env_file)
    summary = seed_demo_workspace(settings, collection=args.collection, force=args.force)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
