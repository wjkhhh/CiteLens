# 产品 / 框架需求说明

本文档定义本项目的产品范围、架构边界与分层演进目标。后续开发与验收以本文档为准；暂不落地的优化项统一记录在 `docs/OPTIMIZATION_BACKLOG.md`。

## 1. 背景

本项目是一个基于 Python 的模块化 RAG MCP Server，结合多阶段检索增强生成（RAG, Retrieval-Augmented Generation）与模型上下文协议（MCP, Model Context Protocol），目标是搭建一个可扩展、高可观测、易迭代的智能问答与知识检索框架。

项目定位为本地优先、可观测、可复现的知识库检索服务与调试工作台。系统同时提供标准 MCP 接口，可接入 GitHub Copilot、Claude Desktop、Cursor 等 MCP Client，使用户既可通过 Web 工作台溯源调试，也可直接在已有 AI 助手中查询私有知识库。

## 2. 项目目标

- 提供符合 MCP 标准的本地知识检索 Server，通过 Stdio 与 MCP Client 通信。
- 实现从文档摄取、解析、切分、索引到查询、检索、重排和引用返回的完整 RAG 主链路。
- 采用可插拔架构，支持替换 LLM、Embedding、Splitter、VectorStore、Reranker、Evaluator 等组件。
- MVP 默认支持 PDF 文档摄取，并将 PDF 解析为规范化 Markdown 文本，便于高质量切分和检索。
- MVP 默认实现混合检索：Dense Embedding + Sparse BM25 + RRF 融合，可选接入 Rerank。
- MVP 必须返回可追溯 citations，并具备低置信拒答机制。
- MVP 必须记录最小 Query/Ingestion Trace，方便定位检索和摄取问题。
- 阶段 H 已交付 Dashboard、Ragas/DeepEval optional evaluator 与 Image Caption 检索增强；阶段 I 专项已交付 CiteLens Web 全栈工作台、完整只读 MCP 三原语、Agentic Multi-hop 检索与句级引证核验；多格式摄取与多租户云端部署继续保留到后续阶段。
- 保持本地优先、易部署、可观测、可扩展的工程形态。

## 3. MVP 范围与分层交付

### 3.1 MVP 必做

MVP 目标是形成一个小而完整的 RAG + MCP 闭环：

- Python 工程骨架：`pyproject.toml`、`src/`、`tests/`、配置加载、基础导入测试。
- PDF 摄取：MarkItDown first，将 PDF 转为 canonical Markdown；失败时给出明确错误，不静默吞掉。
- Chunking：基于 Markdown 的递归切分，保留 source、page、chunk_index、offset 等定位信息。
- 本地索引：当前以 JSON 持久化版 `ChromaStore` 负责 dense vector，BM25 负责 sparse index，SQLite 负责摄取历史；真实 Chroma 依赖作为后续可替换实现。
- 查询链路：`scripts/query.py` 可返回 Top-K chunks、scores、citations。
- MCP Tool：`query_knowledge_hub(query, top_k?, collection?)` 可通过 Stdio 调用，并返回 Markdown + structured citations。
- 拒答机制：当检索结果低于阈值或没有 citations 时，返回明确的 no-answer 响应。
- 最小可观测性：写入 JSONL trace，记录 ingestion/query 的关键阶段和耗时。
- 自动化验证：`scripts/verify.ps1` 可运行 Python lint/test/e2e，未配置项必须明确 `SKIP`。

### 3.2 M1 强化

M1 用于把 MVP 做稳：

- PDF 解析 fallback：在 MarkItDown 质量不足或失败时，接入 PyMuPDF、pdfplumber 或 OCR。
- `DocumentManager` / `IndexManifest`：协调 Chroma、BM25、SQLite、图片文件的一致性删除、重建和修复。
- MCP 协议测试：以子进程启动 server，验证 stdout 只包含合法 JSON-RPC 消息。
- 多存储稳定性：补齐删除、重建、reconcile 和跨存储一致性测试。

### 3.3 M2 扩展

M2 用于增强可视化、评估和检索质量：

- Streamlit Dashboard：系统总览、数据浏览、摄取管理、Query Trace、Ingestion Trace、评估面板。
- Rerank provider：Cross-Encoder、LLM Rerank，并带超时和 fallback。
- Ragas / DeepEval：作为 optional extras 接入，不作为默认必装依赖。
- Image Caption：保留独立字段和 metadata，再按配置决定是否拼接进检索文本。

### 3.4 M3 未来方向

