# 验收标准

本文档定义项目各阶段完成时必须满足的验收条件。当前项目已完成阶段 A-H，并交付阶段 I 专项（CiteLens Web 全栈工作台、完整只读 MCP 三原语、Agentic Multi-hop 检索、句级引证核验与帕累托 A/B 对比）；多格式摄取与多租户云端部署尚未启动。

## 1. 当前验收状态

- 当前阶段：阶段 A-H 已完成；阶段 I 专项（CiteLens Web 工作台 + Agentic Multi-hop + 句级核验）已交付。
- 最近完成：可控步数 Agentic Multi-hop 检索编排、离线/LLM 双模式句级引证核验、前端流式时间线与核验透视联动、14 题跨文档多跳基准及 4 组帕累托 A/B 实测。
- 最新验证命令：
  - 后端：`powershell -ExecutionPolicy Bypass -File scripts/verify.ps1`
  - 前端：`npm --prefix frontend run typecheck`、`npm --prefix frontend test`、`npm --prefix frontend run build`
- 最新验证结果：2026-12-27，Python 3.11.7 下 `scripts/verify.ps1` 通过 Ruff check/format（192 files）、**610 tests**、非隔离 sdist/wheel build 和 4 E2E（exit 0）；前端通过 `vue-tsc`、**13 测试套件 / 59 项 Vitest** 与 Vite 生产构建。
- 当前验证注意：请确保使用项目 `.venv`（Python 3.11.7）运行验证。

## 2. 总体验收

- [x] 需求已记录在 `docs/SPEC.md`。
- [x] 暂不实现但值得保留的优化项已记录在 `docs/OPTIMIZATION_BACKLOG.md`。
- [x] 实施步骤已记录或更新在 `docs/IMPLEMENTATION_PLAN.md`。
- [x] 可运行一键验证脚本 `scripts/verify.ps1`。
- [x] 暂未配置的验证项会输出 `SKIP`，不造成误失败。
- [x] MCP Server 层完成后，最终 MVP 交付说明需包含变更摘要、验证结果和已知风险。

## 3. 阶段 A 验收：工程骨架与测试基座

- [x] Python 工程结构可导入，包含 `src/agent_mini/` 与 `tests/`。
- [x] `pyproject.toml` 配置 pytest、ruff、build 和 Python 版本要求。
- [x] `Settings` 可加载默认值、`config/settings.yaml` 和环境变量覆盖。
- [x] `scripts/verify.ps1` 优先使用项目 `.venv`，并覆盖 lint/test/build/e2e。
- [x] 基础配置和导入测试通过。

## 4. 阶段 B 验收：可插拔接口层

- [x] 核心数据类型存在：`Document`、`Chunk`、`ChunkRecord`、`RetrievalResult`、`Citation`、`TraceContext`、`IndexManifest`。
- [x] 抽象接口存在：`BaseLLM`、`BaseEmbedding`、`BaseSplitter`、`BaseVectorStore`、`BaseReranker`、`BaseEvaluator`。
- [x] 默认壳子/实现存在：`RecursiveSplitter`、`ChromaStore`、`NoneReranker`、`LightweightEvaluator`。
- [x] 抽象层和默认实现有契约测试。

## 5. 阶段 C 验收：Ingestion Pipeline MVP

- [x] PDF Loader 可将 PDF 转换为 canonical Markdown，默认 MarkItDown first。
- [x] 默认 PDF Loader 使用 MarkItDown first、PyMuPDF fallback；全部 parser 缺依赖或失败时给出明确错误。
- [x] 支持 SHA256 文件完整性检查。
- [x] SQLite 摄取历史可记录 processing/success/failed，并支持重复文件跳过。
- [x] Markdown chunking 保留 `source`、`page`、`chunk_index`、`start_offset`、`end_offset` metadata。
- [x] Embedding 批处理可生成 `ChunkRecord`。
- [x] Dense 索引可写入当前本地 JSON 版 `ChromaStore`。
- [x] Sparse 索引可写入并持久化 BM25。
- [x] Ingestion Trace JSONL 记录 `load`、`split`、`embed`、`vector_upsert`、`bm25_upsert` 等阶段。
- [x] `scripts/ingest.py` 可通过 CLI 加载，并通过 provider 工厂创建摄取管线。

## 6. 阶段 D 验收：Retrieval MVP

- [x] `DenseRetriever` 可通过 Embedding + VectorStore 返回候选 chunks。
- [x] `SparseRetriever` 可通过 BM25 返回关键词候选 chunks。
- [x] RRF Fusion 可融合 dense/sparse 排名。
- [x] no-answer 阈值支持 Dense `min_score`、可选 `min_rerank_score`、`min_sources`、`citation_required`；没有 rerank score 的默认/RRF fallback 不应用模型专属阈值。
- [x] 查询结果包含 `RetrievalResult`、scores 和 citations。
- [x] citations 能回溯到 source、chunk id、page 或等价定位。
- [x] `scripts/query.py` 可输出检索结果、citations 和 no-answer 状态。
- [x] Query Trace JSONL 记录 `dense_retrieve`、`sparse_retrieve`、`fusion`、`no_answer` 等阶段。
- [x] `scripts/evaluate.py` 可读取 golden JSONL 并输出轻量指标。
- [x] 轻量评估指标包含 hit、MRR、no-answer correctness、source coverage。
- [x] 已提供最小 golden JSONL 文件：`data/golden/minimal.jsonl`。

