# agent-mini

agent-mini 是一个本地优先的 Python RAG MCP Server 项目。阶段 H（M2）已完成，阶段 I（M3）尚未开始。当前具备 PDF 摄取、hybrid retrieval、可选 LLM/Cross-Encoder 精排、MCP `query_knowledge_hub`、citations/no-answer、trace、轻量与可选生成质量评估、Image Caption 检索增强，以及六页面本地 Dashboard。阶段 G 的 PDF fallback、文档一致性治理和崩溃恢复能力继续保留。

## 当前能力

- Python 包结构：`src/agent_mini/`、`tests/`、`pyproject.toml`
- 配置加载：`Settings.load()` 支持 YAML 和环境变量覆盖
- PDF 摄取：MarkItDown first，PyMuPDF fallback，输出 canonical Markdown
- 文件完整性：SHA256 + SQLite 摄取历史，支持重复文件跳过
- Chunking：保留 `source`、`page`、`chunk_index`、offset metadata
- Dense 索引：当前本地 JSON 版 `ChromaStore`
- Sparse 索引：BM25 JSON 持久化
- IndexManifest：成功摄取后记录 chunk/vector/BM25 写入清单
- DocumentManager：支持按 source 删除向量、BM25、SQLite history 和 manifest，并通过 CLI 提供轻量 reconcile 报告
- Provider 工厂：统一创建 embedding、vector store、BM25、ingestion/retrieval pipeline
- Retrieval：Dense + Sparse + RRF Fusion；可选 LLM 或本地 Cross-Encoder Top-M rerank
- no-answer：支持 `min_score`、`min_sources`、`citation_required`
- Trace：`logs/ingestion_trace.jsonl`、`logs/query_trace.jsonl`
- Evaluation：golden JSONL + hit/MRR/no-answer/source coverage 指标
- MCP：最小 JSON-RPC/Stdio Server，暴露 `query_knowledge_hub` tool
- LLM answer synthesis：默认关闭，开启后仅基于已检索 chunks 生成答案
- Image Caption：结构化保存，默认不参与检索；显式启用后只增强索引文本，可选接入 OpenAI-compatible 火山视觉 Caption
- Quality Evaluation：Ragas/DeepEval 独立 optional extras，默认不导入、不联网
- Dashboard：六页面本地单用户管理台，Streamlit 为独立 optional extra

## 安装

使用项目虚拟环境安装开发依赖和 PDF parser extra：

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,pdf]"
```

bootstrap 安装只需在创建或更新虚拟环境时执行一次；统一验证不会安装或升级依赖，也不会修改当前环境。`dev` extra 已包含本地构建所需的 `setuptools` 与 `wheel`。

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
- `python -m build --no-isolation`
- e2e 已覆盖 MCP stdio、阶段 F MVP 闭环和阶段 H Caption/Dashboard/Quality/Trace 跨模块闭环；完整验证需运行 `scripts/verify.ps1`

验证使用非隔离构建是为了复用 bootstrap 已安装的固定环境，避免离线或受限网络下再次下载构建后端。需要发布前验证一个全新的隔离构建环境时，可在允许联网的环境显式运行 `python -m build`。

阶段 G 指定聚焦测试为 64 passed in 10.59s。Python 3.11.7 下 scripts/verify.ps1 通过：Ruff 通过、152 passed、build 通过、2 E2E passed，exit 0。

阶段 H 外部 provider hardening 聚焦回归为 154 passed（13 subtests）；完整离线验证结果见 `docs/ACCEPTANCE.md`。真实火山服务从未由默认验证调用。

真实 PDF fallback 冒烟验证是显式 opt-in，不进入默认 `scripts/verify.ps1`：

```powershell
.\.venv\Scripts\python.exe scripts\verify_real_pdf_fallback.py
```

该脚本会生成两页文本 PDF，强制主 parser 失败，并确认 PyMuPDF fallback、页数、fallback 标记和文本质量报告。最近一次结果为 `parser='pymupdf' pages=2 fallback=True quality=True`。

## 摄取 PDF

```powershell
.\.venv\Scripts\python.exe scripts\ingest.py --path path\to\file.pdf --collection default
```

说明：

- 默认 parser 链为 MarkItDown first；主 parser 缺依赖、转换失败或文本质量不合格时，继续尝试 PyMuPDF。
- 成功结果会保留 `parser`、`page_count`、`fallback_used`、`parser_attempts` 和 `pdf_quality` metadata；摄取 trace 的 `load` 阶段也会记录 parser、fallback 和质量结果。
- 扫描件尚未接入 OCR；当所有 parser 只能得到不可用文本时，会明确提示可能需要 OCR。
- 复杂表格、页眉页脚和版面还原不属于当前质量基准，仍需后续增强。
- 项目不进行商业发布，因此 PyMuPDF 的商业许可证不是当前项目风险；若未来改为商业分发，需重新复核适用许可。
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
- `answer`：仅在显式开启 LLM answer synthesis 且检索可回答时出现

默认不会调用 LLM 生成自然语言答案，只返回检索结果、引用和 no-answer 状态。如需启用可选生成层，配置 `AGENT_MINI_ENABLE_LLM_ANSWER=true`，并提供 `LLM_BASE_URL`、`LLM_MODEL_ID`、`LLM_API_KEY`。生成只在 no-answer 未触发时运行，失败时回退为原检索结果。

## 可选精排

默认 `providers.reranker=none`，检索结果保持原 RRF 顺序，不产生额外网络调用。配置为 `llm` 后，管线先生成 `candidate_multiplier * top_k` 的融合候选，再只对其中 Top-M 调用已配置的 OpenAI-compatible LLM；模型必须返回完整且无重复的 `chunk_id` JSON 排序。响应格式错误、超时或服务异常时会写入 Query Trace，并自动回退到原 RRF 排序。

```yaml
providers:
  reranker: llm