- DOCX、PPTX、XLSX、HTML、代码仓库等多格式摄取。
- 云端部署、多租户、权限控制、团队共享。
- Agentic RAG：暴露更细粒度 tools，如 list_directory、preview_document、verify_fact、self_check。

## 4. 非目标

当前阶段暂不追求以下能力：

- MVP 不建设独立 Chat UI，优先通过 MCP Client 使用。
- MVP 不支持分布式部署、多租户、高并发生产环境。
- MVP 不支持所有文档格式；以 PDF 为主，后续再扩展 DOCX、PPTX、XLSX、HTML、代码仓库等。
- 不强绑定任何单一模型供应商或云服务。
- 不默认引入重量级数据库服务；本地持久化优先使用 SQLite、Chroma 和文件系统。
- MVP 不做复杂多模态向量检索；图片能力先以元数据和 caption 字段预留，是否参与检索由后续阶段决定。

## 5. 用户与使用场景

### 5.1 目标用户

- 需要本地私有知识库检索能力，并希望接入 Copilot / Claude / Cursor 等 AI 助手的用户。
- 需要在本地对 PDF 检索、重排、多跳策略与引证核验进行可观测调试与基准评测的工程师。
- 希望基于模块化 RAG 框架二次开发业务知识库、Agent 工具或垂直领域问答系统的开发者。

### 5.2 核心场景

- 用户将 PDF 文档摄取到本地知识库，系统完成解析、切分、embedding、BM25 索引和向量入库。
- 用户在 MCP Client 中调用 `query_knowledge_hub`，系统返回相关片段、答案上下文和可追溯引用。
- 开发者通过 CLI 脚本执行 ingest、query、evaluate，验证完整链路。
- 开发者通过 trace 文件定位摄取和检索坏 Case。
- 开发者可通过本地 Dashboard 浏览已摄入文档、Chunk、图片说明、Trace 和评估结果。

## 6. 功能需求

### 6.1 数据摄取链路

- 支持文件完整性检查：摄取前计算 SHA256，若文件已成功处理且未变化，应跳过重复处理。
- 默认使用 SQLite 记录摄取历史，数据库路径建议为 `data/db/ingestion_history.db`。
- 当前阶段优先实现 PDF Loader，将 PDF 转为 canonical Markdown 子集。
- 默认 PDF 解析策略为 MarkItDown first；fallback 解析器放入 M1，不阻塞 MVP。
- canonical Markdown 至少应保留标题、段落、列表、代码块、页码标记和图片引用占位。
- Loader 输出统一 `Document` 对象，至少包含 `id`、`source`、`text`、`metadata`。
- metadata 至少包含 `source_path`、`doc_type`、`page` 或等价定位信息、标题/层级信息、图片引用列表。
- Loader 不负责切分，只负责格式统一、结构抽取和引用收集。
- Splitter 当前默认使用无外部依赖的结构感知递归切分器 `RecursiveSplitter`（`recursive-structured-v2`，按页码标记/标题/段落/换行/句界优先切分，块长与重叠通过 `ingestion.chunk_size` / `chunk_overlap` 配置）。
- Chunk 必须保留稳定定位信息，例如 `source`、`chunk_index`、`start_offset`、`end_offset`。
- Transform 阶段已内置零外部依赖的规则清洗 `clean_pdf_pages`（自动识别多页 PDF 重复页眉页脚、孤立页码行与不可见控制字符并安全剥离）；基于 LLM 的 ChunkRefiner 与 OCR 继续保持可选/后续扩展。
- Image Caption 不应默认直接污染正文检索字段；应保留为 `image_captions` 或 metadata，并由配置决定是否参与检索。
- Embed 与 Upsert 应支持批处理、幂等 upsert、metadata 写入和失败回退。
- Dense 向量当前默认写入本地 JSON 版 `ChromaStore`，保留 `BaseVectorStore` 接口以便后续替换为真实 Chroma。
- Sparse 索引默认使用 BM25，持久化到 `data/db/bm25/`。
- 图片文件保存到 `data/images/{collection}/` 的能力作为 M2 扩展；MVP 只需保留图片引用 metadata。

### 6.2 检索与问答链路

