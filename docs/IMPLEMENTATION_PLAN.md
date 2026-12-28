# 实施计划

本文档用于记录项目的阶段拆分、里程碑状态与验证方式，遵循 `docs/SPEC.md` 中的 MVP/M1/M2/M3 分层。

## 1. 当前阶段

- 阶段名称：阶段 A-H 已完成；阶段 I 专项已交付（CiteLens Web 工作台 + Agentic Multi-hop + 句级引证核验）
- 目标：保持核心运行时零强依赖、离线确定性与安全降级边界；多格式摄取与多租户云端部署按后续需求触发。
- 状态：CiteLens Vue 3 + FastAPI 全栈工作台、完整只读 MCP 三原语、可控 Agentic Multi-hop 检索、句级引证核验与帕累托 A/B 对比已完成并通过全仓前后端验证。
- 最近完成：交付 `AgenticRetrievalOrchestrator`、`claim_verifier`、流式轨迹/核验前端组件与 14 题跨文档多跳基准，跨文档来源覆盖提升 `+12.5%`、页码命中达 `100.0%`；后端 610 tests + 前端 59 Vitest 全绿。

## 2. 执行原则

- 每个阶段都应产生可验证结果。
- 优先完成 MVP 小闭环，再扩展 Dashboard、Ragas、Image Caption、多格式摄取等能力。
- 遇到不确定需求时，先记录假设，再继续推进可逆的小步实现。
- 每次实现后运行 `scripts/verify.ps1`。
- 暂不实现的优化必须记录到 `docs/OPTIMIZATION_BACKLOG.md`，并说明何时适合修改。

## 3. 阶段计划

### 阶段 0：项目文档与验证骨架

- [x] 创建需求文档：`docs/SPEC.md`
- [x] 创建验收文档：`docs/ACCEPTANCE.md`
- [x] 创建实施计划：`docs/IMPLEMENTATION_PLAN.md`
- [x] 创建验证脚本：`scripts/verify.ps1`

### 阶段 A：工程骨架与测试基座

- [x] 确认包管理工具：采用 `pip + pyproject.toml` 作为阶段 A 默认方案。
- [x] 创建 Python 包结构：`src/agent_mini/`、`tests/`。
- [x] 创建 `pyproject.toml`，配置 pytest、ruff、build、基础依赖。
- [x] 创建配置加载模块，支持 `config/settings.yaml` 与环境变量覆盖。
- [x] 更新 `scripts/verify.ps1`，接入 Python lint/test/build 命令。
- [x] 添加基础导入测试和配置加载测试。

### 阶段 B：Libs 可插拔层

- [x] 定义核心数据类型：`Document`、`Chunk`、`ChunkRecord`、`RetrievalResult`、`Citation`、`TraceContext`、`IndexManifest`。
- [x] 定义 `BaseLLM`、`BaseEmbedding`、`BaseSplitter`、`BaseVectorStore`、`BaseReranker`、`BaseEvaluator`。
- [x] 提供默认实现壳子：Recursive Splitter、Chroma VectorStore、NoneReranker、轻量 Evaluator。
- [x] 为抽象层添加契约测试。

### 阶段 C：Ingestion Pipeline MVP

- [x] 实现 PDF Loader：MarkItDown first，输出 canonical Markdown。
- [x] 实现 SHA256 文件完整性检查和 SQLite 摄取历史。
- [x] 实现 Markdown chunking，保留 `source`、`page`、`chunk_index`、`offset` metadata。
- [x] 实现 embedding 批处理与 ChromaStore upsert。
- [x] 实现 BM25 索引构建与持久化。
- [x] 写入 Ingestion Trace JSONL。
- [x] 提供 `scripts/ingest.py`。
- [x] 添加阶段 C 聚焦测试：完整摄取、重复摄取跳过、dense/sparse 索引、trace、CLI help。

阶段 C 实现说明：

- `ChromaStore` 当前为本地 JSON 持久化实现，保留向量库接口；后续进入真实 Chroma 依赖接入时可替换内部实现。
- 默认 embedding 为 `HashEmbedding`，用于本地确定性 MVP 和测试；真实 embedding provider 可在阶段 D/M1 结合检索质量再替换或配置化。
- 默认 PDF 转换使用可选的 MarkItDown-first / PyMuPDF fallback parser chain；测试通过注入 converter 或 parser 避免外部解析依赖。

### 阶段 D：Retrieval MVP