reranker:
  top_m: 8
```

也可使用 `AGENT_MINI_RERANKER_PROVIDER=llm` 和 `AGENT_MINI_RERANKER_TOP_M=8` 覆盖。真实 LLM 连通性与输出约束可显式验证：

```powershell
.\.venv\Scripts\python.exe scripts\verify_real_reranker.py --settings config\settings.real-services.local.yaml
```

### Cross-Encoder 预热

`cross_encoder` 首个查询不会同步等待模型下载或加载：它会启动后台预热，并立即以原 RRF 排序返回；Query Trace 的 `rerank` 阶段记录 `reason=warming_up`、`warmup_state=warming` 和 `fallback_method=fusion`。模型进入 `ready` 后，后续查询才会执行精排；真实加载错误仍遵循既有的失败计数与冷却熔断策略。

生产启动前可显式完成预热，避免把首次本地模型加载带入用户查询：

```powershell
$env:AGENT_MINI_RERANKER_PROVIDER='cross_encoder'
.\.venv\Scripts\python.exe scripts\warm_reranker.py --settings config\settings.real-services.local.yaml
```

该命令只创建 reranker 并等待其状态变为 `ready`，不会创建 Qdrant、Embedding 或 LLM 客户端。后台预热线程为 daemon；Python 线程无法强制取消卡住的模型下载。只有需要严格启动截止时间时，才应升级为独立进程加载并在超时后终止进程。

## 运行轻量评估

```powershell
.\.venv\Scripts\python.exe scripts\evaluate.py --golden data\golden\minimal.jsonl
```

golden JSONL case 示例：

```json
{"query":"项目是否支持本地 RAG 检索？","expected_chunk_ids":[],"expected_sources":[],"expected_answerable":false,"collection":"default"}
```

评估输出包含 case 明细和平均指标，例如 `hit`、`mrr`、`no_answer_correct`、`source_coverage`。

### 可选生成质量评估

默认命令仍只运行离线轻量指标，不导入 Ragas/DeepEval，也不调用 LLM。生成质量评估必须单独安装并显式选择一个 provider：

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[quality-ragas]"
.\.venv\Scripts\python.exe scripts\evaluate.py --golden data\golden\minimal.jsonl --quality-provider ragas

.\.venv\Scripts\python.exe -m pip install -e ".[quality-deepeval]"
.\.venv\Scripts\python.exe scripts\evaluate.py --golden data\golden\minimal.jsonl --quality-provider deepeval
```