- 查询链路默认假设上游 MCP Client 已完成会话上下文补全和指代消歧。
- QueryProcessor 负责关键词提取、过滤条件解析和查询结构构造。
- DenseRetriever 通过 Embedding + VectorStore 查询语义相似 Chunk。
- SparseRetriever 通过 BM25 查询关键词候选，支持零依赖中英文二元组分词与轻量疑问/助词停用词过滤（`cjk-bigram-stopwords-v3`，自动迁移旧索引），并能根据 chunk id 回查文本和 metadata。
- Fusion 使用 RRF（Reciprocal Rank Fusion）融合 Dense 与 Sparse 结果。
- MVP 默认策略为 hybrid；dense only、sparse only、hybrid + rerank 可配置预留。
- Rerank 支持三种模式：none、Cross-Encoder、LLM Rerank；可配置原 fusion 与 reranker 排名的加权 RRF，默认权重 `0.0` 保持纯 reranker 兼容行为。
- Rerank 失败、超时或未配置时，应回退到 Fusion 排名。
- M2 可选 `finance_period` 在 Fusion 后、Rerank 前重排完整候选；生效时 Rerank fallback 使用选择后的顺序。
- 阶段 I 新增可控步数 Agentic Multi-hop 检索编排（`mode=agentic`，`max_steps=2..4`）：支持离线确定性 + 可选 LLM 双模式子查询拆解（防代词追问误拆）、置信度锚定均衡多跳融合与相邻分块 `get_chunk_context` 扩窗，并严格遵守既有 `no-answer` 门控。
- 阶段 I 新增句级引证核验（`claim_verifier`）：无外部 LLM 时可基于 Top-K 证据生成离线抽取式摘要（`answer_source=extractive`），开启外部 LLM 时直接核验生成回答（`answer_source=llm`）；逐句比对语义词项与数值/实体锚点，输出 `supported/weak/unsupported` 及精确 `evidence_snippet` 定位。
- 查询结果必须包含可追溯引用，至少包括 source、chunk id、page 或等价定位信息、score。
- no-answer 判定必须配置化，至少包含 `min_score`、`min_sources`、`citation_required`。
- 当没有满足阈值的 citation 时，禁止生成确定性回答，应返回明确的 no-answer 响应和可诊断原因。

### 6.3 MCP 服务能力

- 实现符合 MCP 规范的 Server，优先使用 Python 官方 MCP SDK。
- 本地传输协议优先采用 Stdio。
- stdout 仅输出合法 MCP 消息，日志和调试信息必须输出到 stderr 或日志文件。
- 支持 JSON-RPC 2.0 协议处理和 `initialize` 阶段能力协商。
- MCP Server 已暴露完整三类只读 MCP 原语（同时服务 Stdio 与 FastAPI `/api/mcp/rpc` 协议沙盒）：
  - 5 项只读 Tools：`query_knowledge_hub(query, top_k?, collection?, source?, document_id?)`、`list_collections(include_documents?)`、`get_document_summary(document_id? | source?, collection?, max_chunks?)`、`get_chunk_context(chunk_id, window?, document_id?)`、`get_document_pages(document_id? | source?, start_page, end_page?, collection?)`。
  - 3 类只读 Resources / Templates：`citelens://collections`、`citelens://documents/{document_id}`、`citelens://documents/{document_id}/page/{page}`（缺失返回标准 `-32002`）。
  - 2 项 Prompts：`grounded_qa_with_citations`、`compare_documents`。
- MCP Tool 返回应优先包含清晰 Markdown 文本，并附带结构化 citations。
- 对支持多模态内容的 Client，可在 M2 返回图片资源链接或图片内容作为补充。

### 6.4 可插拔组件

- LLM 层通过 `BaseLLM` 和 Factory 封装，支持 Azure OpenAI、OpenAI、Ollama、DeepSeek 等 provider。
- Embedding 层通过 `BaseEmbedding` 和 Factory 封装；默认实现为 `HashEmbedding`，并已接入 `dashscope`、`volcengine`、`openai_compatible` 兼容外部 provider；Ollama/sentence-transformers 本地语义 provider 仍在 backlog。
- Splitter 层通过 `BaseSplitter` 和 Factory 封装，默认实现为 Recursive Splitter。
- VectorStore 层通过 `BaseVectorStore` 和 Factory 封装，当前默认实现为本地 JSON 版 `ChromaStore`；真实 Chroma、FAISS 等 provider 尚未接入；Qdrant REST provider 已接入。
- Reranker 层通过 `BaseReranker` 和 Factory 封装，默认提供 NoneReranker 作为回退。
- Evaluator 层通过 `BaseEvaluator` 和 Factory 封装，MVP 先支持轻量本地指标，Ragas/DeepEval 作为 optional provider。
- 所有组件应配置驱动，切换 provider 不应要求修改上层业务逻辑。

### 6.5 可观测性与 Dashboard

