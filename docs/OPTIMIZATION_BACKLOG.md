# 优化与扩展 Backlog

本文档记录当前没有直接写入 MVP 必做范围、但值得后续优化或扩展的方向。使用原则：只有当对应阶段的前置能力已经稳定，且有真实样例或测试能验证收益时，才把条目提升到 `docs/SPEC.md` 和 `docs/ACCEPTANCE.md` 的必做项。

## P0. 拒答阈值校准与语义负例（P0）

- 已完成：`min_score` 现比较 dense 检索候选的最高置信度，Query Trace 记录 `score_source=dense` 与 `confidence_score`；不再直接比较 RRF 排名分数。
- 初始校准：真实 DashScope + Qdrant 配置使用 `no_answer.min_score=0.53`。7 份 PDF、7 个正例和 3 个难负例的 answerability 验证得到 no-answer accuracy `1.0`，正例未再因 RRF 尺度错配触发 `low_score`。
- 当前校准：阿里云百炼 `qwen3.7-text-embedding` 使用 Dense `min_score=0.45`；因正例最低 `0.49345` 与负例最高 `0.50195` 重叠，增加仅在真实重排分数存在时生效的 MMARCO `min_rerank_score=-3.0`。最终 answerability accuracy `1.0`：15/15 正例保留，3/3 难负例拒答。
- 验证设计：真实 PDF 基线的 recall 模式固定 `0.0`，answerability 模式使用真实配置，二者分别输出，避免召回指标与拒答指标互相污染。
- 公开样本复核：MMLLongBench-Doc 与 FinanceBench 共 18 例的 no-answer accuracy 为 `0.7778`。两个正例 rerank 分数为 `-3.0318/-5.8116` 并被拒绝，两个 MML 难负例为 `1.6995/1.1555` 并被放行，证明 fixture 上的 `-3.0` 不能直接外推到新数据域。
- 证据级进展：FinanceBench 已保留上游证据正文和一基页码，并以 Top-K 词元多重集覆盖计算 `evidence_text_recall`；5 例真实平均为 `0.3528`，有结果四例平均为 `0.4409`。MMLLongBench-Doc 仅有上游页码，没有证据正文。
- 页码进展：`pdf.parser` 已支持默认 MarkItDown、显式 PyMuPDF 与实验性 hybrid。hybrid 在 MMLLongBench 将 page hit/MRR 提升到 `0.8182/0.7121`；FinanceBench 的原始单值页码口径为 `0/0`，经跨页与来源修复后为 `0.2/0.2`。黄金证据离线核对表明目标页正文仍在索引中，其余主要问题是证据候选召回和排序。
- 候选召回优化已完成：新增默认关闭、按 collection 白名单启用的 `finance` 查询扩展 profile；正式 MarkItDown evidence recall 从 `0.3528` 提升到 `0.4422`，recall 模式为 `0.4896`；hybrid 从 `0.2819` 提升到 `0.4235`。
- 页码修复：跨页 chunk 现记录 `pages`，评测同时匹配来源并兼容旧索引正文页标记；hybrid FinanceBench 有一例 Top-1 实际覆盖目标页，page hit/MRR 从误报的 `0/0` 修正为 `0.2/0.2`。其余四例仍是实际候选或排序缺口。
- 候选实验：纯别名查询使 hybrid evidence recall 从 `0.4235` 退化到 `0.3837`，已撤销；对全部融合候选做 ±1 相邻块扩展会把每例精排池从 9 放大到约 24–27，PPNE 正确页仍未进入 Top-3，未固化。
- 2026-09-06 M2 候选选择已完成：`retrieval.candidate_selection_profile=none|finance_period` 默认 `none`，`candidate_selection_collections` 默认空白名单；白名单内采用最小池 15、单一年份亲和、0.25 Fusion/0.75 Sparse 加权 RRF，完整候选不丢失。
- 固定快照实测：selector 正例 evidence recall/page hit/MRR 为 `0.6025238143100345/0.6/1.0`，两条 PPNE page rank 为 `2/3`；联合 MMARCO `top_m=8` 后为 `0.4732342684507923/0.3/0.95`，PPNE 为 `3/null`（第二条未进 Top-3），平均/P95 为 `778.9317100017797/942.543699988164 ms`。
- 部署否决：联合链路排序退化，正例最低 `-4.674201488494873` 与负例最高 `6.205390930175781` 不可分；现有 `-3.0` 下正例保留 `0.9`、负例拒答 `0.0`、平衡准确率 `0.45`。本机配置不变，保持 `top_m=8`、`candidate_multiplier=3` 和原 no-answer 阈值；回滚为 `candidate_selection_profile: none`，无需重建索引。
- 下一任务：评估财务/表格 reranker，并扩充公司、年份、复杂表格及语义负例；文件名年份可能不同于财务期间，词元覆盖不能证明答案正确。来源无年份、多年份或无匹配时保持原顺序，不能将本次 10 条正例小样本外推。
- 复现使用 `evaluate_finance_rerankers.py evaluate` 的 `--candidate-selection-profile finance_period --candidate-pool 15 --rank-constant 60 --top-k 3`，设置 `HF_HUB_OFFLINE=1` 和 `TRANSFORMERS_OFFLINE=1`；完整命令及模型参数见 [财务校准记录](FINANCE_RERANKER_CALIBRATION.md#2026-09-06-财务期间候选选择m2)。Trace `candidate_selection` 记录 profile/applied/reason/query_year/input_count/matched_count/minimum_pool，以及 chunk_id/fusion_rank/sparse_rank/selected_rank/year_match。收口验证为 Ruff、560 tests、build、4 E2E 全通过。

## P0.1 语言感知稀疏检索与混合融合

- 已完成：BM25 使用确定性的 CJK 双字词兜底和英文停用词过滤；持久化索引写入 `tokenizer_version`，读取旧索引时基于已保存的 chunk 文本自动重建词项，无需重新生成 embedding 或重新摄取。
- 已完成：Dense 与 Sparse 都扩大到 `candidate_multiplier * top_k` 后再执行加权 RRF；`candidate_multiplier`、`rrf_rank_constant`、`dense_weight`、`sparse_weight` 可通过 `retrieval` 配置控制。Query Trace 的 fusion 阶段记录候选池大小、参数及每个返回 chunk 的 dense/sparse/fusion 排名。
- 已完成：新增 `reranker.fusion_rank_weight`，用加权 RRF 混合原 fusion 与 CrossEncoder/LLM reranker 排名；默认 `0.0` 保持旧行为，Trace 记录 fusion/rerank/final rank。真实 PDF baseline 现会完整透传 retrieval/reranker 配置，避免 A/B 实际仍使用构造函数默认值。
- 真实否决证据：只读 qwen3.7 正式索引复测中，当前候选倍数/融合权重 `3/0.0` 保持 Hit@3/MRR/source coverage `0.8333/0.7963/1.0`、answerability `1.0`；扩大为 `20` 且权重 `1.0` 后降至 `0.4444/0.4444/0.5333/0.8333`。因此该参数仅作为数据域级调优能力，不修改当前本地配置。
- 真实验证：DashScope + Qdrant 的 7 PDF、56 chunks、10 用例基线在默认 `0.7/0.3` 权重下为 Hit@3 `0.6`、MRR `0.5333`、answerability no-answer accuracy `1.0`。试验 `0.9/0.1` 权重得到相同结果，未固化为新的默认值。
- 剩余风险：英文问题到中文语料的词法通道无法自行翻译，表格文档仍未进 Top-3；需要扩充跨语言评测集，并在候选已召回但排序仍不足时进入 M2 reranker，而不是继续盲调 RRF 权重。

## P1. 跨语言与表格检索评测（已完成基线）

- 已完成：真实 PDF 基线扩展为 18 个用例（15 个正例、3 个难负例），覆盖中英文提问、每份样本的事实问题和两个表格事实；诊断输出包含最终 Top-K 与完整候选池的 Dense/Sparse/Fusion 排名。
- 真实结果：Hit@3 `0.7222`、MRR `0.5833`、正例 source coverage `0.8667`、answerability no-answer accuracy `1.0`。
- 关键证据：中文图片问题的目标文档是 Dense 第 1，英文表格问题的目标文档是 Dense 第 2；二者没有有效 Sparse 匹配，均被同时命中 Dense/Sparse 的其他候选挤出 RRF Top-3。这是精排问题，不是召回缺失。
- 后续决策：M2 reranker 的触发条件已满足并已落地 Top-M 精排、独立超时、失败回退与熔断。失败分析确认两个公式问题的正确 chunk 被 Sparse 召回，但在 `0.7/0.3` 融合下未进入 Top-M；当前 qwen3.7 配置改为 `0.5/0.5` 后，CrossEncoder 基线 Hit@3/MRR/source coverage 达到 `0.8333/0.7963/1.0`，15/15 正例命中且无 fallback。

## M2. LLM Top-M 精排（已实现，真实效果基线待验证）

- 已完成：RRF 保留完整候选池后，对其 Top-M 运行 OpenAI-compatible LLM 列表式精排，再截断到最终 Top-K；默认 `none` 重排器保持现有离线行为。
- 安全边界：模型仅可返回候选 `chunk_id` 的完整无重复 JSON 排序；任何格式错误、候选集合变化或调用异常都会记录 rerank Trace，并回退原 RRF 顺序。
- 实测：真实 LLM smoke 通过；英文 Precision@5 表格问题将目标从 RRF 第 6 位升到第 1 位。18 用例全量精排在当前服务条件下两次均超过 8 分钟，中文图片问题的定向精排也超过 3 分钟，因此不能宣称全量质量收益。默认 `none` 和调用失败回退继续保留；下一步优先考虑低延迟 Cross-Encoder、批量/缓存策略或仅对诊断失败用例定向评估。
## 1. PDF 解析增强与质量基准

- 当前状态：已完成 MarkItDown-first fallback、显式 `pymupdf`、实验性 `hybrid`、动态 parser version、真实页码指标和四份公开 PDF 隔离 A/B；不代表复杂 PDF 解析能力已全部完成。
- A/B 证据：hybrid 在 MMLLongBench 以 77 chunks 达到 page hit/MRR `0.8182/0.7121`，优于纯 PyMuPDF 的页级 MRR；FinanceBench 以 1,825 chunks 得到 evidence recall `0.2819`，原始单值页码口径 `0/0` 后修正为 `0.2/0.2`，仍未达到默认 MarkItDown 的证据覆盖。默认继续 MarkItDown，页码优先的叙述型 PDF 可显式试用 hybrid。
- 建议内容：优先优化表格查询的候选召回与证据页排序，再接入 OCR，并为复杂表格、页眉页脚、阅读顺序和版面还原定义质量基准；必要时评估 pdfplumber 等专用 parser。
- 何时修改：扫描件或复杂版面成为真实数据源，且有可复现样例可作为验收集时修改。
- 修改位置：`docs/SPEC.md` 的数据摄取链路、`docs/ACCEPTANCE.md` 的 M1 验收、后续实施计划。
- 触发信号：样例 PDF 出现表格丢失、页码错乱、扫描件无文本、标题层级严重丢失。
- 合规注意：项目不进行商业发布，PyMuPDF 的商业许可证不是当前项目风险；若未来改为商业分发，再复核适用许可。

## 2. 持久化崩溃恢复

- 当前状态：已完成 append-only JSONL WAL、启动时自动恢复、管理 CLI recover，以及跨存储写入前的 snapshot、新 chunk ID 和 manifest ID 持久化。
- 验证：单元测试覆盖 WAL 快照和模拟恢复；另有子进程在 manifest 写入后执行 `os._exit(86)` 的回归测试，验证下一进程可清理 vector、BM25、SQLite history 与 manifest，并终结 WAL 事务。
- 已解决：Windows SQLite 连接现已显式关闭，真实 PDF 验证后的临时目录清理不再受 `history.sqlite3` 文件锁影响。
- 剩余风险：该机制已覆盖受控进程中断；机器掉电、磁盘损坏、远端 Qdrant 不可用或恢复过程中再次失败仍可能需要人工执行 `manage_documents.py recover` 或 reconcile。此外 `ingestion.wal.jsonl` 目前为只追加模式（实机长期摄取可增长至数十 MB，读路径已通过流式读取与指纹缓存缓解），后续可增加 **WAL Compaction / Checkpoint** 定期截断已提交历史事务。
## 3. Image Caption 检索策略

- 已完成：结构化 `image_captions`、页码传播、独立 `index_text`、可配置 Dense/BM25 增强、citation/MCP/Dashboard 输出和旧索引兼容均已落地；默认正文与默认检索行为不变。
- 已完成：可配置外部视觉 provider、真实 PDF 内存图片抽取和 9 张 fixture 图片的工程质量/延迟/token 基线。
- 当前边界：工程 fixture 的确定性概念检查不是人工标注的真实业务图表准确率，项目仍不提供 OCR。
- 后续工作：补充真实业务图表 golden set 后，再评估 prompt/model、加权检索、图片专用召回与失败降级。

## 4. Ragas / DeepEval 高级评估

- 已完成：Ragas 0.4 与 DeepEval 4 已作为独立 optional extras 接入；Ragas response relevancy 显式使用项目 OpenAI-compatible embedding 配置；默认轻量评估无 optional import 和网络调用，CLI 显式选择 provider，依赖/配置/单 case 失败均结构化降级。
- 当前边界：现有 golden 没有参考答案，只评估 reference-free 的 faithfulness、answer/response relevancy 和 context utilization/relevancy；provider 原生分数不合并、不直接横向比较。
- 后续工作：补充带人工参考答案的 golden schema 后，再评估 context precision/recall；另行记录真实 judge 的成本、延迟、稳定性和跨 provider 校准基线。

## 5. Streamlit Dashboard 与 Web 工作台

- 已完成：六页本地 Streamlit Dashboard、独立 service 层与离线 smoke 已落地；阶段 I 专项另已交付基于 FastAPI + Vue 3 + TypeScript + `pdfjs-dist` 的 CiteLens 全栈可观测工作台，支持 `AGENT_MINI_DEMO_READONLY=true` 公网只读演示保护、全栈读缓存与 GZip 压缩；默认安装不依赖 Streamlit 或 FastAPI。
- 当前边界：写管理与私有数据仍面向本地单用户；公网演示模式锁定所有写操作，不包含登录鉴权、多租户或并发写入协调。
- 后续工作：只有出现明确的多人协作共享部署需求后，才设计鉴权、审计、并发控制和独立服务边界；另外前端问答页可后续补充「Bad Case 一键收藏入 Golden Set」在线反馈飞轮，并在需要预览未内嵌中文字体的 CID PDF 时为 `pdfjs-dist` 配置按需静态 `cMapUrl` 资源。

## 6. Rerank provider 扩展

- 已完成：Cross-Encoder 和 LLM Rerank 已支持 Top-M、独立超时、严格输出校验、失败 fallback、熔断与结构化 Trace；默认 provider 保持 `none`。
- 当前边界：常驻 MCP/Dashboard 使用线程预热并允许查询立即回退；一次性 `query.py` 已改为查询前等待模型 ready，以免每个新进程都只返回 RRF。底层模型下载仍不能被线程强制终止，当前实机 CLI 冷启动约 95 秒。
- 后续工作：只有出现严格启动截止时间需求时，才改为进程隔离预热并由父进程超时终止。

## 7. 多格式文档摄取

- 建议内容：扩展 DOCX、PPTX、XLSX、HTML、代码仓库等 Loader，并为不同格式定义 metadata 与结构保留策略。
- 何时修改：PDF MVP 稳定，且目标使用场景明确需要更多文档格式时修改。
- 修改位置：`docs/SPEC.md` 的非目标、数据摄取链路、项目阶段；新增对应验收集。
- 触发信号：用户知识库主数据源不是 PDF，或需要演示跨格式知识库。

## 8. Agentic RAG 工具扩展与引证核验

- 已完成（2026-12）：
  - MCP Server 已扩展至完整只读三原语：5 项 Tools（`query_knowledge_hub` 含单文档过滤、`list_collections`、`get_document_summary`、`get_chunk_context`、`get_document_pages`）、3 类 Resources/Templates 与 2 项 Prompts。
  - 已交付可控步数（2~4 步）的 `AgenticRetrievalOrchestrator`（离线确定性 + 可选 LLM 双模式子查询规划、防代词误拆、置信度锚定均衡多跳融合与相邻分块扩窗）及 `claim_verifier`（离线抽取式摘要 / LLM 回答的句级词项与数值锚点核验），并在工作台接入流式时间线、核验透视切换与帕累托 A/B 对比。
- 当前边界：句级核验默认采用零依赖的词项/数值/实体锚点判定；离线模式核验对象为抽取式证据摘要，真实自由生成幻觉拦截需在开启外部 LLM 后观测。
- 后续工作：后续可按需接入可选 Cross-Encoder / LLM-as-Judge 语义级句级核验器、跨轮对话指代消歧以及面向多格式文档的目录探索工具（如 `list_directory`）。

## 9. 云端部署与权限控制

- 建议内容：Dockerfile、远程部署、API Gateway、AuthN/AuthZ、namespace 隔离、多用户并发和 embedding 缓存策略。
- 何时修改：本地单用户 MCP Server 已稳定，并明确要给团队共享或部署到远端时修改。
- 修改位置：`docs/SPEC.md` 的非目标和技术约束，新增部署文档。
- 触发信号：需要多人访问、远程访问、权限隔离或生产环境运行。

## 10. 包管理工具定稿

- 建议内容：在 `uv`、`pip + pyproject.toml`、Poetry、PDM 中选择一种，并固定安装、锁文件、验证脚本和 CI 命令。
- 何时修改：开始阶段 A 工程骨架实现之前必须确认。
- 修改位置：`docs/SPEC.md` 技术约束、`scripts/verify.ps1`、README、实施计划阶段 A。
- 触发信号：准备创建 `pyproject.toml` 或添加真实依赖。

- 阶段 H / P0-P1 更新：LLM 精排与答案合成分别使用超时配置；精排连续失败达到阈值后进入冷却熔断并直接回退 RRF。Cross-Encoder 已作为可选 `rerank` extra 接入，首次查询通过后台预热即时回退 RRF，并提供显式预热命令。
- 阶段 H / P1 实机验证：已安装 `sentence-transformers` 和 CPU PyTorch。原 2.27 GB `BAAI/bge-reranker-v2-m3` 首次加载超出预算，已改用约 471 MB 的多语言 `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`；首次下载和两候选加载约 102 秒，缓存后完整 18 用例验证约 45 秒，显式缓存预热约 75 秒。真实正例 Hit@3/MRR/source coverage 为 `0.7778/0.7778/0.9333`，独立 no-answer accuracy 为 `1.0`。

- 剩余 P1 风险：后台 daemon 线程不能强制取消卡住的模型下载。仅在需要严格启动截止时间时，升级为独立进程预热并由父进程在超时后终止；当前本地优先场景保留线程预热与 RRF 回退，避免增加默认复杂度。

## 11. 外部视觉 provider 的生产化与质量基线（阶段 H 后续）

- 已完成：火山方舟 OpenAI-compatible Embedding/Vision 可显式配置；默认仍是 HashEmbedding 与视觉关闭。配置通过受忽略的 YAML/.env 模板分离，YAML 四类 secret 路径被拒绝，`.env` 只加载 allowlist，远程 HTTPS/loopback HTTP 和脱敏诊断已回归覆盖。内存图片提取使用 SHA256 去重，默认限制为 20 图片/PDF、64×64 px、4 MiB、60 s，视觉失败降级为文本摄取。
- 已完成：正式 ingest/query/MCP/Dashboard 入口统一在 Settings 构造前加载默认 `.env` 或显式 `--env-file`，且 provider/质量依赖导入和默认验证均禁用第三方 dotenv 自动发现，未知键不会进入运行环境。
- 已完成：OpenAI-compatible Embedding 增加可配置的有界瞬时故障重试，默认最多额外 2 次、1s/2s 指数退避；只处理 timeout、连接异常、响应体传输中断、HTTP 408/429/5xx，永久性配置/鉴权/响应错误不重试，摄取事务回滚边界保持不变。
- 已完成：新增显式九图工程基线，不写索引且不进入默认验证；只输出 case id、成功率、概念覆盖、整例通过率、延迟和标准 token usage，不输出 caption/密钥/provider 正文。2026-09-03 当前火山配置 9/9 成功，概念覆盖率 `0.7000`、整例通过率 `0.5556`，平均/P95 `28.34/53.55 s`，共 `18,176 tokens`。
- 已完成：视觉基线可从严格 JSONL 加载业务样本，并在单次显式运行中覆盖模型、Prompt 文件和安全标签；A/B 分两次执行，不会隐式倍增请求。业务 golden/Prompt 本地文件有受忽略的建议路径。
- 已完成：公开 PDF 基准准备工具支持 FinanceBench、MMLongBench-Doc、olmOCR-Bench 的固定来源、显式数量/容量上限、官方重定向校验、PDF 签名、原子落盘、SHA256 来源清单和离线转换；三源各 2 PDF 已实机抽样，公开数据不进入 Git。
- 当前边界：样本来自 4 份工程 fixture，不能代表真实业务图表；当前 endpoint 未提供可可靠绑定的单价，所以仅记录请求和 token，不推算货币成本。`scripts/verify_volcengine_services.ps1` 和九图基线仍只在用户显式提供本机受忽略 settings/env 后发送 live 请求。
- 后续工作：从公开 `vision-review.jsonl` 或私有业务 PDF 人工复核并填写视觉 `concept_groups`，再显式执行 prompt/model A/B；实现 olmOCR 原生事实评分器；接入 OCR 处理扫描件；针对较低图表概念命中和 P95 延迟评估视觉重试、批量并发和缓存；使用 Secret Manager 代替本机 `.env`；为生产部署增加细粒度出站网络策略、审计和密钥轮换。
- 触发条件：出现真实火山凭据、受控样本集和可量化质量/成本目标，或项目需要远程部署、多人访问或合规审计时；届时另行设计部署、认证、多租户与并发治理，不提前进入阶段 I。