前置条件是 `AGENT_MINI_ENABLE_LLM_ANSWER=true`，并提供有效的 `LLM_BASE_URL`、`LLM_MODEL_ID` 与 `LLM_API_KEY`。Ragas 的 response relevancy 还需要 OpenAI-compatible embedding，因此必须同时配置 `AGENT_MINI_EMBEDDING_PROVIDER=dashscope`（或 `openai_compatible`）、`EMBED_BASE_URL`、`EMBED_MODEL_NAME` 与 `EMBED_API_KEY`。Ragas 输出 faithfulness、response relevancy、context utilization；DeepEval 输出 faithfulness、answer relevancy、contextual relevancy。两类 provider 的分数定义不同，不应直接横向比较或合并为单一总分。

`quality.status` 可能是 `ok`、`skip`、`partial_error` 或 `error`。依赖未安装、配置不完整或某 case 未生成答案时会结构化降级；原有 `case_count`、`averages`、`cases` 和轻量指标仍会输出。真实评估可能消耗较多时间和 LLM tokens，永远不进入默认 `scripts/verify.ps1`。当前 golden 没有参考答案，因此 context precision/recall 等依赖 reference 的指标继续暂缓。

## MCP Stdio Server

```powershell
.\.venv\Scripts\python.exe scripts\mcp_server.py
```

当前暴露工具：`query_knowledge_hub(query, top_k?, collection?)`。Server 从 stdin 读取一行一个 JSON-RPC 请求，并只向 stdout 写回 JSON-RPC 响应；普通调试信息不应写入 stdout。

## 本地 Streamlit Dashboard