- MVP 应记录 Query Trace：标准阶段名为 `dense_retrieve`、`sparse_retrieve`、`fusion`、`candidate_selection`、`rerank`、`no_answer`、`answer_synthesis`；Agentic 多跳模式额外记录 `agent_plan`、`agent_search`、`agent_expand`、`claim_verify`。
- MVP 应记录 Ingestion Trace：`load`、`split`、`embed`、`upsert` 等阶段。
- 每个阶段应记录 `elapsed_ms`、`method`、输入输出数量、候选分数、错误与 fallback 信息。
- Trace 默认持久化为 JSON Lines：`logs/ingestion_trace.jsonl` 和 `logs/query_trace.jsonl`。
- 阶段 H 已实现基于 Streamlit 的本地六页 Dashboard（系统总览、数据浏览器、Ingestion 管理、Query 追踪、Ingestion 追踪、评估面板）。
- 阶段 I 专项已交付 **CiteLens Web 全栈可观测工作台**（FastAPI 可选 `web` extra + Vue 3 / TypeScript / Pinia / `pdfjs-dist`）：覆盖溯源问答与 PDF 物理页标黄联动（含单跳/Agentic 多跳流式时间线与句级核验透视）、检索耗时瀑布与排名矩阵、文档管理、多存储对账恢复、MCP 三原语协议沙盒、内存级调参与帕累托权衡散点图，并支持 `AGENT_MINI_DEMO_READONLY=true` 公网只读演示保护。
- Dashboard 应基于 Trace 中的 `method` 和 `provider` 字段动态渲染，避免组件切换后需要改 UI。

### 6.6 评估体系

- MVP 支持基于 golden test set 的轻量检索质量评估。
- 评估集格式应包含 query、expected_chunk_ids、expected_sources、expected_answerable 等字段。
- MVP 指标优先实现 hit@k、MRR、citation coverage、no-answer accuracy。
- 阶段 H 已将 Ragas/DeepEval 作为 optional extras 接入；Ragas response relevancy 使用显式 OpenAI-compatible embedding 配置；未安装或配置不足时保留轻量结果并结构化降级。
- 支持 CompositeEvaluator 并行执行多个 evaluator 并汇总结果。
- 应提供 `scripts/evaluate.py` 或等价入口运行离线评估。
- 应提供 E2E recall 回归测试，防止检索质量退化。
- 阶段 H 支持通过显式 CLI 受控获取 FinanceBench、MMLongBench-Doc、olmOCR-Bench 小样本；只允许固定官方 HTTPS 来源和重定向主机，要求容量上限、PDF 签名、原子落盘、SHA256 来源清单，并将第三方数据留在被 Git 忽略的 `data/benchmarks/`。
- 公开问答可转换为现有 retrieval golden；视觉候选必须人工补充并复核 `concept_groups`，不得从答案自动编造视觉标签；olmOCR 原生评分器仍属后续工作。
- 阶段 H 支持默认关闭、按 collection 白名单启用的确定性查询扩展 profile；`finance` profile 仅从原问题补充财务同义词，并在 Dense/Sparse 通道内先融合多问句候选，再使用扩展问句精排。未命中白名单的集合保持原单问句路径。
- BM25 必须先应用 metadata/collection 过滤，再计算该范围内的统计量、相关性分数和 Top-K，禁止先截断全局结果再过滤。
- 跨页 chunk 必须在兼容的 `page` 外记录全部覆盖页 `pages`；页码评测在提供预期来源时必须同时匹配来源，并兼容从旧索引正文页标记恢复覆盖页。

### 6.7 命令行入口

- `scripts/ingest.py`：当前支持摄取单个 PDF 文件到指定 collection；目录批量摄取后续扩展。
- `scripts/query.py`：当前执行本地查询并输出结果、scores、citations 与 no-answer 状态；verbose 中间过程后续扩展。
- `scripts/evaluate.py`：运行评估集并输出指标。
- `scripts/prepare_public_benchmark.py`：列出、受控下载或离线转换允许的公开 PDF 基准；下载必须显式指定 PDF 数量和总容量上限。
- `scripts/start_dashboard.py`：M2 启动 Streamlit Dashboard。
- `scripts/start_web_api.py` / `scripts/run_web.ps1`：阶段 I 启动 FastAPI + Vue 3 CiteLens Web 工作台（支持 `-Mode dev|prod`、`-DemoReadOnly`、`-SeedDemo`）。
- `scripts/seed_demo_docs.py`：生成多页演示 PDF 与离线评估集 `data/golden/web_demo.jsonl`。
- `scripts/verify.ps1`：统一运行 lint、test、build、e2e 或对应 Python 验证命令。

## 7. 非功能需求