## 7. Provider 工厂层验收

- [x] `create_embedding(settings)` 可创建默认 `HashEmbedding`。
- [x] `create_vector_store(settings)` 可创建当前本地 JSON 版 `ChromaStore`。
- [x] `create_bm25(settings)` 可创建 `BM25Indexer`。
- [x] `create_ingestion_pipeline(settings)` 统一创建摄取管线。
- [x] `create_retrieval_pipeline(settings)` 统一创建查询管线。
- [x] 未知 provider 会抛出清晰 `ProviderConfigError`。
- [x] 当前已支持的 provider 名称：`hash`、`local_chroma`、`bm25`。
- [x] Qdrant、DashScope/OpenAI-compatible embedding、DeepSeek/OpenAI-compatible LLM adapter 已实现；真实服务连通性通过 `scripts/verify_real_services.py` 单独验收。
- [x] DashScope/OpenAI-compatible embedding + Qdrant 的 ingest/query/citations/trace/cleanup 链路已沉淀为 `scripts/verify_real_ingest_query.py` opt-in 验证；不进入默认 `scripts/verify.ps1`。
- [x] 查询管线支持默认关闭的可选 LLM answer synthesis；开启后仅在 no-answer 未触发时基于检索 chunks 生成 `answer`。
- [ ] 真实 Chroma、Ollama、FAISS 尚未实现，进入后续阶段后另行验收；Ragas/DeepEval optional adapter 已在阶段 H 完成。

## 8. 阶段 E 验收：MCP Server 层与 Tools

- [x] Server 支持 `initialize`、`tools/list`、`tools/call` 的最小调用路径。
- [x] stdout 只包含合法 MCP/JSON-RPC 消息。
- [x] 普通日志、调试信息和错误堆栈只输出到 stderr 或日志文件。
- [x] 实现 `query_knowledge_hub(query, top_k?, collection?)`。
- [x] Tool 返回 Markdown + structured citations 或明确 no-answer。
- [x] Tool 错误返回遵循 MCP/JSON-RPC 错误结构，不污染 stdout。
- [x] 添加 MCP 子进程协议测试。
- [x] 运行完整 `scripts/verify.ps1`，确认阶段 E 新增测试在项目 `.venv` 下通过。

## 9. 阶段 F 验收：端到端 MVP

- [x] 准备可提交的样例 PDF 或测试 fixture。
- [x] 完成 ingest -> query -> MCP tool -> evaluate 端到端流程。
- [x] `scripts/verify.ps1` 覆盖或调用最小 e2e 验证；未配置时不再只依赖 npm/package.json 判断。
- [x] README 快速开始覆盖安装、摄取、查询、评估和 MCP 启动。

## 10. 阶段 G 验收：M1 稳定性强化

- [x] 默认 PDF parser chain 为 MarkItDown first、PyMuPDF fallback，覆盖依赖缺失、转换失败和质量拒绝后的继续尝试。
- [x] PDF 文本质量报告记录非空白字符、字母数字字符、控制字符比例、`acceptable` 和拒绝原因。
- [x] PDF metadata 保留所选 `parser`、`page_count`、`fallback_used`、`parser_attempts` 和 `pdf_quality`。
- [x] Ingestion trace 的 `load` 阶段保留 `parser`、`fallback_used` 和 `pdf_quality`。
- [x] 真实两页 PDF fallback 冒烟脚本通过：`parser='pymupdf' pages=2 fallback=True quality=True`；该验证为 opt-in，不进入默认 `scripts/verify.ps1`。
- [x] 扫描件没有可用文本时会给出 OCR 可能必需的明确错误；当前未实现 OCR。

- [x] `AGENT_MINI_ENABLE_LLM_ANSWER` 默认关闭，避免影响本地 deterministic MVP。
- [x] 开启后 `create_retrieval_pipeline(settings)` 注入 LLM provider。
- [x] no-answer 触发时不会调用 LLM。
- [x] LLM 生成失败或返回空文本时回退到检索结果。
- [x] Query Trace 可记录 `answer_synthesis` 阶段。
- [x] MCP Markdown 在存在 `answer` 时优先展示生成答案，同时保留 structured citations。
- [x] 成功摄取后可写入 `IndexManifest`，记录 document、collection、source、content hash、chunk/vector/BM25 ids。
- [x] `DocumentManager.delete_by_source()` 可基于 manifest 删除 vector store、BM25、SQLite history 和 manifest。
- [x] `DocumentManager.reconcile()` 可只读报告 manifest 中缺失的 vector/BM25 ids。
- [x] `scripts/manage_documents.py` 提供 `reconcile` 和 `delete-by-source` CLI，输出稳定 JSON。
- [x] MCP handler 覆盖 malformed JSON、非对象消息、未知 method/tool、非法 params/arguments 和缺失 query。
- [x] MCP 内部异常返回稳定 `-32603`，异常细节仅写 stderr，stdout 保持逐行合法 JSON-RPC。
- [x] MCP 子进程测试同时覆盖成功调用与 `-32700`、`-32601`、`-32602` 错误路径。