Dashboard 是可选的本地单用户管理台，不包含登录、权限、多租户、HTTP API 或远程部署能力。安装并启动：

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dashboard]"
.\.venv\Scripts\python.exe scripts\start_dashboard.py --settings config\settings.yaml --host 127.0.0.1 --port 8501
```

六个页面按固定顺序提供：系统总览、数据浏览器、Ingestion 管理、Query 追踪、Ingestion 追踪、评估面板。PDF 上传保存到 `data_dir/uploads/<collection>/`；文件名、collection、扩展名和最终解析路径都会校验，拒绝路径穿越与非 PDF 内容。删除文档、repair、事务恢复必须在页面再次确认；Ragas/DeepEval 还要求确认可能发生的网络访问和 token 消耗。

页面只调用现有 Python service/pipeline，不通过 subprocess 复用 CLI。Trace reader 会隔离损坏 JSONL 行并继续显示其他记录。可在未安装 Streamlit 时安全运行：

```powershell
.\.venv\Scripts\python.exe scripts\verify_dashboard.py
```

该命令输出 `PASS` 或明确的 `SKIP`，不会打开浏览器或启动服务。Dashboard 当前适合本机开发、诊断和演示；公网暴露、认证与并发写入不在阶段 H 范围内。

## 端到端 MVP 验收

阶段 F 的 e2e 测试使用测试内注入的 deterministic PDF 文本抽取器，只替代 PDF 解析边界；摄取后的 splitter、embedding、vector store、BM25、query、MCP tool、evaluate 和 trace 均走生产代码。这样可以稳定验证 MVP 工程闭环，同时不影响后续在 M1 中提升真实 PDF 解析质量、fallback 和 OCR 能力。

## 当前内置 Provider

当前 provider 工厂默认使用本地实现，也支持按配置切换到部分真实服务：

| 类型 | 配置值 | 当前实现 |
| --- | --- | --- |
| embedding | hash | HashEmbedding |
| vector store | local_chroma | 本地 JSON 版 ChromaStore |
| sparse store | bm25 | BM25Indexer |

可用环境变量：

- AGENT_MINI_SETTINGS
- AGENT_MINI_DATA_DIR
- AGENT_MINI_LOG_DIR
- AGENT_MINI_EMBEDDING_PROVIDER / AGENT_MINI_VECTOR_STORE_PROVIDER / AGENT_MINI_SPARSE_STORE_PROVIDER
- EMBED_MODEL_TYPE / EMBED_MODEL_NAME / EMBED_BASE_URL / EMBED_API_KEY / EMBED_BATCH_SIZE
- QDRANT_URL / QDRANT_API_KEY / QDRANT_COLLECTION / QDRANT_VECTOR_SIZE
- LLM_BASE_URL / LLM_MODEL_ID / LLM_API_KEY
- AGENT_MINI_ENABLE_LLM_ANSWER=true：显式开启查询/MCP 的可选 LLM answer synthesis

### 火山方舟 Embedding 与视觉 Caption（显式 opt-in）

默认仍是本地 `HashEmbedding`、`providers.vision=none`、`vision.enabled=false`，正常 ingest/query/MCP/Dashboard 与 `scripts/verify.ps1` 均不联网。火山方舟通过 OpenAI-compatible adapter 接入：Embedding 和 Vision 都可使用 `volcengine`、`openai_compatible` 或 `openai-compatible` alias；仅当启用 Vision 且完整配置后才创建视觉客户端。

安全地创建本机配置（两个目标文件都被 `.gitignore` 忽略）：

```powershell
Copy-Item config\settings.volcengine.example.yaml config\settings.volcengine.local.yaml
Copy-Item .env.volcengine.example .env
```

YAML 仅填写非机密值：`providers.embedding`、`providers.embedding_dimension`、`providers.vector_store`、`providers.sparse_store`、`providers.vision`；`embedding.base_url/model/batch_size/timeout`；`vision.enabled/base_url/model/timeout/max_images_per_pdf/min_width/min_height/max_image_bytes`；`image_captions.include_in_retrieval/max_chars_per_caption`；可选 `qdrant.url/collection/vector_size/distance/timeout`。将模板中的 endpoint/model 替换为实际火山 endpoint 或 model ID。四类 YAML 路径 `embedding.api_key`、`vision.api_key`、`llm.api_key`、`qdrant.api_key` 即使为空也会被拒绝。

`.env`（根目录，受忽略）只保存 `EMBED_API_KEY` 与 `VISION_API_KEY`。受控环境也可覆盖：`AGENT_MINI_EMBEDDING_PROVIDER`、`EMBED_MODEL_TYPE`、`EMBED_MODEL_NAME`、`EMBED_BASE_URL`、`EMBED_BATCH_SIZE`、`EMBED_TIMEOUT`、`EMBEDDING_DIMENSION`、`AGENT_MINI_ENABLE_VISION`、`AGENT_MINI_VISION_PROVIDER`、`VISION_BASE_URL`、`VISION_MODEL_ID`、`VISION_TIMEOUT`、`VISION_MAX_IMAGES_PER_PDF`、`VISION_MIN_WIDTH`、`VISION_MIN_HEIGHT`、`VISION_MAX_IMAGE_BYTES`、`AGENT_MINI_INCLUDE_IMAGE_CAPTIONS_IN_RETRIEVAL`、`AGENT_MINI_IMAGE_CAPTION_MAX_CHARS`，以及 Qdrant 的 `AGENT_MINI_VECTOR_STORE_PROVIDER`、`QDRANT_URL`、`QDRANT_API_KEY`、`QDRANT_COLLECTION`、`QDRANT_VECTOR_SIZE`、`QDRANT_DISTANCE`、`QDRANT_TIMEOUT`。验证器只加载项目 allowlist 中的键并忽略其余 `.env` 键：凭据只显示 `api_key_configured` 布尔值；还会显示非敏感的 provider、model、安全 URL 的 scheme/host、embedding/Qdrant 维度、timeout、batch size 和视觉 limits。它不会输出 key 值、URL query/嵌入凭据、Authorization header、caption 或 provider 响应正文。

`providers.embedding_dimension`（或 `EMBEDDING_DIMENSION`）必须等于 embedding 实际返回维度；使用 Qdrant 时还必须与 `qdrant.vector_size` / `QDRANT_VECTOR_SIZE` 完全一致。更换 embedding 模型、endpoint 或维度后，旧向量不可混用，必须清空并重新摄取/重建对应 collection 的索引，再重新校准检索阈值。

视觉默认限制为每个 PDF 20 个图片引用、最小 64×64 px、单图最大 4 MiB、请求超时 60 秒。图片字节只在内存中提取，不写入图片文件；同一 SHA256 图片只向 provider 请求一次，但每个页引用仍保留。视觉提取或 provider 调用失败会记录脱敏的原因计数和 trace，并保留原有 PDF 文本继续摄取；caption 若启用检索，只进入独立 `index_text`，不会改写正文。

外部 URL 仅接受远程 HTTPS 或 loopback HTTP，拒绝 URL 凭据和 fragment；HTTP/provider 错误会脱敏响应体、密钥和 URL query。先检查安全配置（不发起 live 调用）：

```powershell
.\.venv\Scripts\python.exe scripts\check_external_config.py `
  --settings config\settings.volcengine.local.yaml `
  --env-file .env