- 性能：摄取链路支持批处理；Rerank 仅对 Top-M 候选执行，避免成本和耗时失控；显式 Finance 查询扩展最多增加一条 Dense/Sparse 查询。
- 可靠性：关键步骤失败应有明确错误信息；可选增强失败不应阻塞主链路；Rerank 应支持 fallback。
- 幂等性：重复摄取相同文件时应基于 hash 跳过或幂等更新，避免重复索引。
- 一致性：当前已记录 SQLite 摄取历史；涉及 ChromaStore、BM25、SQLite、图片文件的 manifest 与 reconcile 能力进入 M1。
- 可追溯性：每个查询结果必须能追溯到原文档、chunk 和页码或等价定位信息。
- 可维护性：核心模块边界清晰，抽象接口与具体 provider 分离。
- 可测试性：抽象层应有契约测试；核心链路应有 unit、integration、e2e 测试。
- 本地优先：默认无需 Docker、外部数据库或复杂云资源即可运行 MVP。
- 安全性：API Key 不应写入代码；配置和 `.env` 示例应区分真实密钥与占位值。
- 兼容性：MCP Stdio 模式下 stdout 不得混入普通日志，避免破坏协议通信。

## 8. 技术约束

- 语言：Python。
- 包管理：当前采用 `pip + pyproject.toml`，开发依赖通过 `.[dev]` 安装。
- MCP：优先使用 Python 官方 `mcp` SDK。
- PDF 解析：MVP 默认 MarkItDown；M1 增加 fallback。
- 文本切分：当前默认无外部依赖 `RecursiveSplitter`；LangChain splitter 后续可替换。
- 向量存储：当前默认本地 JSON 版 `ChromaStore`，持久化目录为 `data/db/chroma/`；真实 Chroma 后续接入。
- 稀疏检索：默认 BM25，索引持久化目录建议为 `data/db/bm25/`。
- 轻量持久化：默认 SQLite，用于摄取历史、索引 manifest、图片索引映射等。
- Dashboard：M2 默认 Streamlit。
- 评估：MVP 使用轻量指标；M2 支持 Ragas、DeepEval、自定义 evaluator。
- 配置：建议使用 `config/settings.yaml`，并支持环境变量覆盖敏感字段。
- 测试：pytest 为默认测试框架，可结合 ruff、mypy、coverage 和 e2e 测试。

## 9. 接口与数据模型

### 9.1 核心数据对象

- `Document`：Loader 输出的规范化文档对象。
  - 字段：`id`、`source`、`text`、`metadata`、`collection`、`content_hash`、`parser_version`、`created_at`
- `Chunk`：Splitter 输出的检索单元。
  - 字段：`id`、`document_id`、`chunk_index`、`text`、`metadata`、`start_offset`、`end_offset`、`chunker_version`
- `ChunkRecord`：用于写入向量库和稀疏索引的记录。
  - 字段：`chunk_id`、`text`、`embedding`、`embedding_model`、`embedding_dim`、`sparse_terms`、`metadata`
- `RetrievalResult`：检索候选结果。
  - 字段：`chunk_id`、`text`、`metadata`、`dense_score`、`sparse_score`、`fusion_score`、`rerank_score`
- `Citation`：返回给 MCP Client 的引用信息。
  - 字段：`source`、`chunk_id`、`page`、`score`、`snippet`
- `TraceContext`：一次 ingestion 或 query 的全链路追踪上下文。
  - 字段：`trace_id`、`trace_type`、`started_at`、`finished_at`、`stages`
- `IndexManifest`：一次摄取产生的跨存储清单。
  - 字段：`document_id`、`collection`、`source_path`、`content_hash`、`chunk_ids`、`vector_store_ids`、`bm25_doc_ids`、`image_ids`、`created_at`

### 9.2 MCP Tool 契约

`query_knowledge_hub` 输入：

```json
{
  "query": "如何配置 Azure OpenAI？",
  "top_k": 5,
  "collection": "default"
}
```

输出应包含：

- Markdown 答案或检索摘要。
- 结构化 citations。
- no-answer 判定信息。
- 可选 trace id。
- M2 可选图片或资源引用。

### 9.3 配置结构

建议配置文件为 `config/settings.yaml`，至少包含：

- `llm`
- `providers`：当前支持 `embedding=hash`、`vector_store=local_chroma`、`sparse_store=bm25`。
- `embedding`
- `vector_store`
- `retrieval`
  - `query_expansion_profile`：`none|finance`，默认 `none`。
  - `query_expansion_collections`：允许启用 profile 的 collection 列表或逗号分隔字符串，默认空字符串。
  - `candidate_selection_profile`：`none|finance_period`，默认 `none`。
  - `candidate_selection_collections`：候选选择的显式 collection 白名单，默认空字符串；未指定 collection 或未命中白名单时关闭。