## 10.1 阶段 H 验收：精排治理与 Provider

- [x] 默认 `NoneReranker` 保持原 RRF 排序且不调用真实 LLM。
- [x] LLM provider 仅对融合候选 Top-M 精排，并在最终 Top-K 截断前生效。
- [x] 模型返回的 `ranked_chunk_ids` 必须完整、无重复且与候选集合一致。
- [x] 重排调用失败时自动回退 RRF；Query Trace 记录输入数、排名或错误和回退标记。
- [x] `reranker.fusion_rank_weight` 支持 `[0,1]`，默认 `0.0` 保持原纯重排行为；Trace 记录 fusion/rerank/final 三类排名及两侧权重。
- [x] 提供独立 `verify_real_reranker.py`，不纳入默认离线验证。
- [x] LLM 精排使用独立超时配置；连续失败达到阈值后，冷却窗口内直接回退 RRF。
- [x] `cross_encoder` provider 延迟加载可选 `sentence-transformers` 模型，未安装依赖或加载失败时回退 RRF。
- [x] 默认模型采用约 471 MB 的多语言 `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`；真实 18 用例 baseline 的正例 Hit@3/MRR/source coverage 为 `0.7778/0.7778/0.9333`，独立 no-answer accuracy 为 `1.0`。
- [x] 当前阿里云百炼 `qwen3.7-text-embedding` 经失败用例根因修复后，完整 18 用例 Hit@3/MRR/正例 source coverage 为 `0.8333/0.7963/1.0`，15 个正例全部命中且无 fallback；该结果与历史 DashScope 基线分别保留，不横向替代。
- [x] 真实英文表格与中文图片目标用例均由融合第 6 位提升到重排第 1 位；`--case-index` CLI 过滤已回归覆盖。
- [x] 首次 Cross-Encoder 查询在 `warming_up` 时立即回退 RRF，不增加失败计数、不打开熔断；Query Trace 记录 `reason=warming_up` 与 `warmup_state=warming`。
- [x] 提供 `scripts/warm_reranker.py` 显式预热命令；缓存 MMARCO 模型的真实冒烟返回 `state=ready`，命令不创建 Qdrant、Embedding 或 LLM 客户端。

## 10.2 阶段 H 验收：Image Caption

- [x] 定义结构化 `ImageCaption`，覆盖 image id、page、source ref、caption、provider 和 confidence。
- [x] `PdfLoader` 支持可注入 extractor；默认不调用视觉模型或网络服务，失败通过稳定的 `PdfLoaderError` 边界返回。
- [x] 图片说明按页传播到 chunks，canonical Document/Chunk 正文保持不变。
- [x] 检索增强默认关闭，可通过 YAML 或环境变量启用并限制单条 caption 长度。
- [x] Dense 与 BM25 使用独立 `index_text`；查询结果继续返回原始 chunk 正文。
- [x] Chroma、BM25、Qdrant 可持久化 `index_text`，并兼容没有该字段的旧记录。
- [x] Ingestion Trace 记录 caption 启用状态、说明数量和增强 chunk 数量。
- [x] Citation structured payload 和 MCP Markdown 在存在图片说明时返回对应信息；无说明时保持旧 payload 兼容。
- 延期边界：真实视觉模型、PDF 图片抽取、OCR 和 caption 质量基线属于外部 provider/后续优化，不作为阶段 H 默认依赖。

## 10.3 阶段 H 验收：可选生成质量评估

- [x] 定义独立于轻量检索指标的 `BaseQualityEvaluator` 与不可变输入契约。
- [x] Ragas 0.4 adapter 使用 collections API 的 faithfulness、response relevancy 和 context utilization；response relevancy 显式复用项目 OpenAI-compatible embedding 配置。
- [x] DeepEval 4 adapter 使用 faithfulness、answer relevancy 和 contextual relevancy，并复用项目 OpenAI-compatible LLM 边界。
- [x] `quality-ragas` 与 `quality-deepeval` 是独立、版本有界的 optional extras。
- [x] 默认 `scripts/evaluate.py` 输出合同不变，不导入可选 provider、不调用网络。
- [x] `--quality-provider` 为显式 opt-in；依赖或配置不可用时保留轻量结果并返回结构化 `skip`。
- [x] 单 case 质量失败不会中断后续 cases；汇总状态覆盖 `ok`、`skip`、`partial_error` 和 `error`。
- [x] 离线测试使用 fake provider；已安装的 Ragas 0.4.x 与 DeepEval 4.x 均完成无网络构造冒烟。
- 延期边界：真实 judge 调用、成本/延迟基线和跨 provider 校准仍为 opt-in 后续验证。
- 延期边界：golden 增加参考答案之前，不启用 context precision/recall 等 reference-dependent 指标。