```

只有在本机已填写真实模型/endpoint 和凭据后，才显式运行 live smoke：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\verify_volcengine_services.ps1 `
  -Settings config\settings.volcengine.local.yaml `
  -EnvFile .env
```

该 wrapper 才会发送一次 embedding 和一次内存 PNG caption 请求。未配置或默认关闭的目标输出 `SKIP`（退出码 0）；显式但不完整的配置或真实调用失败输出 `FAIL`（退出码非 0）。离线 fake-provider 测试证明请求、脱敏和链路合同，不是火山服务连通成功的证据。
### 外部真实服务验证


真实 embedding 与 Qdrant 验证为显式 opt-in，不进入默认 scripts/verify.ps1，避免无网络或服务未启动时破坏本地 MVP 验证。先创建不含密钥的本地配置，再由隔离入口加载外部 .env：

    Copy-Item config\settings.real-services.example.yaml config\settings.real-services.local.yaml
    powershell -ExecutionPolicy Bypass -File scripts\verify_external_qdrant_embedding.ps1 -EnvFile path\to\external.env

该入口只加载所需环境变量，忽略外部 QDRANT_COLLECTION，为本次验证生成独立 collection 和本地临时目录，且不打印密钥、不调用 LLM。它会依次验证真实 embedding、Qdrant 写查删，以及 synthetic 文本的 ingest/query、BM25、retrieval、citations、trace、repair、二次检索和向量清理；测试记录会删除。远端会保留一个空的隔离 collection，需时可在 Qdrant 控制台手动删除。

仅验证 provider 连通性时可追加 -SkipIngestQuery。直接调用 verify_real_services.py 或 verify_real_ingest_query.py --env-file 仍可用于已有独立 collection 的场景，但不会自动隔离外部 .env 中配置的 collection。
### 真实 PDF 质量基线