- `no_answer`
- `reranker`
- `evaluation`
- `observability`
- `dashboard`

## 10. 配置与环境变量

| 名称 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `OPENAI_API_KEY` | 否 | 无 | 使用 OpenAI LLM 或 Embedding 时需要 |
| `AZURE_OPENAI_API_KEY` | 否 | 无 | 使用 Azure OpenAI 时需要 |
| `AZURE_OPENAI_ENDPOINT` | 否 | 无 | Azure OpenAI endpoint |
| `DEEPSEEK_API_KEY` | 否 | 无 | 使用 DeepSeek provider 时需要 |
| `OLLAMA_BASE_URL` | 否 | `http://localhost:11434` | 使用 Ollama 本地模型时需要 |
| `AGENT_MINI_SETTINGS` | 否 | `config/settings.yaml` | 配置文件路径 |
| `AGENT_MINI_DATA_DIR` | 否 | `data` | 本地数据目录 |
| `AGENT_MINI_LOG_DIR` | 否 | `logs` | 日志和 trace 目录 |
| `AGENT_MINI_PDF_PARSER` | 否 | `markitdown` | PDF 解析器：`markitdown`、`pymupdf` 或实验性 `hybrid` |
| `AGENT_MINI_EMBEDDING_PROVIDER` | 否 | `hash` | 支持 `hash`、`dashscope`、`volcengine`、`openai_compatible` |
| `AGENT_MINI_VECTOR_STORE_PROVIDER` | 否 | `local_chroma` | 支持 `local_chroma`、`qdrant` |
| `AGENT_MINI_SPARSE_STORE_PROVIDER` | 否 | `bm25` | 支持 `bm25` |
| `AGENT_MINI_DEMO_READONLY` | 否 | `false` | 开启 Web 工作台公网只读演示模式（写操作统一返回结构化 `403`） |

## 11. 验收与验证要求

- 能初始化 Python 包结构并通过导入测试。
- 能运行 `scripts/verify.ps1`，并根据项目配置执行 ruff、pytest、build、e2e 或明确跳过。
- 能摄取样例 PDF 并写入当前本地 JSON 版 `ChromaStore`、BM25、SQLite 摄取历史。
- 能通过 `scripts/query.py` 查询样例知识库并返回 Top-K chunks。
- 能通过 MCP Client 模拟 `initialize`、`tools/list`、`tools/call`。
- MCP server 子进程测试必须证明 stdout 只包含合法 JSON-RPC 消息，日志只能进入 stderr 或日志文件。
- `query_knowledge_hub` 返回内容必须包含 citations 或明确 no-answer。
- 能生成 Query Trace 与 Ingestion Trace。
- 能运行 golden test set 轻量评估并输出 hit@k、MRR、citation coverage、no-answer accuracy。
- 阶段 H 的 Dashboard、Ragas/DeepEval 与 Image Caption 已进入必验项，并由聚焦测试和跨模块离线 E2E 覆盖。

## 12. 项目阶段

- 阶段 A：工程骨架与测试基座。
- 阶段 B：Libs 可插拔层。
- 阶段 C：Ingestion Pipeline MVP。
- 阶段 D：Retrieval MVP。
- 阶段 E：MCP Server 层与 Tools。
- 阶段 F：端到端 MVP 验收。
- 阶段 G：M1 稳定性强化。
- 阶段 H：Dashboard 与高级评估扩展，已完成。
- 阶段 I（专项已交付）：CiteLens Web 全栈工作台、完整只读 MCP 三原语、可控 Agentic Multi-hop 检索与句级引证核验已完成；多格式摄取与多租户云端部署继续保留在后续规划中。

## 13. 风险与待确认事项

- 包管理当前已采用 `pip + pyproject.toml`；是否引入锁文件或切换 `uv` 后续再确认。
- MarkItDown 对复杂 PDF、表格、扫描件和图片抽取的效果需要样例验证。
- 当前 `ChromaStore` 为 JSON 持久化实现，真实 Chroma provider 仍待后续设计；跨存储失败的进程内补偿已完成，持久化 WAL 与 forced-process-exit recovery 已完成并有回归覆盖。
- 项目不进行商业发布，PyMuPDF 的商业许可证不是当前风险；仅当未来转为商业分发时复核适用许可。
- Rerank 模型的默认选择、成本、延迟和本地可用性需要确认。
- Image Caption 数据链路、真实 PDF 内存图片抽取和九图工程基线已完成，默认仍关闭检索增强；fixture 基线不能替代真实业务图表质量验收。
- MCP 协议版本应跟踪当前稳定版本，并在实现时确认 SDK API。
- Dashboard 已作为本地单用户 M2 能力交付；认证、远程部署、多租户和并发治理仍属于阶段 I/生产化议题。
- 评估指标阈值需要基于实际 golden test set 再确定。


