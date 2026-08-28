# 优化与扩展 Backlog

本文档记录当前没有直接写入 MVP 必做范围、但值得后续优化或扩展的方向。使用原则：只有当对应阶段的前置能力已经稳定，且有真实样例或测试能验证收益时，才把条目提升到 `docs/SPEC.md` 和 `docs/ACCEPTANCE.md` 的必做项。

## P0. 拒答阈值校准与语义负例（P0）

- 已完成：`min_score` 现比较 dense 检索候选的最高置信度，Query Trace 记录 `score_source=dense` 与 `confidence_score`；不再直接比较 RRF 排名分数。
- 初始校准：真实 DashScope + Qdrant 配置使用 `no_answer.min_score=0.53`。7 份 PDF、7 个正例和 3 个难负例的 answerability 验证得到 no-answer accuracy `1.0`，正例未再因 RRF 尺度错配触发 `low_score`。
- 验证设计：真实 PDF 基线的 recall 模式固定 `0.0`，answerability 模式使用真实配置，二者分别输出，避免召回指标与拒答指标互相污染。
- 剩余风险：`0.53` 仅对当前 DashScope embedding、chunking 和语料有效；扩充语料或更换模型后必须重跑校准。当前难负例仅覆盖三个主题，尚未实现独立语义拒答模型。

## P0.1 语言感知稀疏检索与混合融合

- 已完成：BM25 使用确定性的 CJK 双字词兜底和英文停用词过滤；持久化索引写入 `tokenizer_version`，读取旧索引时基于已保存的 chunk 文本自动重建词项，无需重新生成 embedding 或重新摄取。
- 已完成：Dense 与 Sparse 都扩大到 `candidate_multiplier * top_k` 后再执行加权 RRF；`candidate_multiplier`、`rrf_rank_constant`、`dense_weight`、`sparse_weight` 可通过 `retrieval` 配置控制。Query Trace 的 fusion 阶段记录候选池大小、参数及每个返回 chunk 的 dense/sparse/fusion 排名。
- 真实验证：DashScope + Qdrant 的 7 PDF、56 chunks、10 用例基线在默认 `0.7/0.3` 权重下为 Hit@3 `0.6`、MRR `0.5333`、answerability no-answer accuracy `1.0`。试验 `0.9/0.1` 权重得到相同结果，未固化为新的默认值。
- 剩余风险：英文问题到中文语料的词法通道无法自行翻译，表格文档仍未进 Top-3；需要扩充跨语言评测集，并在候选已召回但排序仍不足时进入 M2 reranker，而不是继续盲调 RRF 权重。

## P1. 跨语言与表格检索评测（已完成基线）

- 已完成：真实 PDF 基线扩展为 18 个用例（15 个正例、3 个难负例），覆盖中英文提问、每份样本的事实问题和两个表格事实；诊断输出包含最终 Top-K 与完整候选池的 Dense/Sparse/Fusion 排名。
- 真实结果：Hit@3 `0.7222`、MRR `0.5833`、正例 source coverage `0.8667`、answerability no-answer accuracy `1.0`。
- 关键证据：中文图片问题的目标文档是 Dense 第 1，英文表格问题的目标文档是 Dense 第 2；二者没有有效 Sparse 匹配，均被同时命中 Dense/Sparse 的其他候选挤出 RRF Top-3。这是精排问题，不是召回缺失。
- 后续决策：M2 reranker 的触发条件已满足。应限制为对当前候选池 Top-M 精排，提供独立超时、失败回退与熔断；现已完成 LLM 与 Cross-Encoder provider，真实 Cross-Encoder 效果基线仍留待后续。

## M2. LLM Top-M 精排（已实现，真实效果基线待验证）

- 已完成：RRF 保留完整候选池后，对其 Top-M 运行 OpenAI-compatible LLM 列表式精排，再截断到最终 Top-K；默认 `none` 重排器保持现有离线行为。
- 安全边界：模型仅可返回候选 `chunk_id` 的完整无重复 JSON 排序；任何格式错误、候选集合变化或调用异常都会记录 rerank Trace，并回退原 RRF 顺序。
- 实测：真实 LLM smoke 通过；英文 Precision@5 表格问题将目标从 RRF 第 6 位升到第 1 位。18 用例全量精排在当前服务条件下两次均超过 8 分钟，中文图片问题的定向精排也超过 3 分钟，因此不能宣称全量质量收益。默认 `none` 和调用失败回退继续保留；下一步优先考虑低延迟 Cross-Encoder、批量/缓存策略或仅对诊断失败用例定向评估。
## 1. PDF 解析增强与质量基准