## 10.4 阶段 H 验收：本地 Streamlit Dashboard

- [x] `dashboard` optional extra 独立声明；默认包导入、测试和 build 不依赖 Streamlit。
- [x] 六页固定导航覆盖系统总览、数据浏览器、Ingestion 管理、Query/Ingestion Trace 和评估面板。
- [x] 页面只调用 `DashboardService` 与容错 trace reader，不通过 subprocess 复用 CLI。
- [x] 总览和文档浏览复用 manifest、vector、BM25 与 DocumentManager，一致性缺口可见。
- [x] PDF 上传限制在 `data_dir/uploads/<collection>`，拒绝路径穿越、非法 collection、非 PDF 和空内容，并使用同目录临时文件原子替换。
- [x] 摄取、查询、删除、rebuild、reconcile/repair 和 WAL recovery 均返回结构化结果；provider 原始错误不回显。
- [x] 删除、repair、recover 具有 UI 与 service 双重确认门；外部质量 provider 另有成本/网络确认。
- [x] trace 单行损坏不会阻断其他记录，并只报告行号而不回显原始内容。
- [x] launcher 在参数解析后才探测 Streamlit；`verify_dashboard.py` 可离线 PASS 或明确 SKIP。
- 延期边界：Dashboard 保持本地单用户，不含认证、远程部署、多租户或并发写入治理。

## 10.5 阶段 H 跨模块与构建收口验收

- [x] 本地 HashEmbedding 配置保持 `no_answer.min_score=0.2`，历史 DashScope 示例使用 `0.53`；当前 qwen3.7 使用 Dense `0.45` 与 MMARCO rerank `-3.0` 双门，answerability accuracy 为 `1.0`（15/15 正例保留、3/3 难负例拒答），并注明模型/语料适用边界。
- [x] bootstrap 安装 `setuptools`/`wheel`；统一验证使用 `python -m build --no-isolation`，不会隐式修改环境。
- [x] 跨模块离线 E2E 证明 Dashboard 摄取可传播页绑定 caption，caption-only 查询可命中且返回原始正文、结构化 caption citation、轻量与质量指标以及有效 query/ingestion trace。
- [x] 阶段 H 聚焦命令：`python -m pytest tests/test_image_captions.py tests/test_quality_evaluators.py tests/test_quality_evaluation.py tests/test_dashboard_trace_reader.py tests/test_dashboard_services.py tests/test_dashboard_pages.py tests/test_verify_dashboard.py tests/e2e/test_phase_h_flow.py -v`。
- [x] 全量命令：`powershell -ExecutionPolicy Bypass -File scripts/verify.ps1`。

## 11. 当前已知限制

- 当前 `ChromaStore` 是本地 JSON 持久化实现，保留 ChromaStore 接口名；不是真实 `chromadb` 依赖。
- 当前默认 embedding 是 `HashEmbedding`，用于本地 deterministic MVP 和测试；不代表真实语义检索质量。
- 当前 Splitter 是无外部依赖的结构感知递归切分器 `RecursiveSplitter`（`recursive-structured-v2`），非 LangChain `RecursiveCharacterTextSplitter`。
- 默认 PDF 解析使用可选的 MarkItDown-first / PyMuPDF fallback chain（并支持实验性 `hybrid`）；扫描件 OCR 与复杂版面还原仍未实现。
- DeepSeek/OpenAI-compatible LLM adapter 已接入并可 smoke 验证；query/MCP 的 LLM 生成回答必须显式开启，默认关闭（Web 工作台在 `verify_claims=true` 时可生成显式标注的离线抽取式摘要）。
- MCP Server 当前为无外部依赖的轻量 JSON-RPC/Stdio 实现，已完整覆盖 5 项只读 Tools、3 类 Resources/Templates 与 2 项 Prompts，尚未迁移到官方 MCP SDK。
- DocumentManager 当前已提供库级能力、本地 CLI 与 Web 工作台对账/恢复界面；尚未提供 MCP 写管理入口。持久化 WAL 与 forced-process-exit recovery 已完成，WAL 定期压缩（Compaction）仍在 backlog。

## 12. 自动化验证