## 13.1 M2 财务期间候选选择（2026-09-06）

`finance_period` 只在请求显式命中 `candidate_selection_collections` 时生效。查询恰好一个年份且候选 `source`/`source_path` 有该年份时，先按年份匹配分组，再按 `0.25/(60+fusion_rank)+0.75/(60+sparse_rank)` 排序；所有候选均保留。无年份、多年份或无来源匹配时原样回退。启用 profile 的检索池至少 15，`top_m=8`、`candidate_multiplier=3` 和 no-answer 阈值不变。

Query Trace 新增 `candidate_selection`，记录 `profile/applied/reason/query_year/input_count/matched_count/minimum_pool`，以及每个候选的 `chunk_id/fusion_rank/sparse_rank/selected_rank/year_match`。

固定快照前 15 条、最终 Top-3 的 10 条正例实测：selector evidence recall/page hit/MRR 为 `0.6025238143100345/0.6/1.0`，两条 PPNE page rank 为 `2/3`；联合缓存 MMARCO 后为 `0.4732342684507923/0.3/0.95`，PPNE 为 `3/null`（未进 Top-3），平均/P95 为 `778.9317100017797/942.543699988164 ms`。正负分数不可分，联合上线门失败，因此保持本机配置不变、profile 关闭。将 `candidate_selection_profile: none` 即可回滚，无需重建索引。