- 当前状态：已完成文本可提取 PDF 的 MarkItDown -> PyMuPDF fallback 和基础文本质量基准；不代表复杂 PDF 解析能力已全部完成。
- 建议内容：接入 OCR，并为复杂表格、页眉页脚、阅读顺序和版面还原定义质量基准；必要时评估 pdfplumber 等专用 parser。
- 何时修改：扫描件或复杂版面成为真实数据源，且有可复现样例可作为验收集时修改。
- 修改位置：`docs/SPEC.md` 的数据摄取链路、`docs/ACCEPTANCE.md` 的 M1 验收、后续实施计划。
- 触发信号：样例 PDF 出现表格丢失、页码错乱、扫描件无文本、标题层级严重丢失。
- 合规注意：项目不进行商业发布，PyMuPDF 的商业许可证不是当前项目风险；若未来改为商业分发，再复核适用许可。

## 2. 持久化崩溃恢复

- 当前状态：已完成 append-only JSONL WAL、启动时自动恢复、管理 CLI recover，以及跨存储写入前的 snapshot、新 chunk ID 和 manifest ID 持久化。
- 验证：单元测试覆盖 WAL 快照和模拟恢复；另有子进程在 manifest 写入后执行 `os._exit(86)` 的回归测试，验证下一进程可清理 vector、BM25、SQLite history 与 manifest，并终结 WAL 事务。
- 已解决：Windows SQLite 连接现已显式关闭，真实 PDF 验证后的临时目录清理不再受 `history.sqlite3` 文件锁影响。
- 剩余风险：该机制已覆盖受控进程中断；机器掉电、磁盘损坏、远端 Qdrant 不可用或恢复过程中再次失败仍可能需要人工执行 `manage_documents.py recover` 或 reconcile。
## 3. Image Caption 检索策略

- 建议内容：不要默认把图片 caption 混入正文；先独立保存为 `image_captions` 或 metadata，再通过配置决定是否拼接到检索文本，后续可做加权检索或图片专用召回。
- 何时修改：MVP 文本 RAG 稳定后，且样例文档中图片、图表、流程图对问答质量有明显价值时修改。
- 修改位置：`docs/SPEC.md` 的 Transform、数据模型、MCP 返回结构；`docs/ACCEPTANCE.md` 的 M2 验收。
- 触发信号：用户需要“根据图表回答”“搜流程图”“返回图片引用”等能力。

## 4. Ragas / DeepEval 高级评估

- 已完成：Ragas 0.4 与 DeepEval 4 已作为独立 optional extras 接入；默认轻量评估无 optional import 和网络调用，CLI 显式选择 provider，依赖/配置/单 case 失败均结构化降级。
- 当前边界：现有 golden 没有参考答案，只评估 reference-free 的 faithfulness、answer/response relevancy 和 context utilization/relevancy；provider 原生分数不合并、不直接横向比较。
- 后续工作：补充带人工参考答案的 golden schema 后，再评估 context precision/recall；另行记录真实 judge 的成本、延迟、稳定性和跨 provider 校准基线。

## 5. Streamlit Dashboard

- 建议内容：构建六页面 Dashboard：系统总览、数据浏览器、Ingestion 管理、Query 追踪、Ingestion 追踪、评估面板。
- 何时修改：MVP + M1 已经能生成稳定 trace，且 CLI 调试开始低效时修改。
- 修改位置：`docs/SPEC.md` 的可观测性与 Dashboard、`docs/ACCEPTANCE.md` 的 M2 验收、实施计划阶段 H。
- 触发信号：需要频繁查看 chunk、metadata、trace、评估历史，或需要对外演示项目。

## 6. Rerank provider 扩展

- 建议内容：接入 Cross-Encoder 和 LLM Rerank，支持 Top-M 限制、超时、失败 fallback 和结构化排序结果。
- 何时修改：Hybrid 检索 baseline 稳定，并且 golden test set 显示 Top-K 顺序质量不足时修改。
- 修改位置：`docs/SPEC.md` 的检索链路和可插拔组件、`docs/ACCEPTANCE.md` 的 M2 验收。
- 触发信号：召回能找到正确 chunk，但排序靠后，导致最终引用或回答质量不稳定。

## 7. 多格式文档摄取

- 建议内容：扩展 DOCX、PPTX、XLSX、HTML、代码仓库等 Loader，并为不同格式定义 metadata 与结构保留策略。
- 何时修改：PDF MVP 稳定，且目标使用场景明确需要更多文档格式时修改。
- 修改位置：`docs/SPEC.md` 的非目标、数据摄取链路、项目阶段；新增对应验收集。
- 触发信号：用户知识库主数据源不是 PDF，或需要演示跨格式知识库。

## 8. Agentic RAG 工具扩展

- 建议内容：在 MCP Server 端暴露更细粒度 tools，例如 `list_directory`、`preview_document`、`verify_fact`、`self_check`，支持多步检索和自主验证。
- 何时修改：标准 `query_knowledge_hub` 稳定，且出现跨文档对比、多步研究、事实核查等复杂查询需求时修改。
- 修改位置：`docs/SPEC.md` 的 MCP 服务能力、接口契约、实施计划未来阶段。
- 触发信号：单次检索无法可靠回答复杂问题，需要 Client/Agent 自主拆解任务。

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