可在上述隔离验证中显式传入真实样本目录，运行 7 份 PDF 的摄取、文件级 golden queries、hit/MRR、source coverage 和 no-answer accuracy 基线：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\verify_external_qdrant_embedding.ps1 -EnvFile path\to\external.env -FixtureSourceDir path\to\sample_documents
```

该基线只在临时本地目录和本次独立 Qdrant collection 中运行；样本目录通过命令行传入，绝对路径不会写入仓库。为避免 RRF 分数尺度影响排序统计，脚本在自身的临时配置中将 `min_score` 设为 `0.0`，默认关闭 LLM answer synthesis；输出是当前检索质量快照，不将指标阈值当作通过/失败条件。DashScope 兼容 embedding 默认每批最多发送 10 条，可用 `EMBED_BATCH_SIZE` 按 provider 限制调整。

命令完成后会输出逐用例诊断（期望来源、实际首位来源、命中名次、最佳分数和可回答判断），用于定位回归。基线分为 recall（固定 min_score=0.0）与 answerability（使用真实配置）两部分，避免关闭拒答时的结果被误读。P0 已将 min_score 的比较对象改为 dense 检索的最高置信度，不再比较 RRF 排名分数。本地 HashEmbedding 默认值保持 `0.2`；只有真实服务示例中的 DashScope + Qdrant 使用初始校准值 `0.53`。初始校准基线的 7 份样本、56 chunks、7 个正例和 3 个难负例的 answerability no-answer accuracy 为 1.0。该阈值依赖当前模型与语料，变更 embedding、chunking 或语料后必须重新校准。

BM25 现使用 CJK 双字词兜底与英文停用词过滤。已有 BM25 索引在首次读取时会根据 `tokenizer_version` 从保存的 chunk 文本自动重建词项，不需要重建向量或重新摄取。混合检索可通过 `retrieval.candidate_multiplier`、`retrieval.rrf_rank_constant`、`retrieval.dense_weight` 与 `retrieval.sparse_weight` 调整；Query Trace 的 fusion 阶段记录最终 Top-K 和完整候选池的 Dense、Sparse 与最终排名。

真实基线现有 18 个用例（15 个正例，含中英文和 2 个表格事实；3 个难负例）。当前结果为 Hit@3 `0.7222`、MRR `0.5833`、正例 source coverage `0.8667`、answerability no-answer accuracy `1.0`。两条未命中正例的目标文档均已进入 Dense 候选池：中文图片问题为 Dense 第 1，英文表格问题为 Dense 第 2，却被 Sparse 命中的其他文档挤出 RRF Top-3。`0.9/0.1` 权重未带来收益；下一步应以 Top-M reranker 验证精排收益，而不是继续盲调融合权重。

## LLM 精排实测

真实服务 smoke 已验证 LLM 能返回完整、受约束的重排结果。对英文 Precision@5 表格问题的定向基线中，目标文档从 RRF 候选第 6 位提升到 rerank 第 1 位，Hit@3/MRR 均为 `1.0`，没有回退；该单用例完整链路约 56 秒。全量 18 用例的远程精排在当前服务条件下两次均超过 8 分钟执行预算，中文图片说明的单用例也在 3 分钟内未完成。因此 `providers.reranker` 继续默认 `none`；LLM 精排目前仅适合作为显式启用的质量优先能力，批量评测应使用定向用例或后续的 Cross-Encoder provider。
## 文档索引管理

检查 manifest 与本地 vector/BM25 索引是否一致：

```powershell
.\.venv\Scripts\python.exe scripts\manage_documents.py reconcile
```

如需在自动化脚本中把不一致视为失败，可增加 `--fail-on-drift`，发现缺失记录时会返回退出码 2。

按原始 source 删除一个已摄取文档的向量、BM25、SQLite history 和 manifest 记录：

```powershell
.\.venv\Scripts\python.exe scripts\manage_documents.py delete-by-source --source path\to\file.pdf --collection default
```

该命令依赖摄取成功后写入的 IndexManifest。
## 阶段 G 文档索引一致性

DocumentManager 已完成 rebuild、重复 source-version manifest 检测、best-effort repair 和进程内补偿。rebuild-by-source 只重建已索引 source，不会隐式执行首次摄取；没有 manifest 时返回 not_indexed，source 缺失返回 source_missing，且两种状态均不修改存储。reconcile --repair 会逐个尝试修复，漂移仍存在或任一修复未完成时返回非零；摄取替换失败时补偿精确删除新写入 ID，并恢复旧 vector、BM25、SQLite history 和 manifest 快照，trace 持久化不回滚已提交索引。

query/MCP 合同和默认离线验证保持不变。真实 Qdrant、阿里 embedding 与 LLM 配置下的主动漂移、repair、二次检索和 cleanup 已通过 opt-in 验证。阶段 G 指定聚焦测试为 64 passed in 10.59s；Python 3.11.7 下 scripts/verify.ps1 最新通过 Ruff、152 passed、build 和 2 E2E，exit 0。持久化 WAL 与 forced-process-exit recovery 已完成并有回归覆盖。

## 当前限制

- MCP Server 当前为最小 JSON-RPC/Stdio 实现，尚未接入官方 SDK。
- `ChromaStore` 当前不是 `chromadb`，而是保留接口名的 JSON 持久化实现。
- 默认 `HashEmbedding` 适合 deterministic MVP 和测试；真实语义检索可切换到 `dashscope` embedding。
- Splitter 当前是无外部依赖的 `RecursiveSplitter`，不是 LangChain splitter。
- LLM Top-M 与本地 Cross-Encoder provider 已接入；Cross-Encoder 已通过显式缓存模型预热和 18 用例质量基线验证，默认 provider 仍为 `none`。
- DeepSeek LLM provider 已可 smoke 验证；query/MCP 可通过 `AGENT_MINI_ENABLE_LLM_ANSWER=true` 显式开启自然语言答案合成，默认仍只返回检索结果和 citations。
- 真实 ingest/query 验证已提供 opt-in 脚本，但仍不进入默认 `scripts/verify.ps1`，以免外部网络或服务状态影响本地回归。
- DocumentManager 当前已提供库级能力和独立 CLI；MCP 管理工具尚未实现。rebuild/repair 与进程内补偿已完成，但持久化 WAL 和 forced-process-exit recovery 已完成并有回归覆盖。
- 文本可提取 PDF 已支持 MarkItDown -> PyMuPDF fallback；OCR、复杂表格和高级版面质量仍未实现。

## Image Caption 元数据与检索增强

PDF Loader 支持通过 `image_caption_extractor` 注入外部生成或人工整理的图片说明。默认工厂仍使用无 extractor 的 `PdfLoader()`，因此不会为图片说明发起网络请求；显式启用上述火山兼容视觉配置后，工厂才创建内存图片提取和 Caption 服务。每条说明采用以下 metadata 结构：

```json
{
  "image_id": "img-2",
  "page": 2,
  "source_ref": "images/2.png",
  "caption": "第二页流程图",
  "provider": "manual",
  "confidence": 0.9
}
```

说明会保存在 `Document`/`Chunk` metadata 和 citation 中，MCP Markdown 在存在说明时展示 `image_id`、`source_ref` 与 caption。原始 chunk 正文始终不变。检索增强默认关闭；启用后仅 Dense embedding 和 BM25 索引使用独立的 `index_text`：

```yaml
image_captions:
  include_in_retrieval: false
  max_chars_per_caption: 500