- [x] 实现 DenseRetriever。
- [x] 实现 SparseRetriever。
- [x] 实现 RRF Fusion。
- [x] 实现 no-answer 阈值配置：Dense `min_score`、可选 CrossEncoder `min_rerank_score`、`min_sources`、`citation_required`。
- [x] 提供 `scripts/query.py`，输出检索结果、citations 和 no-answer 状态。
- [x] 写入 Query Trace JSONL。
- [x] 添加最小 golden test set 与轻量评估指标。

### 阶段 E：MCP Server 层与 Tools

- [x] 实现 MCP Stdio Server。
- [x] 确保 stdout 只输出合法 MCP/JSON-RPC 消息。
- [x] 实现 `query_knowledge_hub(query, top_k?, collection?)`。
- [x] 返回 Markdown + structured citations 或明确 no-answer。
- [x] 添加子进程协议测试：`initialize`、`tools/list`、`tools/call`。
- [x] 运行完整 `scripts/verify.ps1`，确认阶段 E 测试在项目 `.venv` 下全部通过。

### 阶段 F：端到端 MVP 验收

- [x] 准备样例 PDF 与 golden test set。
- [x] 运行 ingest -> query -> MCP tool -> evaluate 的完整流程。
- [x] 确认 `scripts/verify.ps1` 能覆盖 lint/test/e2e。
- [x] 更新 README 快速开始。

### 阶段 G：M1 稳定性强化

- [x] 增加文本可提取 PDF 的 MarkItDown -> PyMuPDF fallback 解析器和基础文本质量基准，并记录 parser/质量 metadata 与 trace。
- [x] 引入 `DocumentManager` / `IndexManifest`。
- [x] 增加删除和 reconcile 跨存储一致性地基。
- [x] 暴露 `scripts/manage_documents.py`，支持 `reconcile` 与 `delete-by-source`。
- [x] 增加 rebuild、重复 source-version manifest 检测、best-effort repair 和进程内补偿。
- [x] 沉淀真实 embedding + Qdrant ingest/query/citations/trace/cleanup opt-in 验证脚本。
- [x] 补充 MCP 协议边界测试和错误路径测试。

### 阶段 H：M2 Dashboard 与高级评估扩展

- [x] 实现 Streamlit Dashboard 六页面：本地 service 层、安全上传、管理确认门、容错 trace、评估集成与离线 smoke。
- [x] 接入 LLM Top-M provider：独立超时、严格 JSON 校验、Trace、失败回退和进程内熔断。
- [x] 接入可选本地 Cross-Encoder provider：延迟加载 `sentence-transformers`，默认关闭；默认模型采用约 471 MB 的多语言 MMARCO MiniLM，并通过后台预热、`warming_up` RRF 回退、Trace 契约和显式预热命令治理首次加载。
- [x] 修复真实 PDF baseline CLI 的 `--case-index` 参数转发，并完成中英文目标用例和完整 18 用例 Cross-Encoder 验证。
- [x] 增加 fusion/reranker 排名加权 RRF、完整排名 Trace 和安全配置入口；默认权重为 `0.0`，不改变既有纯重排路径。
- [x] 将 Ragas / DeepEval 作为 optional evaluator 接入：独立 extras、懒加载、逐 case 降级和 CLI opt-in。
- [x] 增强 Image Caption 字段、配置和返回能力：外部 extractor、独立 index text、citation/MCP 输出和旧索引兼容。
- [x] 完成本地 `0.2` / 真实 DashScope `0.53` 阈值分离、非隔离离线 build 和 Phase H 跨模块 E2E。
- [x] 阶段 H 聚焦测试 67 passed；最终 `scripts/verify.ps1` 为 Ruff、263 tests、sdist/wheel build、3 E2E 全部通过，exit 0。

### 阶段 I：M3 长期扩展与专项交付

- [x] CiteLens Web 全栈可观测工作台（FastAPI + Vue 3 + TypeScript + PDF 物理页标黄 + 性能优化 + 只读演示模式）。
- [x] 完整只读 MCP 三原语（5 Tools / Resources / Prompts）与可控步数 Agentic Multi-hop 检索 + 句级引证核验 + 帕累托 A/B 对比。
- [ ] 多格式文档摄取（Markdown / DOCX / 目录增量同步）。
- [ ] 云端部署、权限控制、多租户和并发能力。

## 4. 验证策略