在 PowerShell 中运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/verify.ps1
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
```

当前期望结果：

- [x] `ruff check .` 通过。
- [x] `ruff format --check .` 通过。
- [x] `pytest` 通过（610 passed）。
- [x] `python -m build --no-isolation` 通过。
- [x] e2e 已覆盖 MCP stdio、阶段 F MVP 闭环和阶段 H 跨模块闭环。
- [x] 前端 `vue-tsc`、Vitest（59 passed）与 `vite build` 全部通过。

## 13. M1/M2/M3 扩展触发条件

- M1：PDF fallback、`DocumentManager` / `IndexManifest`、跨存储 reconcile、MCP 边界测试强化。
- M2：Streamlit Dashboard、Rerank provider、Ragas/DeepEval optional evaluator、Image Caption 策略。
- M3：多格式摄取、Agentic RAG（其中可控步数 Agentic Multi-hop 检索与句级核验已在阶段 I 专项交付）、云端部署、权限控制、多租户和并发能力。

## 14. 阶段 G 最终一致性验收

- [x] rebuild、重复 source-version manifest 检测、repair 和进程内补偿已完成。
- [x] rebuild-by-source 不会隐式首次摄取；not_indexed 和 source_missing 均为零存储变更。
- [x] reconcile --repair 是 best-effort；漂移仍存在或修复未完成时以非零退出。
- [x] query/MCP 合同和默认离线验证保持不变；真实 Qdrant、阿里 embedding 与 LLM 的主动漂移、repair、二次检索和 cleanup 已通过 opt-in 验证。
- [x] 阶段 G 指定聚焦测试为 64 passed in 10.59s；Python 3.11.7 下 scripts/verify.ps1 通过 Ruff、152 passed、build、2 E2E，exit 0。
- [x] 项目不进行商业发布，PyMuPDF 的商业许可证不是当前项目风险。

## 15. 阶段 H / M2：External-provider hardening 验收

- [x] 默认仍使用本地 `HashEmbedding`，`providers.vision=none` 且 `vision.enabled=false`；默认 ingest/query/MCP/Dashboard/`scripts/verify.ps1` 不调用网络。
- [x] 火山 Embedding 与 Vision 使用 `volcengine`、`openai_compatible`、`openai-compatible` alias，受忽略 YAML/.env 模板分离非机密配置和真实密钥；YAML 拒绝四类明文 secret，`.env` allowlist、HTTPS/loopback HTTP 和错误脱敏均受测试约束。
- [x] ingest/query/evaluate/MCP/Dashboard 正式入口在构造 Settings 前自动加载默认 `.env` 或显式 `--env-file`，只接受项目 allowlist；provider 导入与完整验证前强制禁用第三方 dotenv 自动发现。
- [x] embedding 实际维度、`providers.embedding_dimension` 与 Qdrant `vector_size` 必须一致；模型、endpoint 或维度变更后要求重建索引并重新校准。
- [x] 视觉默认限制为 20 个图片引用/PDF、64×64 px、4 MiB、60 s；图片仅在内存处理、SHA256 去重，失败不阻断文本摄取。caption 经 `index_text`、citation、MCP、Dashboard、Trace 流转，原始正文不变。
- [x] `scripts/check_external_config.py` 只输出安全诊断；`scripts/verify_volcengine_services.ps1` 必须显式提供本机 settings/env。缺凭据/关闭服务为 `SKIP`，显式不完整/失败为非零 `FAIL`；离线 fake-provider 测试不是 live 连通声明。
- [x] 2026-08-29 聚焦证据：Ruff check/format 通过；指定 external config、HTTP security、config、vision、PDF image/caption、provider、ingestion、DocumentManager、verifier 与 vision E2E 共 154 passed、13 subtests passed，未联网。
- [x] 2026-08-30 runtime 加固证据：15 个入口/安全聚焦测试通过；完整默认验证为 Ruff、398 passed、sdist/wheel build、4 E2E；阿里云百炼 Embedding 1024 维、本地 Qdrant 写查删、火山 LLM/视觉与本地 Cross-Encoder 均通过显式 live/实机验证。
- [x] 2026-09-03 qwen3.7 失败用例复验：`0.5/0.5` 融合使 15/15 正例全部命中；`min_rerank_score=-3.0` 使 3/3 难负例全部拒答，18 条均无 fallback。正式数据仍为 Qdrant/BM25 56 chunks、7 manifests，LLM/Vision 均关闭。
- [x] Windows CLI JSON 输出在 stdout 编码无法表示 Unicode 时自动转义；一次性 `query.py` 与批量 `evaluate.py` 会同步等待可预热 reranker，避免进程退出或首批用例回退 RRF。
- [x] 2026-09-02 收口验证：`scripts/verify.ps1 -SkipInstall` 通过 Ruff check/format、403 个 pytest、sdist/wheel build 和 4 个离线 E2E。
- [x] 2026-09-03 P1 质量修复收口验证：Ruff check/format、406 个 pytest、sdist/wheel build 和 4 个离线 E2E 全部通过。
- [x] 2026-09-03 Embedding 稳定性加固：OpenAI-compatible adapter 默认对 timeout、连接异常、响应体传输中断、HTTP 408/429/5xx 额外重试 2 次并按 1s/2s 退避；永久性 4xx 与响应契约错误不重试，配置/YAML/env allowlist/安全诊断均已覆盖。
- [x] 当前阿里云 `qwen3.7-text-embedding` 最小 live smoke 返回 1 个 1024 维向量，耗时约 3.88 s；完整验证通过 Ruff check/format、413 个 pytest、sdist/wheel build 和 4 个离线 E2E。
- [x] 真实视觉九图工程基线保持显式 opt-in，不进入默认验证；输出不包含 caption、密钥或 provider 响应正文，单图失败会安全归类并继续完成其余用例。
- [x] 2026-09-03 当前火山视觉配置实测 9/9 请求成功，概念组命中 14/20（`0.7000`）、整例通过 5/9（`0.5556`）；平均/P50/P95/最大延迟为 `28.34/22.15/53.55/53.55 s`，9 次均报告 usage，共 `18,176 tokens`。
- [x] 视觉基线收口验证：Ruff check/format（149 files）、419 个 pytest、sdist/wheel build 和 4 个离线 E2E 全部通过。
- [x] 视觉基线支持外部 JSONL 业务用例；严格拒绝重复 ID、非法字段、绝对/越界路径，并保留无 `--golden` 时的内置九图行为。
- [x] CLI 支持单次显式覆盖模型、UTF-8 Prompt 文件和安全变体标签；默认生产 Prompt 不变，输出不包含 Prompt 或 Caption，真实 A/B 不会被隐式批量触发。
- [x] JSONL/A-B 扩展收口验证：Ruff check/format（149 files）、432 个 pytest、sdist/wheel build 和 4 个离线 E2E 全部通过，未联网。
- [x] `scripts/prepare_public_benchmark.py` 提供 `list/fetch/convert`，只接受三个固定数据集、正整数 PDF 数量和显式总容量上限；任意 URL、非 HTTPS、非官方重定向、越界路径、无效 PDF、超限响应和冲突文件均被拒绝。
- [x] 下载来源清单记录稳定 URL、最终主机、大小和 SHA256，不保留 Hugging Face CDN 临时签名 URL；所有第三方样本位于被忽略的 `data/benchmarks/`。
- [x] 实机受限抽样完成：MMLongBench-Doc 为 2 PDF/13 retrieval/9 vision-review，FinanceBench 为 2 PDF/5 retrieval/5 vision-review，olmOCR-Bench 为 2 PDF/3 parser cases；未调用 Embedding、LLM 或视觉模型。
- [x] 公开检索黄金集携带与摄取清单一致的独立 collection；evaluate CLI 复用安全 runtime loader，支持显式 `--env-file`，避免外部 provider 评测误查默认 collection 或漏载凭据。
- [x] 公开基准接入收口验证通过 Ruff check/format（153 files）、444 个 pytest、sdist/wheel build 和 4 个离线 E2E；网络只用于显式公开 PDF 下载验收。
- [x] 真实摄取完成：MMLLongBench-Doc 为 2 PDF/76 chunks，FinanceBench 为 2 PDF/1,816 chunks；Qdrant、BM25、manifest 数量一致，pending WAL 为 0，正式集合保持 56 points 未被污染。
- [x] 公开真实检索完成：MMLLongBench-Doc 的 Hit@3/MRR/source coverage/no-answer accuracy 为 `0.9231/0.9231/0.9231/0.7692`；FinanceBench 为 `0.8000/0.8000/0.8000/0.8000`；合并 18 例为 `0.8889/0.8889/0.8889/0.7778`。
- [x] 18/18 条公开评测 trace 的 CrossEncoder 均为 `ready`，无 fallback、超时或错误；`evaluate.py` 在首例前同步等待可预热 reranker，回归与完整验证均已覆盖。
- [x] 公开样本阈值诊断完成：两个正例因 rerank 阈值返回零结果，两个 MML 难负例被放行；来源级命中不能替代证据级或答案级正确率，当前证据不足以调整生产阈值。
- [x] Golden schema 向后兼容地支持可选 `expected_evidence_texts` 与一基 `expected_pages`；无证据正文的旧用例保持原输出，不进入 evidence 平均值。
- [x] FinanceBench 转换保留 5/5 条上游证据正文并将零基页码规范化为一基；MMLLongBench-Doc 保留 11 条可回答用例的上游页码，不伪造不存在的证据正文。
- [x] 轻量评分器按全部 Top-K 文本计算确定性 `evidence_text_recall`；FinanceBench 5 例真实平均为 `0.3528`，四个有结果用例平均为 `0.4409`。
- [x] `pdf.parser` 支持 `markitdown|pymupdf|hybrid`，默认行为保持 MarkItDown-first fallback；安全 `.env` allowlist 接受 `AGENT_MINI_PDF_PARSER`，非法值在 provider 工厂明确失败。
- [x] 显式 PyMuPDF 模式只使用 PyMuPDF，文档记录 `pdf-loader-v3:pymupdf`、真实 `page_count` 与 chunk 页码；切回默认版本也会使索引版本变化。
- [x] Golden 有 `expected_pages` 时输出 `page_hit/page_rank/page_mrr`，旧用例不输出页码指标；MMLLongBench/FinanceBench 的隔离真实 A/B 已完成。
- [x] A/B 后保持默认 MarkItDown：PyMuPDF 的 MML page hit/MRR 为 `0.8182/0.5606`，Finance page hit/MRR 为 `0.2/0.1` 且 evidence recall 降至 `0.2989`；正式 Qdrant 集合仍为 56 points。
- [x] 实验性 hybrid 以 MarkItDown 正文映射 PyMuPDF 物理页，写入 `pdf-loader-v4:hybrid` 与映射诊断 metadata；任一后端失败或返回不可用文本时可结构化降级，空物理页不会导致后续页码前移。
- [x] hybrid 隔离 A/B 完成：MML 77 chunks，page hit/MRR 为 `0.8182/0.7121`；Finance 1,825 chunks 的原始单值页码口径为 `0/0`、evidence recall 为 `0.2819`，后续页码正确性修复将前者修正为 `0.2/0.2`。默认 parser 不变，财务表格证据排序继续留在 backlog。
- [x] Qdrant upsert 会先探测并仅在 404 时创建 collection；401 等错误不再被误当成缺库，缺失 collection 上的按 ID 补偿删除返回 0，首次摄取与 WAL 恢复已实机覆盖。
- [x] 2026-09-04 收口验证通过 Ruff check/format（153 files）、469 个 pytest、sdist/wheel build 和 4 个离线 E2E。
- [x] 2026-09-04 排序诊断增加 fusion/reranker 加权 RRF，并修复真实 PDF 基线未透传 retrieval/reranker 配置的问题；安全 `.env` 与 PowerShell 包装器均允许新增权重变量。
- [x] 只读正式索引复测确认当前 `candidate_multiplier=3`、`fusion_rank_weight=0.0` 仍为 Hit@3/MRR/正例 source coverage `0.8333/0.7963/1.0`、answerability accuracy `1.0`；`20/1.0` 退化到 `0.4444/0.4444/0.5333/0.8333`，因此不修改本地生产参数。
- [x] `retrieval.query_expansion_profile=finance` 仅对白名单 `query_expansion_collections` 生效；原问题始终保留，最多增加一条确定性财务别名查询，Dense/Sparse 通道内先融合多问句候选，reranker 使用扩展问句；默认 `none` 和空白名单保持旧路径。
- [x] FinanceBench 正式只读 A/B 在相同 MarkItDown/Qdrant/qwen3.7/MMARCO/Top-3/拒答阈值下，将 evidence recall 从 `0.3528` 提升到 `0.4422`，Hit/MRR/source coverage 保持 `0.8/0.8/0.8`；recall 模式达到 `0.4896`。hybrid evidence recall 从 `0.2819` 提升到 `0.4235`，修复前的 page hit/MRR 为 `0/0`，不调整全局阈值或默认 parser。
- [x] 2026-09-05 收口验证通过 Ruff check/format（155 files）、490 个 pytest、sdist/wheel build 和 4 个离线 E2E；默认验证未调用任何外部服务。
- [x] 跨页 chunk 新增 `pages`，页码指标同时校验来源并兼容旧索引正文页标记；FinanceBench hybrid 中一例 Top-1 跨页证据由假阴性修正，page hit/MRR 为 `0.2/0.2`。
- [x] BM25 metadata/collection 过滤下沉到范围内统计、评分和 Top-K 之前；回归覆盖目标集合候选原本会被其他集合挤出预取池的场景。
- [x] 修复后正式 FinanceBench 指标保持 evidence recall/Hit/MRR/source coverage `0.4422/0.8/0.8/0.8`；纯别名查询由真实 A/B 证明退化到 `0.3837`，已撤销，粗放相邻块扩展未固化。
- [x] 本轮完整 `scripts/verify.ps1` 通过 Ruff check/format（155 files）、496 个 pytest、sdist/wheel build；4 个离线 E2E 另行复核通过。

当前剩余风险：当前公开检索基线仅 18 个用例；FinanceBench 已保留证据正文，但 MMLLongBench-Doc 仍只有来源和页码。`min_rerank_score=-3.0` 是 MMARCO 模型专属 logit 阈值，在新数据域已出现正例误拒和语义负例误放，扩充业务语料或更换模型后必须重跑校准。Embedding 重试只能降低瞬时网络故障影响，持续故障下单批最坏等待约 93 秒。一次性 CLI 的 CrossEncoder 实机冷启动约 95 秒。视觉基线的概念覆盖率和整例通过率仅为 `0.7000/0.5556`，P95 为 53.55 秒，尚未达到可定义的生产 SLA；fixture 不能代表真实业务图表，且当前只记录 token、没有可靠单价，不能给出货币成本。本机 `.env` 仍不是生产 Secret Manager。OCR、视觉重试/批量并发/缓存、出站网络策略、部署/认证/多租户仍在 backlog，未进入阶段 I。

## 16. 2026-08-29 最终离线验证证据

- 以下为历史验证，最新 M2 候选选择证据见第 17 节。

- [x] `scripts/verify.ps1` 在共享项目 `.venv`（Python 3.11.7）下运行：无 lockfile 的依赖安装为预期 `SKIP`；Ruff check/format 通过（140 files）；完整 pytest 为 355 passed；非隔离 sdist/wheel build 通过；4 个离线 E2E 通过。
- [x] `git diff --check` 无空白错误；离线文档与验证证据检查通过。

## 17. 2026-09-06 M2 财务期间候选选择

- [x] `retrieval.candidate_selection_profile=none` 和空 `candidate_selection_collections` 保持默认关闭；显式白名单之外候选池与顺序不变。
- [x] 生效时至少请求 15 条候选，按单一查询年份、0.25 Fusion/0.75 Sparse 加权 RRF 稳定排序；不删除或复制候选，无年份、多年份、无来源匹配均原样回退。
- [x] `candidate_selection` Trace 覆盖 `profile/applied/reason/query_year/input_count/matched_count/minimum_pool` 和逐候选 `chunk_id/fusion_rank/sparse_rank/selected_rank/year_match`；配置、工厂、管线与固定快照回归均包含在全量测试中。
- [x] selector 独立门通过：固定前 15 条、Top-3，10 正例 evidence recall `0.6025238143100345 >= 0.60`、page hit `0.6 >= 0.60`、MRR `1.0`，原问/改写 PPNE page rank `2/3` 均不大于 3。
- [x] 联合缓存 MMARCO 的独立评估完成：`top_m=8`，正例 evidence recall/page hit/MRR `0.4732342684507923/0.3/0.95`，page MRR `0.11666666666666665`，PPNE page rank `3/null`（改写未进 Top-3）。平均/P95 为 `778.9317100017797/942.543699988164 ms`，仅精排计时，不含模型加载和选择步骤。
- [x] 上线门按失败关闭：ranking=false、latency=true（P95 <= 3000 ms）、answerability=false，`accepted_strategies=[]`。正例最低 `-4.674201488494873`、负例最高 `6.205390930175781`；`-3.0` 下正例保留/负例拒答/平衡准确率 `0.9/0.0/0.45`，无可推荐阈值。
- [x] 不启用本机 profile，不改变 `config/settings.volcengine.local.yaml`、`top_m=8`、`candidate_multiplier=3` 或任何 no-answer 阈值。回滚为 `candidate_selection_profile: none`，无需重建。
- [x] 复现设置 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`，运行 `evaluate_finance_rerankers.py evaluate --candidate-selection-profile finance_period --candidate-pool 15 --rank-constant 60 --top-k 3`；完整输入/模型/验收命令见 [财务校准记录](FINANCE_RERANKER_CALIBRATION.md#2026-09-06-财务期间候选选择m2)。未下载模型、未调用外部 API 或写 Qdrant。
- [x] Python 3.11.7 下完整 `scripts/verify.ps1` 通过 Ruff check/format（178 files）、560 tests、sdist/wheel build 和 4 E2E。
- [ ] 财务/表格 reranker 联合上线仍未通过；下一任务扩充语义负例并比较财务/表格模型。20 条校准用例（10 正例）和来源年份信号不能证明通用回答正确性。

## 18. 2026-12-27 阶段 I 专项：Agentic Multi-hop、句级引证核验与帕累托 A/B 对比

- [x] 后端新增零强依赖的 `AgenticRetrievalOrchestrator`（可控步数 2~4 步、离线确定性 + 可选 LLM 双模式子查询拆解、防代词误拆、置信度排序均衡多跳融合、相邻分块 `get_chunk_context` 扩窗与 `no-answer` 门控保护）。
- [x] 后端新增 `claim_verifier`：支持离线确定性抽取式证据摘要（`answer_source=extractive`）与句级引证核验（`supported/weak/unsupported`、数值/技术实体幻觉惩罚与精确 `evidence_snippet` 抽取），同时兼容外部 LLM 真实回答核验。
- [x] SSE `/api/query/stream` 在保持既有 `mode=standard, verify_claims=false` 契约零变更的前提下，支持 `mode=agentic`、`max_steps`、`verify_claims=true` 并流式下发 `agent_step` 与 `verification` 帧；`/api/evaluation/run` 支持内存级 `retrieval_mode=standard|agentic` 与 `agentic_max_steps` 切换并输出 `claim_grounded_rate`。
- [x] 前端新增 `AgentTimelineCard.vue` 与 `ClaimVerifiedAnswer.vue`，接入 `WorkspaceView.vue` 单跳/多跳切换与三端 PDF 跳页标黄联动，扩展 `EvaluationView.vue` / `EvalTradeoffChart.vue` / `evalHistory.ts` / `evalReport.ts` 以支持多跳帕累托对比与 Markdown 导出。
- [x] 新增 14 题跨文档/跨页多跳基准 `data/golden/cn_multihop_benchmark.jsonl`；实测跨文档集上 `Agentic（关精排）` 仅增耗时 `0.29 s`（`1.79s → 2.08s`）即令来源覆盖 `+12.5%`（`83.3% → 95.8%`），`Agentic（开精排）` 令跨文档页码命中达 `100.0%`，67 题中文集上页码命中 `88.5% → 91.8%`、证据覆盖 `61.7% → 66.8%` 且 MRR 零退化。
- [x] 全仓验证通过：`powershell -ExecutionPolicy Bypass -File scripts/verify.ps1`（Ruff 192 files、**610 passed**、sdist/wheel build、4 E2E 全绿，exit 0）与前端 `vue-tsc` + **13 套件 / 59 项 Vitest** + `vite build` 全部通过。
