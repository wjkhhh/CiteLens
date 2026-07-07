# agent-mini

agent-mini 是一个本地优先的 Python RAG MCP Server 项目。当前已完成阶段 A-E：工程骨架、可插拔接口层、PDF 摄取链路、本地 hybrid retrieval、query trace、轻量评估，以及最小 MCP Stdio Server 与 `query_knowledge_hub` tool。下一阶段是阶段 F：端到端 MVP 验收收口。

## 当前能力

- Python 包结构：`src/agent_mini/`、`tests/`、`pyproject.toml`
- 配置加载：`Settings.load()` 支持 YAML 和环境变量覆盖
- PDF 摄取：MarkItDown first，输出 canonical Markdown
- 文件完整性：SHA256 + SQLite 摄取历史，支持重复文件跳过
- Chunking：保留 `source`、`page`、`chunk_index`、offset metadata
- Dense 索引：当前本地 JSON 版 `ChromaStore`
- Sparse 索引：BM25 JSON 持久化
- Provider 工厂：统一创建 embedding、vector store、BM25、ingestion/retrieval pipeline
- Retrieval：Dense + Sparse + RRF Fusion
- no-answer：支持 `min_score`、`min_sources`、`citation_required`
- Trace：`logs/ingestion_trace.jsonl`、`logs/query_trace.jsonl`
- Evaluation：golden JSONL + hit/MRR/no-answer/source coverage 指标
- MCP：最小 JSON-RPC/Stdio Server，暴露 `query_knowledge_hub` tool

## 安装

使用项目虚拟环境安装开发依赖：

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

当前项目验证过的虚拟环境 Python 版本是 3.11.7。

## 验证

从 PowerShell 运行统一验证入口：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\verify.ps1
```

当前期望结果：

- `ruff check .`
- `ruff format --check .`
- `pytest`
- `python -m build`
- e2e 已加入 MCP stdio 子进程测试；完整验证需运行 `scripts/verify.ps1`

最近完整验证状态：32 tests passed，lint/format/build/MCP e2e 通过。

## 摄取 PDF

```powershell
.\.venv\Scripts\python.exe scripts\ingest.py --path path\to\file.pdf --collection default
```

说明：

- 默认 PDF 转换依赖 MarkItDown。
- 复杂 PDF、表格、扫描件和 OCR fallback 尚未实现，计划在 M1 强化。
- 当前 CLI 支持单文件摄取，目录批量摄取后续扩展。

## 本地查询

```powershell
.\.venv\Scripts\python.exe scripts\query.py --query "你的问题" --collection default --top-k 5
```

输出包含：

- `answerable`
- `results`
- `citations`
- `no_answer_reason`

当前不会调用 LLM 生成自然语言答案，只返回检索结果、引用和 no-answer 状态。

## 运行轻量评估

```powershell
.\.venv\Scripts\python.exe scripts\evaluate.py --golden data\golden\minimal.jsonl
```

golden JSONL case 示例：

```json
{"query":"项目是否支持本地 RAG 检索？","expected_chunk_ids":[],"expected_sources":[],"expected_answerable":false,"collection":"default"}
```

评估输出包含 case 明细和平均指标，例如 `hit`、`mrr`、`no_answer_correct`、`source_coverage`。

## MCP Stdio Server

```powershell
.\.venv\Scripts\python.exe scripts\mcp_server.py
```

当前暴露工具：`query_knowledge_hub(query, top_k?, collection?)`。Server 从 stdin 读取一行一个 JSON-RPC 请求，并只向 stdout 写回 JSON-RPC 响应；普通调试信息不应写入 stdout。

## 当前内置 Provider

当前 provider 工厂只支持内置本地实现：

| 类型 | 配置值 | 当前实现 |
| --- | --- | --- |
| embedding | `hash` | `HashEmbedding` |
| vector store | `local_chroma` | 本地 JSON 版 `ChromaStore` |
| sparse store | `bm25` | `BM25Indexer` |

可用环境变量：

- `AGENT_MINI_SETTINGS`
- `AGENT_MINI_DATA_DIR`
- `AGENT_MINI_LOG_DIR`
- `AGENT_MINI_EMBEDDING_PROVIDER`
- `AGENT_MINI_VECTOR_STORE_PROVIDER`
- `AGENT_MINI_SPARSE_STORE_PROVIDER`

真实 Chroma、Ollama、OpenAI、Qdrant、FAISS 等 provider 尚未接入。

## 当前限制

- MCP Server 当前为最小 JSON-RPC/Stdio 实现，尚未接入官方 SDK。
- `ChromaStore` 当前不是 `chromadb`，而是保留接口名的 JSON 持久化实现。
- `HashEmbedding` 适合 deterministic MVP 和测试，不代表真实语义检索质量。
- Splitter 当前是无外部依赖的 `RecursiveSplitter`，不是 LangChain splitter。
- Rerank provider 尚未接入。
- 端到端 ingest -> query -> MCP -> evaluate 尚未完成。

## 文档入口

- 产品/框架需求：[docs/SPEC.md](docs/SPEC.md)
- 验收标准：[docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)
- 实施计划：[docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)
- 优化 backlog：[docs/OPTIMIZATION_BACKLOG.md](docs/OPTIMIZATION_BACKLOG.md)