统一入口：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/verify.ps1
```

MVP 验证阶段：

- lint：`ruff check .` 和 `ruff format --check .`
- test：`pytest`
- build：`python -m build --no-isolation`
- e2e：MCP stdio、阶段 F ingest/query/MCP/evaluate 和阶段 H 跨模块离线验收
- protocol：MCP 子进程 stdout/stderr 协议测试；进入阶段 E 后补齐

## 5. 进度记录

| 日期 | 阶段 | 内容 | 结果 |
| --- | --- | --- | --- |
| 2026-07-04 | 阶段 0 | 创建项目规格、验收、计划文档与验证脚本骨架 | 完成 |
| 2026-07-05 | 文档与范围收敛 | 收紧 SPEC 中 MVP/M1/M2/M3，补充验收标准和优化 backlog | 完成 |
| 2026-07-05 | 阶段 A | 创建 Python 工程骨架、配置加载、基础测试和 Python 优先验证脚本 | 完成 |
| 2026-07-05 | 阶段 B | 定义核心数据类型、可插拔接口、默认壳子和契约测试 | 完成 |
| 2026-07-05 | 阶段 C | 完成 SHA256 文件完整性检查和 SQLite 摄取历史 | 部分完成 |
| 2026-07-05 | 阶段 C | 完成 PDF Loader 最小壳子和 canonical Markdown 输出契约 | 部分完成 |
| 2026-07-05 | 环境补全 | 在 `.venv` Python 3.11.7 中安装 dev 依赖，补齐 ruff/pytest/build 验证 | 完成 |
| 2026-07-06 | 阶段 C | 完成 chunking、embedding、ChromaStore upsert、BM25、ingestion trace 和 `scripts/ingest.py` | 完成 |
| 2026-07-06 | 阶段 C 验证 | 运行 `scripts/verify.ps1`：lint 通过、18 tests 通过、build 通过、e2e SKIP | 完成 |
| 2026-07-06 | Provider 工厂层 | 增加 provider 工厂层，统一创建默认 embedding、vector store、BM25、ingestion/retrieval pipeline | 完成 |
| 2026-07-06 | 阶段 D | 完成 DenseRetriever、SparseRetriever、RRF Fusion、no-answer 判断和 `scripts/query.py` 最小查询入口 | 部分完成 |
| 2026-07-06 | 阶段 D 验证 | 运行 `scripts/verify.ps1`：lint 通过、23 tests 通过、build 通过、e2e SKIP | 完成 |
| 2026-07-06 | 阶段 D | 完成 Query Trace JSONL、`scripts/evaluate.py`、golden JSONL 加载与轻量指标汇总 | 完成 |
| 2026-07-06 | 阶段 D 验证 | 运行 `scripts/verify.ps1`：lint 通过、26 tests 通过、build 通过、e2e SKIP | 完成 |
| 2026-07-07 | 阶段 E | 完成最小 MCP JSON-RPC/Stdio Server、`query_knowledge_hub` tool、handler 测试和 stdio 子进程测试；运行完整验证：lint/format/32 tests/build/MCP e2e 通过 | 完成 |
| 2026-07-07 | 阶段 F | 新增 deterministic e2e MVP 闭环测试，覆盖摄取、查询、MCP tool、评估和 trace；运行完整验证：lint/format/33 tests/build/2 e2e 通过 | 完成 |
| 2026-07-07 | Provider 强化 | 接入 DashScope/OpenAI-compatible embedding、Qdrant REST vector store、DeepSeek/OpenAI-compatible LLM adapter 与 opt-in 真实服务 smoke 脚本 | 完成 |
| 2026-07-07 | 阶段 G | 增加默认关闭的 LLM answer synthesis，开启后仅基于检索 chunks 生成答案并保留 no-answer/citations 边界；完整验证 45 tests/build/2 e2e 通过 | 完成 |
| 2026-07-07 | 阶段 G | 新增 `scripts/verify_real_ingest_query.py`，将真实 embedding + Qdrant 的摄取、查询、citations、trace 和向量清理验证从手动 inline 命令沉淀为 opt-in 脚本 | 完成 |
| 2026-07-07 | 阶段 G | 新增 `DocumentManager` / `JsonIndexManifestStore`，摄取成功后记录 manifest，并支持按 source 删除 vector/BM25/SQLite/manifest 与只读 reconcile 缺口报告 | 完成 |
| 2026-07-08 | 阶段 G | 新增 `scripts/manage_documents.py`，将 DocumentManager 的 reconcile 和 delete-by-source 能力暴露为 JSON CLI，并补充聚焦测试和文档 | 完成 |
| 2026-07-14 | 阶段 G | 强化 MCP malformed JSON、method/tool、params/arguments 和内部异常边界；诊断分流到 stderr；完整验证 69 tests/build/2 e2e 通过 | 完成 |
| 2026-07-14 | 阶段 G | 完成文本可提取 PDF 的 MarkItDown -> PyMuPDF fallback、基础质量报告、metadata/trace 与真实两页 PDF opt-in 冒烟；Python 3.11.7 下安装 `pdf` extra 前后完整验证均为 96 tests 通过，真实冒烟结果为 `parser='pymupdf' pages=2 fallback=True quality=True` | 完成 |

| 2026-07-22 | 阶段 G / P0 | 增加 manifest 写入后 `os._exit` 的 WAL 跨进程恢复回归，并修复 Windows SQLite 连接未关闭导致的临时目录清理锁定 | 完成 |
| 2026-07-22 | 阶段 G / P1 | 增加显式 opt-in 的真实 PDF 语料质量基线：7 份样本、文件级 golden cases、来源级 hit/MRR、隔离 Qdrant cleanup，以及 DashScope 默认 10 条的 embedding 批处理 | 完成 |
| 2026-07-22 | 阶段 G / P0 | 完成拒答初始校准：min_score 改为比较 dense 最高置信度，真实 DashScope/Qdrant 配置设为 0.53；真实 PDF 基线分离 recall 与 answerability，7 正例 + 3 难负例的 no-answer accuracy 为 1.0。中文 BM25 词项失配和 RRF 精排问题保留为后续工作 | 完成 |
| 2026-07-22 | 阶段 G / P1 | 扩展真实 PDF 基线为逐用例诊断；定位中文技术文档未进 Top-3、表格文档命中第 3 位和难负例误判。该证据已驱动后续 P0 dense 置信度校准，未以 RRF 分数直接调整 no-answer 阈值 | 完成 |
| 2026-07-22 | 阶段 G / P0.1 | 完成语言感知 BM25（CJK 双字词、英文停用词、旧索引自动词项迁移）、扩展候选池、加权 RRF 配置与逐候选排名 Trace；真实 PDF 基线仍为 Hit@3 0.6 / MRR 0.5333，0.9/0.1 权重无收益，表格排序问题保留给跨语言评测和 M2 reranker | 完成 |
| 2026-07-22 | 阶段 G / P1 | 扩展真实 PDF 基线至 18 用例（15 正例、3 难负例）并输出完整候选池排名；真实结果 Hit@3 0.7222 / MRR 0.5833 / no-answer accuracy 1.0，两个未命中正例均已在 Dense 候选池第 1 或第 2，确认应由 M2 Top-M reranker 解决精排而非继续调 RRF | 完成 |
| 2026-07-22 | 阶段 H / M2 | 接入可选 LLM Top-M reranker：完整 RRF 候选池先精排再截断，严格校验 chunk_id 集合，异常时回退 RRF，并记录 rerank Trace；默认 provider 为 none | 完成 |
| 2026-07-22 | 阶段 H / M2 验证 | 真实 LLM smoke 通过；英文 Precision@5 用例将目标从 RRF 第 6 位提升到第 1 位。18 用例全量精排两次超过 8 分钟，中文图片定向用例超过 3 分钟，保留默认关闭和失败回退 | 部分完成 |
| 2026-07-22 | 阶段 H / P0-P1 | LLM 精排改用独立超时；检索管线增加失败阈值、冷却熔断、Trace 字段和 RRF 直回退；接入延迟加载的可选 Cross-Encoder provider 与 `rerank` extra，默认行为不变 | 完成 |
| 2026-07-23 | 阶段 H / P0 | Cross-Encoder 增加 `idle/warming/ready/failed` 后台预热状态机；预热期查询直接回退 RRF 且不触发熔断；新增 `scripts/warm_reranker.py`，真实缓存 MMARCO 预热返回 `ready`（约 75 秒） | 完成 |
| 2026-08-28 | 阶段 H / M2 收口 | 完成六页面 Dashboard、Ragas/DeepEval optional evaluator、Image Caption 独立索引文本、阈值/离线 build 契约和跨模块 E2E；首个 PDF chunk 页码/caption 关联缺陷已回归修复；最终验证为 263 tests、3 E2E、build、Ruff 全通过 | 完成 |
| 2026-09-03 | 阶段 H / M2 公开基准 | 新增固定官方来源的 `list/fetch/convert` 工具、容量/路径/PDF/重定向校验、原子写入、SHA256 来源清单，以及 retrieval/vision-review/parser 三类规范化输出；三源各 2 PDF 实机抽样完成 | 完成 |
| 2026-09-06 | 阶段 H / M2 候选选择 | 交付 `finance_period` 确定性候选选择与固定快照离线 A/B；联合 MMARCO 未过上线门，保持默认关闭 | 完成 |
| 2026-12-21 ~ 12-22 | 阶段 I 专项 / CiteLens 工作台 | 交付 FastAPI + Vue 3/TS 六页可观测工作台、PDF 物理页标黄、结构感知切分 `recursive-structured-v2`、PDF 页眉页脚去噪、MCP 五工具 + Resources + Prompts、全栈性能优化（首屏 `3,873→410 ms`，`/api/overview` `2,354→4.3 ms`）与帕累托散点图 | 完成 |
| 2026-12-27 | 阶段 I 专项 / Agentic 与核验 | 交付可控步数 Agentic Multi-hop 编排器与句级引证核验器、SSE `agent_step`/`verification` 事件流、`AgentTimelineCard`/`ClaimVerifiedAnswer` 前端交互、14 题跨文档多跳基准及 4 组帕累托实测；全仓 610 pytest + 59 Vitest + 4 E2E + 构建通过 | 完成 |

## 6. 待确认事项

- 阶段 I 专项（CiteLens 工作台、完整只读 MCP 三原语、可控 Agentic Multi-hop 检索与句级核验）已交付；多格式摄取、多租户与生产云端部署等其余 M3 事项按明确需求再启动。
- 默认 embedding 继续使用离线 HashEmbedding；是否增加本地 Ollama fallback 留待真实使用需求确认。
- 公开真实 PDF 小样本已接入；业务私有视觉 golden 的人工 `concept_groups`、参考答案指标、olmOCR 原生评分器、进程隔离模型预热和生产 Dashboard 鉴权/部署继续留在 backlog。
- 当前本地 JSON 版 `ChromaStore` 是否替换为真实 Chroma，需先有明确的兼容性或性能收益证据。

## 7. 阶段 G 收尾记录

rebuild-by-source 不承担首次摄取；source_missing 返回后不改变存储。reconcile --repair 是文档级 best-effort，未收敛漂移保留非零退出。本阶段保持 query/MCP 合同和默认离线验证不变；真实 Qdrant、阿里 embedding 与 LLM 的主动漂移、repair、二次检索和 cleanup 已验证通过。阶段 G 指定聚焦测试为 64 passed in 10.59s；Python 3.11.7 下 scripts/verify.ps1 最新通过 Ruff、152 passed、build 和 2 E2E，exit 0。持久化 WAL 与 forced-process-exit recovery 已完成并有回归覆盖，项目不商业发布，PyMuPDF 商业许可证不构成当前项目风险。

## 8. 阶段 H / M2 external-provider hardening 完成记录

- [x] 完成火山 OpenAI-compatible Embedding/Vision 的安全配置：默认 HashEmbedding/vision disabled，受忽略模板、环境 allowlist、YAML 四类 secret 拒绝、HTTPS/loopback HTTP、错误脱敏，以及 embedding/Qdrant 维度契约和模型变更后的索引重建要求。
- [x] 完成内存 PDF 图片 Caption：20 图片/PDF、64×64 px、4 MiB、60 s 默认限制，SHA256 去重与文本摄取降级；caption 经 index_text/citation/MCP/Dashboard/Trace 流转。
- [x] 完成安全诊断和显式 live wrapper；2026-08-29 聚焦离线回归为 154 passed、13 subtests passed。live Volcengine 未调用，完整离线验证见第 9 节验证记录。
- [x] 修复正式运行入口不会自动加载安全 `.env` 的缺口：新增统一 runtime loader，支持默认 `.env`/显式 `--env-file`，接入 ingest/query/evaluate/MCP/Dashboard，并在 provider 导入和 `scripts/verify.ps1` 前禁用第三方 dotenv 自动发现。
- [x] 完成显式九图 Caption 工程基线：逐图安全采集成功状态、确定性概念覆盖、延迟和 provider token usage，输出不保留 caption 或原始异常，且不加入默认离线验证。
- 延期：OCR、Secret Manager、真实业务 golden set、视觉重试/批量并发/缓存、出站网络策略以及部署/多租户；这些不触发阶段 I。
## 9. 2026-08-29 最终验证记录

`scripts/verify.ps1` 使用共享项目 Python 3.11.7 完成：依赖安装无 lockfile 因而 `SKIP`，Ruff、355 个 pytest、非隔离 sdist/wheel build 与 4 个离线 E2E 均通过。验证没有发送火山 live 请求；外部服务仅保留显式 opt-in 边界。

## 10. 2026-08-30 runtime 配置加固与实机复验

- [x] 新增统一安全 runtime loader，默认加载当前目录 `.env`，显式 `--env-file` 优先且缺失时报错；未知键不进入环境。
- [x] 接入 ingest/query/MCP/Dashboard，provider 导入前禁用第三方 dotenv 自动发现；默认验证隔离宿主真实服务变量，live 仍保持显式 opt-in。
- [x] 15 个聚焦入口/安全测试通过；完整 `scripts/verify.ps1 -SkipInstall` 通过 Ruff、398 个 pytest、sdist/wheel build和 4 个 E2E。
- [x] 当前配置实机复验通过：阿里云百炼 Embedding 返回 1024 维、本地 Qdrant 写查删成功、火山 LLM 返回有效结果、火山视觉 Caption 返回 60 字符、本地 Cross-Encoder 状态 ready。

## 11. 2026-09-02 qwen3.7 正式索引与质量基线

- [x] 使用当前阿里云百炼 `qwen3.7-text-embedding`（1024 维）重跑 7 PDF、56 chunks、18 用例隔离基线；CrossEncoder 的 Hit@3/MRR/source coverage 为 `0.7222/0.7222/0.8667`，无 fallback。
- [x] 将 qwen3.7 Dense `min_score` 保持为 `0.45`，新增 MMARCO `min_rerank_score=-3.0`；最终 15/15 正例保留、3/3 难负例拒答，answerability accuracy 为 `1.0`。
- [x] 在确认正式集合为空后，将 7 份 PDF 文本持久化到 `agent-mini-qwen37-text-1024-v1`；Qdrant points、BM25 documents、manifest chunk ids 均为 56，manifest 共 7 份。
- [x] 摄取与验收期间显式关闭 Vision/LLM；真实查询确认 CrossEncoder `ready`、无 fallback，目标来源排第 1；批量 `evaluate.py` 同步等待可预热 reranker，确保整批用例使用一致精排路径。
- [x] 修复 Windows GBK stdout 导致业务提交后 JSON 输出失败；一次性 `query.py` 在查询前等待 lazy reranker，避免每次进程都回退 RRF。
- [x] 收口验证通过：Ruff check/format、403 个 pytest、sdist/wheel build、4 个离线 E2E。
- [x] P1 质量修复后再次通过 Ruff check/format、406 个 pytest、sdist/wheel build 和 4 个离线 E2E。
- [x] 完成失败用例根因修复：正确公式 chunk 仅由 Sparse 召回且被偏 Dense 融合排除；改为 `0.5/0.5` 后 15/15 正例命中，Hit@3/MRR/source coverage 为 `0.8333/0.7963/1.0`。
- [x] 完成 Embedding 瞬时故障有界重试：默认额外尝试 2 次、1s/2s 退避，仅覆盖 timeout、连接异常、响应体传输中断、HTTP 408/429/5xx；鉴权、配置和响应契约错误立即失败，Vision/LLM/Qdrant 行为不变。
- [x] Embedding 加固验收：当前阿里云 qwen3.7 live smoke 返回 1024 维向量（约 3.88 s）；`scripts/verify.ps1 -SkipInstall` 通过 Ruff、413 个 pytest、sdist/wheel build 和 4 个离线 E2E。
- [x] 真实视觉九图工程基线：9/9 请求成功，概念覆盖率 `0.7000`、整例通过率 `0.5556`；平均/P95 延迟 `28.34/53.55 s`，总 usage `18,176 tokens`。结果用于暴露优化方向，不作为真实业务质量验收。
- [x] 视觉基线收口验证：Ruff check/format（149 files）、419 个 pytest、sdist/wheel build 和 4 个离线 E2E 全部通过。
- [x] 将视觉基线扩展为可配置业务 JSONL：增加严格 schema/唯一性/路径约束、可复制示例，以及保持兼容的内置九图 fallback。
- [x] 增加单变体模型/Prompt/标签覆盖，为显式分次 A/B 提供安全输出；默认 Prompt、生产工厂调用和默认离线验证不变。
- [x] JSONL/A-B 扩展收口验证通过：Ruff check/format（149 files）、432 个 pytest、sdist/wheel build 和 4 个离线 E2E，未发送 live 请求。
- [x] 公开检索黄金集与摄取清单共用独立 collection，evaluate CLI 接入统一安全 runtime loader；真实公开 PDF 基线在独立集合中执行，不污染正式集合。
- [x] 完成公开 PDF 真实摄取与跨存储核对：MMLLongBench-Doc 为 76 chunks，FinanceBench 为 1,816 chunks；Qdrant/BM25/manifest 一致、WAL 无 pending，正式集合仍为 56 points。
- [x] 完成公开真实检索：MMLLongBench-Doc 的 Hit@3/MRR/source coverage/no-answer accuracy 为 `0.9231/0.9231/0.9231/0.7692`，FinanceBench 为 `0.8000/0.8000/0.8000/0.8000`；18/18 条 trace 无 rerank fallback、超时或错误。
- [x] 完成公开样本失败诊断：两个正例被 rerank 阈值拒绝，两个语义相似难负例被放行；不以来源级指标为由下调生产阈值。
- [x] 扩展 GoldenCase 与公开转换器：可选保留 `expected_evidence_texts` 和一基 `expected_pages`，旧 JSONL 保持兼容；FinanceBench 5/5 例有证据正文，MML 11 个可回答用例保留页码。
- [x] 增加 Top-K 确定性 `evidence_text_recall` 并完成真实 FinanceBench 复核：5 例平均 `0.3528`，有结果四例平均 `0.4409`，确认来源级命中高估实际证据覆盖。
- [x] 增加 `pdf.parser=markitdown|pymupdf|hybrid` 和安全 env 覆盖，显式模式写入独立 parser version；轻量评测增加向后兼容的 `page_hit/page_rank/page_mrr`。
- [x] 完成隔离真实 A/B：PyMuPDF 在 MMLLongBench 的 page hit/MRR 为 `0.8182/0.5606`，但 FinanceBench 仅 `0.2/0.1` 且 evidence recall 从 `0.3528` 降为 `0.2989`，因此不修改全局默认 parser。
- [x] 完成 opt-in `hybrid`：保留 MarkItDown 正文并用 PyMuPDF 做单调物理页映射，记录映射模式/物理页数/置信块统计，双后端单侧失败可降级；MML page MRR 提升至 `0.7121`。
- [x] 修复真实隔离摄取暴露的 Qdrant 首次写入缺库和缺库补偿删除问题；只对 404 建库，其他 HTTP 错误保持失败可见。
- [x] 修复真实 PDF baseline 构造 RetrievalPipeline 时遗漏候选倍数、RRF 权重、重排权重及治理参数的问题；定向测试验证两条评估管线均使用 Settings。
- [x] 只读现有 56-chunk 正式索引完成排序复测：当前 `3/0.0` 保持 `0.8333/0.7963/1.0` 与拒答 `1.0`；实验 `20/1.0` 严重退化，保持本地配置不变。
- [x] FinanceBench 候选召回优化：增加默认关闭、collection 白名单控制的确定性 `finance` 查询扩展；正式 MarkItDown evidence recall 从 `0.3528` 提升到 `0.4422`，hybrid 从 `0.2819` 提升到 `0.4235`，不修改全局阈值和默认 parser。
- [x] 修复页码与集合过滤正确性：跨页 chunk 记录 `pages`，评测同时匹配来源并兼容旧页标记，hybrid page hit/MRR 从误报的 `0/0` 修正为 `0.2/0.2`；BM25 在 collection 内计算统计、评分与 Top-K。
- [x] 完成候选策略否决实验：纯别名查询使 hybrid evidence recall 降至 `0.3837`；全候选 ±1 相邻块扩展将每例精排池扩大到约 24–27 且 PPNE 仍未进 Top-3，两者均不固化。
- [x] 页码/BM25 收口验证：`scripts/verify.ps1` 通过 Ruff check/format（155 files）、496 个 pytest、sdist/wheel build；4 个离线 E2E 复核通过。
- [ ] 后续质量边界：继续优化 FinanceBench 证据页排序，补充更多语义负例和真实业务语料，再重新校准数据域 Dense/rerank 双阈值；hybrid 在 page hit 达标前不切换为默认。
- [ ] 剩余性能优化：一次性 CLI 的 CrossEncoder 冷启动约 95 秒；只有出现严格启动 SLA 时才实施进程隔离预热或常驻模型服务。

## 12. 2026-09-06 M2 财务期间候选选择收口

- [x] 完成确定性 selector、配置/工厂/管线接入和不可变固定快照 A/B。`retrieval.candidate_selection_profile=none|finance_period` 默认 `none`，`candidate_selection_collections` 默认空；仅显式白名单启用最小池 15，保留全部候选及安全回退。
- [x] Trace `candidate_selection` 记录 `profile/applied/reason/query_year/input_count/matched_count/minimum_pool` 和逐候选 `chunk_id/fusion_rank/sparse_rank/selected_rank/year_match`。
- [x] 离线 selector：10 正例 evidence recall/page hit/MRR 为 `0.6025238143100345/0.6/1.0`，两条 PPNE page rank `2/3`，通过独立验收门。
- [x] 同一候选加缓存 MMARCO：正例 evidence recall/page hit/MRR `0.4732342684507923/0.3/0.95`，两条 PPNE page rank `3/null`（改写未进 Top-3），平均/P95 `778.9317100017797/942.543699988164 ms`。正负分数不可分，排序与 answerability 门失败，`accepted_strategies=[]`。
- [x] 部署决策：不启用本机 profile，保持本地配置、`top_m=8`、`candidate_multiplier=3`、原 no-answer 阈值；回滚仅需 `candidate_selection_profile: none`。
- [x] 复现：设置 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`，使用 `evaluate_finance_rerankers.py evaluate --candidate-selection-profile finance_period --candidate-pool 15 --rank-constant 60 --top-k 3`；完整两组命令和验收见 [财务校准记录](FINANCE_RERANKER_CALIBRATION.md#2026-09-06-财务期间候选选择m2)。固定快照只读，无下载、外部 API 或 Qdrant 写入。
- [x] Python 3.11.7 下完整验证通过：Ruff check/format（178 files）、560 tests、sdist/wheel build 和 4 E2E 全通过。
- [ ] 下一任务：评估财务/表格 reranker 并扩充公司、年份、表格及语义负例；当前小样本、来源年份偏差及词元覆盖指标不能保证最终答案正确，不据此放宽阈值。

## 13. 阶段 I 专项：CiteLens Web 全栈工作台、完整只读 MCP 三原语与 Agentic 核验收口

- [x] 新增 FastAPI 后端适配层（`src/agent_mini/web_api/`，作为 `[project.optional-dependencies] web` 引入，保持核心 `dependencies = []`），覆盖只读演示模式（`AGENT_MINI_DEMO_READONLY=true` 写操作统一返回结构化 `403`）、SSE 流式检索问答、安全 PDF 预览、Trace 查询、一致性维护、MCP RPC 转发与 SPA 静态托管。
- [x] 搭建 Vue 3 + TypeScript + Pinia + Vite + `pdfjs-dist` 六大工作台页面，完成自研 SSE 帧解析与中断、PDF 物理页跳页标黄与 Canvas 并发渲染取消、Pointer Events 可拖拽双栏、无障碍自定义 `UiSelect`、纯原生 SVG 耗时瀑布与帕累托甜点散点图（7 项纵轴指标）、5 项内存级临时调参抽屉（融合权重、拒答门槛、初筛倍数、本地精排开关与单跳/Agentic 多跳模式切换，无依赖自动置灰、进程内缓存复用与预热/纯推理耗时拆分）、A/B 差异对比与 Markdown 报告导出。
- [x] 升级结构感知递归切分器（`recursive-structured-v2`，接入 `ingestion.chunk_size` / `chunk_overlap` 配置）、新增零依赖多页 PDF 规则去噪（`clean_pdf_pages`）与 BM25 双语轻量停用词过滤（`cjk-bigram-stopwords-v3`）。
- [x] 扩展 MCP Server 至完整只读三原语：5 项 Tools（`query_knowledge_hub` 含单文档过滤、`list_collections`、`get_document_summary`、`get_chunk_context`、`get_document_pages`）、3 类 Resources/Templates 与 2 项 Prompts，并同步更新 Web MCP 调试沙盒四类交互模板、对外品牌 `CiteLens`、实机高清截图与全流程演示动图。
- [x] 交付可控步数 **Agentic Multi-hop 检索编排器**（`src/agent_mini/retrieval/agentic.py`，离线确定性 + 可选 LLM 双模式子查询规划、均衡多跳融合与相邻分块 `get_chunk_context` 扩窗）与 **句级引证核验器**（`src/agent_mini/retrieval/claim_verifier.py`，离线抽取式证据摘要 + 词项/数值/实体锚点句级核验与精确证据句定位）。
- [x] 扩展 SSE 多事件流（`agent_step` / `verification`）、Web 工作台单跳/多跳切换、`AgentTimelineCard.vue` 流式工具时间线与 `ClaimVerifiedAnswer.vue` 句级核验交互（干净阅读 + 核验透视开关 + 点击句子联动右侧 PDF 精确标黄），并在效果评测看板、帕累托散点图与 Markdown 报告中接入 `retrieval_mode=standard|agentic` 与 `claim_grounded_rate` 对比，新增 14 题跨文档/跨页多跳专项基准 `data/golden/cn_multihop_benchmark.jsonl`。