```

也可设置 `AGENT_MINI_INCLUDE_IMAGE_CAPTIONS_IN_RETRIEVAL=true` 与 `AGENT_MINI_IMAGE_CAPTION_MAX_CHARS=500`。已有不含 `index_text` 或 `image_captions` 的 Chroma、BM25、Qdrant 记录仍可读取。接入真实视觉 provider 时，应在应用边界构造 `PdfLoader(image_caption_extractor=...)`，并自行负责图片提取、模型调用、缓存和合规治理。

## 文档入口

- 产品/框架需求：[docs/SPEC.md](docs/SPEC.md)
- 验收标准：[docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)
- 实施计划：[docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)
- 优化 backlog：[docs/OPTIMIZATION_BACKLOG.md](docs/OPTIMIZATION_BACKLOG.md)

### 精排治理说明

`reranker.timeout_seconds` 独立于 `llm.timeout`，避免答案合成与精排互相共享超时预算。`reranker.failure_threshold` 和 `reranker.cooldown_seconds` 控制进程内熔断：连续失败达到阈值后，冷却期内查询直接返回 RRF 排序，并在 Query Trace 中记录 `reason=circuit_open`。`cross_encoder` 使用延迟加载的本地 `sentence-transformers` 模型；首次查询期间记录 `reason=warming_up` 并立即回退 RRF，模型就绪后才执行精排。启动前可通过 `scripts/warm_reranker.py` 显式预热；启用前安装 `pip install -e ".[dev,pdf,rerank]"`。默认 `providers.reranker=none` 不受影响。
默认 Cross-Encoder 已切换为较小的多语言模型 `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`（约 471 MB 主权重）。首次下载和两候选加载约 102 秒；缓存命中后，完整 18 用例真实 PDF 基线约 45 秒。该模型使正例 Hit@3/MRR/source coverage 从 `0.7222/0.5833/0.8667` 提升到 `0.7778/0.7778/0.9333`，独立 no-answer accuracy 保持 `1.0`。

### 小型 Cross-Encoder 实测

真实 DashScope + Qdrant 验证使用 `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`。英文 Precision@5 表格问题和中文图片说明问题均从 RRF 第 6 位提升到重排第 1 位，二者 `Hit@3/MRR` 都从 `0/0` 变为 `1/1`。`scripts/verify_fixture_pdf_baseline.py` 的 `--case-index` 已修复为真正过滤指定用例，便于后续定向质量诊断。

## 阶段 H external-provider hardening 验证记录

2026-08-29 的聚焦离线回归通过 Ruff check/format 和 154 个测试（13 subtests）。完整 `scripts/verify.ps1` 在项目 Python 3.11.7 下通过：依赖安装因无 lockfile 明确 `SKIP`，Ruff 检查 140 个文件通过，pytest 为 355 passed，非隔离 sdist/wheel build 成功，4 个离线 E2E 通过。该记录不包含任何火山 live 调用；真实服务仍须由用户按上面的显式 wrapper 命令验收。