复现入口为 `evaluate_finance_rerankers.py evaluate --candidate-selection-profile finance_period --candidate-pool 15 --rank-constant 60 --top-k 3`；必须设置 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`。固定输入、完整双组命令和上线验收命令见 [财务校准记录](FINANCE_RERANKER_CALIBRATION.md#2026-09-06-财务期间候选选择m2)。小样本和文件名年份不等于财务期间仍有风险，下一步评估财务/表格 reranker。完整验证通过 Ruff、560 tests、sdist/wheel build、4 E2E。

## 14. 阶段 G 存储一致性完成项

阶段 G 已完成 rebuild、重复 source-version manifest 检测、repair 和进程内补偿。rebuild-by-source 只重建已有 manifest 的 source，不会隐式执行首次摄取；无 manifest 返回 not_indexed，source 缺失返回 source_missing，两种状态均为零存储变更。reconcile --repair 按文档逐个执行 best-effort 修复，漂移仍存在或修复未完成时返回非零；补偿精确删除新 ID 并恢复旧向量、BM25、SQLite history 和 manifest 快照，trace 不在回滚边界。

既有 query/MCP 合同和默认离线验证保持不变。真实 Qdrant、阿里 embedding 与 LLM 环境下的主动漂移、repair、二次检索和 cleanup 已通过 opt-in 验证。持久化 WAL 和 forced-process-exit recovery 已作为 M1 稳定性能力完成。

## 15. 阶段 H / M2 External-provider hardening

默认运行使用本地 `HashEmbedding`，`providers.vision=none`、`vision.enabled=false`，因此 ingest/query/MCP/Dashboard 和 `scripts/verify.ps1` 均不联网。火山方舟的 Embedding 与 Vision 都通过 `volcengine`、`openai_compatible`、`openai-compatible` 的 OpenAI-compatible alias 接入。模板配置须从 `config/settings.volcengine.example.yaml` 和 `.env.volcengine.example` 复制到受忽略的本地 `config/*.local.yaml` / `.env` 文件：YAML 可配置 `providers.embedding/embedding_dimension/vector_store/sparse_store/vision`、`embedding.base_url/model/batch_size/timeout/max_retries/retry_backoff_seconds`、`vision.enabled/base_url/model/timeout/max_images_per_pdf/min_width/min_height/max_image_bytes`、`image_captions.include_in_retrieval/max_chars_per_caption` 和可选 `qdrant.url/collection/vector_size/distance/timeout`；环境覆盖可使用 `AGENT_MINI_EMBEDDING_PROVIDER`、`EMBED_MODEL_TYPE/NAME/BASE_URL/API_KEY/BATCH_SIZE/TIMEOUT/MAX_RETRIES/RETRY_BACKOFF_SECONDS`、`EMBEDDING_DIMENSION`、`AGENT_MINI_VECTOR_STORE_PROVIDER`、`QDRANT_URL/API_KEY/COLLECTION/VECTOR_SIZE/DISTANCE/TIMEOUT`、`AGENT_MINI_ENABLE_VISION`、`AGENT_MINI_VISION_PROVIDER`、`VISION_BASE_URL/MODEL_ID/API_KEY/TIMEOUT/MAX_IMAGES_PER_PDF/MIN_WIDTH/MIN_HEIGHT/MAX_IMAGE_BYTES` 与 caption 开关/长度环境变量。

YAML 中禁止 `embedding.api_key`、`vision.api_key`、`llm.api_key`、`qdrant.api_key` 四类键；外部 `.env` 只加载 allowlist，远程 URL 必须为 HTTPS（loopback HTTP 例外），且不得包含凭据或 fragment。安全诊断和错误输出必须脱敏密钥、URL query、响应体及 provider 原始异常。embedding 实际维度、`providers.embedding_dimension` 与 Qdrant `vector_size` 必须完全匹配；更换模型、endpoint 或维度后必须重新摄取/重建 collection 索引并重新校准阈值。

OpenAI-compatible Embedding 每批请求默认 `max_retries=2`、`retry_backoff_seconds=1.0`，仅对 timeout、连接异常、HTTP 408/429/5xx 执行有界指数退避；永久性 4xx、URL/响应/数量/维度校验错误不得重试。Embedding 重试不得改变 Vision、LLM、Qdrant 的请求语义，最终失败继续交由既有摄取事务执行回滚。

视觉只在内存中提取图片，默认每 PDF 20 个图片引用、最小 64×64 px、单图最大 4 MiB、请求超时 60 秒；SHA256 去重请求但保留页引用。失败只记录安全原因并保留文本摄取。caption 可进入独立 `index_text`，并经 citation、MCP、Dashboard 和 Trace 返回。live 验收必须先运行安全诊断，再由用户显式运行 `scripts/verify_volcengine_services.ps1 -Settings <local.yaml> -EnvFile <local.env>`；缺凭据/关闭服务是 `SKIP`，显式不完整或调用失败是 `FAIL`。离线 fake-provider 测试不构成 live 成功。视觉工程基线由 `scripts/verify_vision_caption_baseline.py` 显式运行：默认使用内置九图，也可通过严格 JSONL 加载业务用例；单次运行可覆盖模型、UTF-8 Prompt 文件和安全变体标签，用于分次执行 A/B。输出仅含请求成功率、确定性概念覆盖、整例通过率、延迟、标准 token usage 和安全变体元数据，不输出 Prompt、caption 或 provider 正文，也不进入默认验证。OCR、真实业务 golden 数据采集、视觉重试/批量并发/缓存、Secret Manager、出站网络策略及部署/多租户仍延期。

## 16. 阶段 I 专项：CiteLens Web 工作台、Agentic Multi-hop 与句级引证核验（2026-12）

- Web 适配层（`src/agent_mini/web_api/`）作为 `[project.optional-dependencies] web` 提供，核心运行时保持 `dependencies = []`；支持 `AGENT_MINI_DEMO_READONLY=true` 只读演示模式、GZip 压缩、文件指纹读缓存与 SPA 静态托管。
- `POST /api/query/stream` 在保持既有 `mode=standard, verify_claims=false` 事件契约兼容的前提下，支持 `mode=agentic`、`max_steps=2..4` 与 `verify_claims=true`，实时流式输出 `agent_step`（规划、多跳子检索、相邻分块扩窗、句级核验）与 `verification` 报告。
- `POST /api/evaluation/run` 支持内存级临时覆盖 `dense_weight`、`sparse_weight`、`min_score`、`candidate_multiplier`、`reranker_provider`（`none|cross_encoder`）、`retrieval_mode`（`standard|agentic`）与 `agentic_max_steps`，并输出 `claim_grounded_rate` 及预热/纯评测拆分耗时，支撑前端帕累托前沿散点图与 A/B 对比。
- 离线默认模式在 `verify_claims=true` 时生成显式标注为 `answer_source=extractive` 的抽取式证据摘要并执行句级核验；开启外部 LLM 时自动切换为 LLM 规划/生成与真实幻觉拦截核验。
- 新增 14 题跨文档/跨页多跳专项基准 `data/golden/cn_multihop_benchmark.jsonl` 与原有 67 题中文技术基准 `data/golden/cn_tech_benchmark.jsonl` 共同用于单跳 vs Agentic 多跳离线对照验证。
