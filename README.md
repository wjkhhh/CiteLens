# CiteLens

一个本地优先的**文档知识库检索问答与可观测调试工作台**（Vue 3 + TypeScript + FastAPI + MCP）。

无需外部云账号或数据库，克隆后即可在本地离线运行完整链路：导入 PDF 文档 → 结构化切分与混合检索 → 单跳 / Agentic 多跳 SSE 流式问答、句级引证核验与拒答保护 → 点击任意句子、轨迹命中或引用角标精准跳转 PDF 物理页标黄 → 检索耗时瀑布与排序追踪 → 内存级调参试跑、A/B 对比、帕累托权衡散点图与 Markdown 报告导出。需要更强语义或生成能力时，可通过配置无缝切换至外部向量模型、Qdrant、本地 Cross-Encoder 精排与对话大模型。

![CiteLens 工作台全流程演示](docs/assets/workbench-demo.gif)

## 核心工程亮点

- **流式溯源问答、Agentic 多跳轨迹与句级引证核验**：基于原生 `fetch + ReadableStream` 实现自定义 SSE 多事件状态机（`stage` / `agent_step` / `results` / `answer_delta` / `verification`）与 `AbortController` 请求取消；支持「单跳 / 多跳 Agentic」一键切换、实时流式展示子查询拆解与相邻上下文扩窗时间线（点击轨迹命中胶囊直跳 PDF）、离线抽取式证据摘要 / LLM 回答的**句级引证核验**（含干净阅读与「核验透视」切换，点击任意句子精准定位右侧 PDF 物理页并标黄对应证据句）；集成离线 `pdfjs-dist` 渲染器，通过取消在途渲染任务避免快切页的 Canvas 并发冲突，以及基于 Pointer Events 的可拖拽持久化双栏。
- **零外部图表库的可观测可视化**：手写响应式原生 SVG 实现检索阶段耗时瀑布图、多路召回至精排的排名跃迁对比，以及多轮实验「准度 vs 纯耗时」权衡散点图（内置帕累托甜点前沿计算与 CPU 毫秒抖动容差，支持 7 项纵轴指标含来源覆盖与句级核验），并封装无障碍通用下拉组件 `UiSelect` 统一全站交互体验。
- **安全的内存级调参、A/B 差异对比与实验闭环**：在「效果评测」看板支持不改磁盘配置的 5 项临时试跑参数（融合权重、拒答门槛、初筛倍数、本地精排开关、单跳/Agentic 多跳模式与步数上限，缺少精排依赖时自动置灰拦截）；服务端实现 Cross-Encoder 进程内内存复用与评测前显式预热，拆分统计预热与纯评测耗时；前端支持 `localStorage` 配额自降级留存、逐题变好/退化筛选及一键导出 Markdown 实验报告。
- **离线零强依赖与高可信工程底座**：`pyproject.toml` 核心运行时保持 `dependencies = []`；支持公网只读演示模式（`AGENT_MINI_DEMO_READONLY=true` 锁定写操作返回结构化 `403`）；内置**规则版 PDF 页眉页脚去噪**、**结构感知递归切分**、**BM25 双语停用词过滤**、**完整只读 MCP 协议原语**（5 项只读 Tools 含单文档检索与上下文/页码展开 + `resources/*` + `prompts/*`）、多存储一致性对账与 WAL 崩溃恢复，配套 **59 项前端 Vitest 单测**与 **610 项后端 pytest / E2E 测试**。

## 工作台实机界面

> 以下截图与动图均来自本地离线模式（零外部 API 费用），中文演示语料包含《Hello 算法》TypeScript 版、浙大《大模型基础》RAG / Prompt 章节与香港生成式 AI 官方指引（共 507 页，含 67 道中文技术基准题与 14 道跨文档多跳专项题；`data/` 目录由 `.gitignore` 忽略、不随仓库分发，克隆后可直接运行 `scripts/seed_demo_docs.py` 生成内置演示 PDF 与 `data/golden/web_demo.jsonl`）。

### 1. Agentic 多跳轨迹、句级引证核验与 PDF 物理页精准标黄联动
支持「单跳 / 多跳 Agentic」一键切换、实时展示子查询拆解与上下文扩窗时间线，并提供「干净阅读 + 核验透视」切换；点击回答任意一句、轨迹命中胶囊或引用角标，右侧自动切换对应 PDF、跳至精准物理页并标黄支撑原句，支持页码直达、适应宽度与拖拽调节左右栏宽：

![知识问答、句级核验与 PDF 物理页联动](docs/assets/workbench-workspace.png)

### 2. 检索过程耗时瀑布（含多跳阶段）与候选排名变化追踪
类似浏览器 DevTools 的阶段耗时瀑布图，覆盖标准检索阶段与 Agentic 多跳规划/并行检索/上下文扩窗/句级核验阶段，悬停或点击即可查看每步耗时占比、候选排名跃迁及精排预热回退状态：

![检索过程追踪瀑布图](docs/assets/workbench-traces.png)

### 3. 内存级临时调参（含单跳/多跳切换）、本地精排开关与 A/B 跑分对比
无需改写配置文件或重建索引，即可在 5 项临时试跑抽屉内动态调整融合权重、拒答门槛、初筛倍数、本地精排开关及标准单跳 / Agentic 多跳模式（2~4 步），并直观对比两轮实验的指标涨跌、纯推理耗时差异与逐题变好/退化明细：

![临时调参与 A/B 差异对比](docs/assets/workbench-evaluation.png)

### 4. 原生 SVG「准度 vs 纯耗时」帕累托权衡散点图与报告导出
累计跑过 2 轮以上即可展开零依赖原生 SVG 散点图，支持切换 7 项纵轴指标（含来源覆盖与句级核验）、自动标出帕累托「甜点前沿」，并一键下载/复制结构化 Markdown 实验报告：

![多轮实验权衡散点图与速览矩阵](docs/assets/workbench-evaluation-tradeoff.png)

## 结构化切分实证对比（本地离线基准）

通过工作台 A/B 对比发现旧版固定 `1000` 字硬切存在跨页污染与精排超长截断问题，升级为按 **页码标记 → Markdown 标题 → 空行段落 → 换行/表格行 → 中英文句号 → 逗号/空白** 优先的结构感知切分器（`recursive-structured-v2`）并经 `500 / 800 / 1000` 对照实验锁定默认上限 `1000 / 100`：

| 测试集 | 对比方案 | Hit@5 | MRR | PDF 页码命中 | 证据原文覆盖 | 纯评测耗时 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **中文技术集（67 题）** | 旧版硬切（关精排） | `91.0%` | `91.0%` | `86.9%` | `64.4%` | `4.95 s` |
| **中文技术集（67 题）** | 旧版硬切（开本地精排） | `91.0%` | `89.6%` *(微跌)* | `88.5%` | `66.8%` | `39.5 s` |
| **中文技术集（67 题）** | **结构化切分（关精排）** | `91.0%` | `91.0%` | **`88.5%` (+1.6%)** | `62.2%` | `5.85 s` |
| **中文技术集（67 题）** | **结构化切分（开本地精排）** | `91.0%` | **`91.0%` (零退化)** | **`91.8%` (+4.9%)** | **`66.5%`** | `40.6 s` |
| **MMLongBench 英文（13 题）** | 旧版硬切 → **结构化切分** | `92.3%` → **`100.0%`** | `84.6%` → **`92.3%`** | `63.6%` → **`72.7%`** | — | `0.41 s` → `0.49 s` |

## 单跳 vs Agentic 多跳帕累托实证对比（本地离线基准）

新增可控步数的 Agentic 多跳编排器（子查询规划 → 多跳均衡融合 → `get_chunk_context` 相邻扩窗 → 句级引证核验）与 14 题跨文档/跨页多跳专项集（`data/golden/cn_multihop_benchmark.jsonl`），在默认离线模式下测得 4 组帕累托权衡数据：

| 测试集 | 对比方案 | 来源覆盖 | PDF 页码命中 | 证据原文覆盖 | MRR | 句级核验 | 纯评测耗时 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **跨文档多跳集（14 题）** | 标准单跳（关精排） | `83.3%` | `91.7%` | `36.3%` | `85.7%` | `100.0%` | `1.79 s` |
| **跨文档多跳集（14 题）** | **Agentic 多跳（关精排）** | **`95.8%` (+12.5%)** | `91.7%` | **`37.2%` (+0.9%)** | `85.7%` | `100.0%` | **`2.08 s`** |
| **跨文档多跳集（14 题）** | 标准单跳（开精排） | `87.5%` | `91.7%` | `29.6%` | `85.7%` | `100.0%` | `9.78 s` |
| **跨文档多跳集（14 题）** | **Agentic 多跳（开精排）** | **`95.8%` (+8.3%)** | **`100.0%` (+8.3%)** | `33.8%` | `85.7%` | `100.0%` | `16.59 s` |
| **中文技术集（67 题）** | 标准单跳（关精排） | `98.4%` | `88.5%` | `61.7%` | `89.6%` | `100.0%` | `7.36 s` |
| **中文技术集（67 题）** | **Agentic 多跳（关精排）** | `98.4%` | `88.5%` | `61.4%` | `89.6%` | `100.0%` | `7.99 s` |
| **中文技术集（67 题）** | 标准单跳（开精排） | `98.4%` | `88.5%` | `63.6%` | `88.8%` | `100.0%` | `42.8 s` |
| **中文技术集（67 题）** | **Agentic 多跳（开精排）** | `98.4%` | **`91.8%` (+3.3%)** | **`66.8%` (+5.1%)** | **`89.6%` (零退化)** | `100.0%` | `66.7 s` |

## 系统架构一览

```mermaid
flowchart LR
    U[Vue 3 + TS 工作台] -->|SSE 流式问答 / REST| API[FastAPI 后端适配层]
    U -->|PDF 物理页渲染与标黄| PDFJS[pdfjs-dist 离线 Worker]
    API --> SVC[DashboardService / Retrieval / Agentic & 句级核验]
    API --> MCP[MCP JSON-RPC 2.0 Server]
    SVC --> VEC[向量索引 Chroma / Qdrant]
    SVC --> BM25[关键词索引 BM25]
    SVC --> RERANK[可选本地 Cross-Encoder 进程缓存]
    SVC --> META[SQLite + 清单 + WAL 崩溃恢复]
    SVC --> TRACE[JSONL 检索与摄取追踪日志]
```

## 本地快速体验（3 步启动）

```powershell
# 1. 安装后端依赖（开发 + PDF 解析 + Web 接口；需要本地精排可追加 rerank）
.\.venv\Scripts\python.exe -m pip install -e ".[dev,pdf,web]"

# 2. 安装前端依赖、跑单元测试并构建
npm --prefix frontend install
npm --prefix frontend test
npm --prefix frontend run build

# 3. 生成演示 PDF 并一键启动单进程工作台（访问 http://127.0.0.1:8000）
powershell -ExecutionPolicy Bypass -File scripts\run_web.ps1 -Mode prod -SeedDemo
```

运行全仓自动化验证（Ruff + pytest + 构建 + 4 项 E2E）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\verify.ps1
```

> 核心运行时依赖保持为空（`pyproject.toml` 中 `dependencies = []`，内部 Python 包名为 `agent_mini`），PDF 解析、精排、评测、Dashboard 与 Web 接口均作为可选依赖按需安装；启动时追加 `-DemoReadOnly` 可开启只读演示模式（锁定所有写操作返回结构化 `403`）。

---

<details>
<summary><strong>展开查看：完整后端能力清单、CLI 用法、外部服务配置与早期阶段校准记录</strong></summary>

## 核心工程能力与项目背景

agent-mini（对外工作台品牌 **CiteLens**）覆盖 MVP、M1、M2 及阶段 I 专项交付。当前具备 PDF 摄取与去噪、结构感知切分、hybrid retrieval、可控步数 Agentic Multi-hop 检索编排、离线/LLM 双模式句级引证核验、可选 LLM/Cross-Encoder 精排、完整只读 MCP 三原语（5 Tools / Resources / Prompts）、citations/no-answer、trace、轻量与可选生成质量评估、Image Caption 检索增强、Streamlit 管理台以及 Vue 3 + TypeScript + FastAPI 可观测 Web 工作台。阶段 G 的 PDF fallback、文档一致性治理和崩溃恢复能力继续保留。

## 当前能力

- Python 包结构：`src/agent_mini/`、`tests/`、`pyproject.toml`（核心 `dependencies = []`）
- 配置加载：`Settings.load()` / `load_runtime_settings()` 支持 YAML 和受控 `.env` 白名单覆盖
- PDF 摄取与清洗：MarkItDown first、PyMuPDF fallback、实验性 hybrid 物理页映射，内置零依赖规则去噪 `clean_pdf_pages`
- 文件完整性：SHA256 + SQLite 摄取历史，支持重复文件跳过
- Chunking：结构感知递归切分器 `RecursiveSplitter`（`recursive-structured-v2`），保留 `source`、`page`/`pages`、`chunk_index`、`start_offset`、`end_offset`
- Dense 索引：本地 JSON 版 `ChromaStore` 与可选 Qdrant REST Provider
- Sparse 索引：BM25 JSON 持久化（`cjk-bigram-stopwords-v3` 双语分词与停用词过滤，自动迁移旧索引）
- IndexManifest & WAL：成功摄取后记录跨存储清单，支持 `DocumentManager` 删除/重建/对账修复与进程强杀 WAL 恢复
- Retrieval：Dense + Sparse + RRF Fusion；可选 LLM 或本地 Cross-Encoder Top-M rerank；支持可控步数 Agentic Multi-hop 检索（子查询拆解 + 均衡多跳融合 + `get_chunk_context` 扩窗）与句级引证核验（`claim_verifier`）
- no-answer：支持 Dense `min_score`、可选 CrossEncoder `min_rerank_score`、`min_sources`、`citation_required`
- Trace：`logs/ingestion_trace.jsonl`、`logs/query_trace.jsonl`（覆盖标准阶段与 `agent_plan`/`agent_search`/`agent_expand`/`claim_verify`）
- Evaluation：golden JSONL + hit/MRR/no-answer/source coverage/page_hit/evidence_text_recall/claim_grounded_rate 指标，内置 67 题中文技术集与 14 题跨文档多跳专项集
- MCP：零强依赖 JSON-RPC 2.0 / Stdio & HTTP 沙盒 Server，提供 5 项只读 Tools、3 类 Resources/Templates 与 2 项 Prompts
- LLM answer synthesis：默认关闭，开启后仅基于已检索 chunks 生成答案；Web 工作台在离线 `verify_claims=true` 时支持显式标注的抽取式证据摘要
- Image Caption：结构化保存，默认不参与检索；显式启用后只增强索引文本，可选接入 OpenAI-compatible 火山视觉 Caption
- Quality Evaluation：Ragas/DeepEval 独立 optional extras，默认不导入、不联网
- 可视化工作台：保留 Streamlit 六页管理台，并新增 Vue 3 + TypeScript + FastAPI 全栈可观测工作台（支持 `AGENT_MINI_DEMO_READONLY=true` 只读演示模式）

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

- `pdf.parser` 支持 `markitdown`（默认，保留 Markdown 表格结构并在失败时回退 PyMuPDF）、`pymupdf`（只使用 PyMuPDF，保留真实页边界且通常更快）和实验性的 `hybrid`（以 MarkItDown 为正文、用 PyMuPDF 映射物理页）；也可用 allowlist 中的 `AGENT_MINI_PDF_PARSER` 覆盖。显式模式分别写入 `pdf-loader-v3:pymupdf` 或 `pdf-loader-v4:hybrid`，使文档版本变化可触发重建。
- 成功结果会保留 `parser`、`page_count`、`fallback_used`、`parser_attempts` 和 `pdf_quality` metadata；hybrid 还记录 `hybrid_mode`、物理页数、成功映射块数和低置信块数。摄取 trace 的 `load` 阶段也会记录 parser、fallback 和质量结果。
- 扫描件尚未接入 OCR；当所有 parser 只能得到不可用文本时，会明确提示可能需要 OCR。
- hybrid 不改变默认模式：它已改善叙述型 PDF 页定位，但财务表格的证据召回仍取决于检索排序；扫描表格、页眉页脚和高级版面还原仍需后续增强。
- 项目不进行商业发布，因此 PyMuPDF 的商业许可证不是当前项目风险；若未来改为商业分发，需重新复核适用许可。
- 当前 CLI 支持单文件摄取，目录批量摄取后续扩展。
- **格式范围与多格式扩展说明**：当前版本聚焦 PDF（严格校验 `.pdf` 扩展名与 `%PDF-` 文件头），把物理页码映射、页眉页脚去噪与右侧跳页标黄做深；加载层已抽象为统一 `BaseLoader` 接口（`src/agent_mini/ingestion/loaders/base.py`），后续若扩展 TXT / Markdown / Word / Excel，只需实现对应加载器并输出统一 `Document`（项目已装 `markitdown` 可转换常见 Office 文档，纯文本无需额外依赖），下游切分、混合索引、Trace 与 MCP 均可直接复用，前端右侧按文档类型切换正文高亮或分块对照视图即可。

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

默认 `providers.reranker=none`，检索结果保持原 RRF 顺序，不产生额外网络调用。配置为 `llm` 后，管线先生成 `candidate_multiplier * top_k` 的融合候选，再只对其中 Top-M 调用已配置的 OpenAI-compatible LLM；模型必须返回完整且无重复的 `chunk_id` JSON 排序。响应格式错误、超时或服务异常时会写入 Query Trace，并自动回退到原 RRF 排序。对 Cross-Encoder 或 LLM 精排，可用 `reranker.fusion_rank_weight` 在原 fusion 排名与 reranker 排名之间做加权 RRF：`0.0` 为纯重排（兼容既有默认），`1.0` 为纯 fusion，中间值为混合排序。

```yaml
providers:
  reranker: llm
reranker:
  top_m: 8
  fusion_rank_weight: 0.0
```

FinanceBench 等财务表格集合可显式启用确定性查询扩展。管线会保留原问题，并最多增加一条包含财务同义词的检索式；两条检索式分别进入 Dense/BM25，通道内先做 RRF，再按既有权重融合，Cross-Encoder/LLM reranker 使用扩展检索式。只有白名单 collection 生效，其他集合仍只执行原问题：

```yaml
retrieval:
  query_expansion_profile: finance
  query_expansion_collections: public-financebench
```

默认 `query_expansion_profile=none`、collection 列表为空。使用外部 Embedding 时，启用集合会额外发送一条由原问题确定性生成的查询文本；不会发送 PDF 正文，也不会自动调用 LLM 或视觉服务。

也可使用 `AGENT_MINI_RERANKER_PROVIDER=llm`、`AGENT_MINI_RERANKER_TOP_M=8` 和 `AGENT_MINI_RERANKER_FUSION_RANK_WEIGHT=0.0` 覆盖。权重必须在 `[0, 1]`；Query Trace 会记录 `fusion_rank`、`rerank_rank`、`final_rank`、两侧权重和最终排序方法。真实 LLM 连通性与输出约束可显式验证：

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

# 使用外部 provider 时显式选择受忽略的本机配置和凭据文件
.\.venv\Scripts\python.exe scripts\evaluate.py `
  --golden data\golden\minimal.jsonl `
  --settings config\settings.volcengine.local.yaml --env-file .env
```

golden JSONL case 示例：

```json
{"query":"项目是否支持本地 RAG 检索？","expected_chunk_ids":[],"expected_sources":[],"expected_answerable":false,"collection":"default"}
```

评估输出包含 case 明细和平均指标，例如 `hit`、`mrr`、`no_answer_correct`、`source_coverage`。Golden case 可选提供 `expected_evidence_texts`；存在该字段时还会输出 `evidence_text_recall`，它对全部 Top-K chunk 与每条上游证据正文做 NFKC/casefold 词元多重集覆盖，再对多条证据取平均。没有证据正文的 case 不输出该指标，也不进入其平均值。当使用支持预热的本地 reranker 时，`evaluate.py` 会在第一条 case 前同步等待模型 ready，确保整批用例使用一致的精排路径；因此 CrossEncoder 冷启动会增加评测启动时间。

Golden case 提供一基 `expected_pages` 时，还会输出 `page_hit`、`page_rank` 和 `page_mrr`；未提供页码的旧用例不输出这些字段，也不进入页码平均值。存在 `expected_sources` 时，页命中必须同时匹配来源。新摄取的跨页 chunk 在兼容的单值 `page` 外还会记录 `pages`；评测旧索引时也会识别正文中的页标记，避免把跨页证据误记为未命中。`page_rank` 的平均只覆盖命中页，整体页级质量应优先看 `page_hit/page_mrr`。

### 可选生成质量评估

默认命令仍只运行离线轻量指标，不导入 Ragas/DeepEval，也不调用 LLM。生成质量评估必须单独安装并显式选择一个 provider：

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[quality-ragas]"
.\.venv\Scripts\python.exe scripts\evaluate.py --golden data\golden\minimal.jsonl --quality-provider ragas

.\.venv\Scripts\python.exe -m pip install -e ".[quality-deepeval]"
.\.venv\Scripts\python.exe scripts\evaluate.py --golden data\golden\minimal.jsonl --quality-provider deepeval
```

前置条件是 `AGENT_MINI_ENABLE_LLM_ANSWER=true`，并提供有效的 `LLM_BASE_URL`、`LLM_MODEL_ID` 与 `LLM_API_KEY`。Ragas 的 response relevancy 还需要 OpenAI-compatible embedding，因此必须同时配置 `AGENT_MINI_EMBEDDING_PROVIDER=dashscope`（或 `openai_compatible`）、`EMBED_BASE_URL`、`EMBED_MODEL_NAME` 与 `EMBED_API_KEY`。Ragas 输出 faithfulness、response relevancy、context utilization；DeepEval 输出 faithfulness、answer relevancy、contextual relevancy。两类 provider 的分数定义不同，不应直接横向比较或合并为单一总分。

`quality.status` 可能是 `ok`、`skip`、`partial_error` 或 `error`。依赖未安装、配置不完整或某 case 未生成答案时会结构化降级；原有 `case_count`、`averages`、`cases` 和轻量指标仍会输出。真实评估可能消耗较多时间和 LLM tokens，永远不进入默认 `scripts/verify.ps1`。FinanceBench 已保留上游证据正文用于本地 `evidence_text_recall`，但现有 golden 仍没有统一参考答案，因此 Ragas/DeepEval 的 context precision/recall 等依赖 reference 的指标继续暂缓。

### 获取公开真实 PDF 基准

公开检索 golden 可选包含 `expected_evidence_texts` 和 `expected_pages`：页码统一从 1 开始；FinanceBench 保留上游证据正文，MMLLongBench-Doc 只保留上游页码。存在证据正文时，轻量评测对全部 Top-K chunk 与每条证据做 NFKC/casefold 词元多重集覆盖并输出 `evidence_text_recall`；没有证据正文的 case 不输出该指标，也不进入其平均值。`vision-review.jsonl` 中的 `evidence_pages_zero_based` 仍保留 FinanceBench 上游原值。

项目提供无额外 Python 依赖的受控准备工具，当前只允许 FinanceBench、MMLongBench-Doc 和 olmOCR-Bench 三个官方来源：

```powershell
.\.venv\Scripts\python.exe scripts\prepare_public_benchmark.py list

# --limit 是 PDF 数量；下载和转换只在显式 fetch 时发生
.\.venv\Scripts\python.exe scripts\prepare_public_benchmark.py fetch `
  --dataset mmlongbench-doc --limit 2 --max-total-mb 50 `
  --output-dir data\benchmarks\mmlongbench-doc
```

`fetch` 不接受任意 URL，只允许固定 HTTPS 主机；初始 URL 和重定向主机都会校验。每个文件在容量硬上限内完整读取，PDF 必须具有 `%PDF-` 签名，并经临时文件原子落盘。已有同路径文件只有 SHA256 相同时才复用。`manifest.json` 保留稳定的原始 URL、最终主机、大小和 SHA256，不持久化 CDN 临时签名 URL。`data/benchmarks/` 已由现有 `data/` 规则忽略，不会进入 Git。

每个输出目录包含：

- `source/`：官方元数据和所选 PDF。
- `manifest.json`：来源、版本、许可提示和文件哈希。
- `ingest-manifest.jsonl`：摄取时必须原样使用的 source 路径和建议 collection。
- `retrieval-golden.jsonl`：MMLongBench-Doc/FinanceBench 转为现有 evaluator 格式的问答。
- `vision-review.jsonl`：等待人工填写 `concept_groups` 的视觉候选，不能直接作为视觉黄金集。
- `parser-cases.jsonl`：olmOCR-Bench 的机器可检查上游用例；当前仅完成规范化，项目尚未实现 olmOCR 原生评分器。

也可对已按官方目录结构下载的数据只做离线转换：

```powershell
.\.venv\Scripts\python.exe scripts\prepare_public_benchmark.py convert `
  --dataset financebench --source-dir <上游仓库目录> `
  --output-dir data\benchmarks\financebench --limit 5
```

`retrieval-golden.jsonl` 的 `expected_sources` 与 `ingest-manifest.jsonl` 使用同一字符串，并携带相同的独立 `collection`；后续摄取必须原样传入清单中的路径和 collection，否则来源匹配指标会失真。FinanceBench 的 `evidence_pages_zero_based` 明确保留上游从 0 开始的页码，转成人工视觉黄金集时需加 1。MMLongBench-Doc 上游声明数据限研究和非商业用途；所有来源在再分发前都应复核上游许可。

## MCP Stdio Server

```powershell
.\.venv\Scripts\python.exe scripts\mcp_server.py
```

Server 从 stdin 读取一行一个 JSON-RPC 2.0 请求，并只向 stdout 写回 JSON-RPC 响应（内部诊断日志仅输出到 stderr）。当前声明完整的三类只读 MCP 能力（`tools`、`resources`、`prompts`）：

- **只读工具（`tools/list`、`tools/call`）**：
  - `query_knowledge_hub(query, top_k?, collection?, source?, document_id?)`：混合检索问答，支持按分组或单份文档过滤并返回页码与分块引用。
  - `list_collections(include_documents?)`：列举已入库分组、文档数、分块总数与文件名清单。
  - `get_document_summary(document_id? | source?, collection?, max_chunks?)`：获取单份文档的解析元信息与开头摘录。
  - `get_chunk_context(chunk_id, window?, document_id?)`：以命中 `chunk_id` 为中心向前/向后展开 1~3 个相邻分块，补全被截断的公式、表格或段落上下文。
  - `get_document_pages(document_id? | source?, start_page, end_page?, collection?)`：按 1 基物理页码范围（单次最多 5 页）读取文档索引正文。
- **只读资源（`resources/list`、`resources/templates/list`、`resources/read`）**：
  - `citelens://collections`：全部已入库分组与文档清单。
  - `citelens://documents/{document_id}`：指定文档的摘要与元信息。
  - `citelens://documents/{document_id}/page/{page}`：指定文档某一物理页的正文内容（不存在返回标准 `-32002`）。
- **提示词模板（`prompts/list`、`prompts/get`）**：
  - `grounded_qa_with_citations(question, collection?)`：严格基于检索与页码引用的问答工作流模板。
  - `compare_documents(topic, doc_a, doc_b)`：双文档单文件定向检索与对比表格模板。

所有上述方法均可在 Web 工作台的「工具调试 (MCP)」页在线交互验证。外部客户端（如 Cursor、Claude Desktop、OpenCode）挂载示例：

```json
{
  "mcpServers": {
    "citelens": {
      "command": "<path-to-repo>\\.venv\\Scripts\\python.exe",
      "args": ["<path-to-repo>\\scripts\\mcp_server.py"]
    }
  }
}
```

入口脚本在非项目目录启动时会自动锚定仓库根目录的数据与日志路径，并在 Windows 上强制启用 UTF-8 Stdio 传输。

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
- AGENT_MINI_PDF_PARSER（`markitdown`、`pymupdf` 或实验性的 `hybrid`）
- AGENT_MINI_EMBEDDING_PROVIDER / AGENT_MINI_VECTOR_STORE_PROVIDER / AGENT_MINI_SPARSE_STORE_PROVIDER
- EMBED_MODEL_TYPE / EMBED_MODEL_NAME / EMBED_BASE_URL / EMBED_API_KEY / EMBED_BATCH_SIZE / EMBED_TIMEOUT / EMBED_MAX_RETRIES / EMBED_RETRY_BACKOFF_SECONDS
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

YAML 仅填写非机密值：`pdf.parser`（`markitdown` 或 `pymupdf`）；`providers.embedding`、`providers.embedding_dimension`、`providers.vector_store`、`providers.sparse_store`、`providers.vision`；`embedding.base_url/model/batch_size/timeout/max_retries/retry_backoff_seconds`；`vision.enabled/base_url/model/timeout/max_images_per_pdf/min_width/min_height/max_image_bytes`；`image_captions.include_in_retrieval/max_chars_per_caption`；可选 `qdrant.url/collection/vector_size/distance/timeout`。将模板中的 endpoint/model 替换为实际火山 endpoint 或 model ID。四类 YAML 路径 `embedding.api_key`、`vision.api_key`、`llm.api_key`、`qdrant.api_key` 即使为空也会被拒绝。

`.env`（根目录，受忽略）只按需保存 `EMBED_API_KEY`、`VISION_API_KEY`、`LLM_API_KEY`、`QDRANT_API_KEY` 等机密值，非机密模型和 endpoint 优先保留在本地 YAML。受控环境也可覆盖：`AGENT_MINI_EMBEDDING_PROVIDER`、`EMBED_MODEL_TYPE`、`EMBED_MODEL_NAME`、`EMBED_BASE_URL`、`EMBED_BATCH_SIZE`、`EMBED_TIMEOUT`、`EMBED_MAX_RETRIES`、`EMBED_RETRY_BACKOFF_SECONDS`、`EMBEDDING_DIMENSION`、`AGENT_MINI_ENABLE_VISION`、`AGENT_MINI_VISION_PROVIDER`、`VISION_BASE_URL`、`VISION_MODEL_ID`、`VISION_TIMEOUT`、`VISION_MAX_IMAGES_PER_PDF`、`VISION_MIN_WIDTH`、`VISION_MIN_HEIGHT`、`VISION_MAX_IMAGE_BYTES`、`AGENT_MINI_INCLUDE_IMAGE_CAPTIONS_IN_RETRIEVAL`、`AGENT_MINI_IMAGE_CAPTION_MAX_CHARS`，以及 Qdrant 的 `AGENT_MINI_VECTOR_STORE_PROVIDER`、`QDRANT_URL`、`QDRANT_API_KEY`、`QDRANT_COLLECTION`、`QDRANT_VECTOR_SIZE`、`QDRANT_DISTANCE`、`QDRANT_TIMEOUT`。验证器只加载项目 allowlist 中的键并忽略其余 `.env` 键：凭据只显示 `api_key_configured` 布尔值；还会显示非敏感的 provider、model、安全 URL 的 scheme/host、embedding/Qdrant 维度、timeout、batch size、重试参数和视觉 limits。它不会输出 key 值、URL query/嵌入凭据、Authorization header、caption 或 provider 响应正文。

`AGENT_MINI_PDF_PARSER` 同样在安全 allowlist 中；它是非机密覆盖项，推荐长期配置写在 YAML 的 `pdf.parser`，临时 A/B 再使用环境变量。

OpenAI-compatible Embedding 默认每批请求失败后最多额外重试 2 次，并以 1 秒、2 秒指数退避。仅 `timeout`、连接异常、响应体传输中断、HTTP 408/429/5xx 会重试；鉴权/配置类 4xx、非法 URL、无效 JSON、向量数量或维度错误会立即失败。该策略不作用于视觉、LLM 或 Qdrant；按默认 30 秒超时计算，单个持续失败批次的最坏等待约 93 秒。

正式的 ingest、query、evaluate、MCP 和 Dashboard 入口会在构造 `Settings` 前自动读取当前工作目录的 `.env`，但只导入上述项目 allowlist；其他键不会进入进程环境。CLI 入口可用 `--env-file <path>` 显式选择凭据文件，显式路径不存在时会立即报错，且不会回退到根目录 `.env`。例如：

```powershell
.\.venv\Scripts\python.exe scripts\query.py `
  --settings config\settings.volcengine.local.yaml `
  --env-file .env `
  --query "你的问题"
```

项目入口和 `scripts/verify.ps1` 会在导入 provider/质量评估依赖前禁用第三方 dotenv 自动发现，避免 Magika/DeepEval 等依赖绕过白名单读取仓库 `.env`。直接编写新的 Python 入口时也应复用 `agent_mini.runtime_config.load_runtime_settings()`，不要直接调用 `Settings.load()`。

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

BM25 现使用 CJK 双字词兜底与英文停用词过滤。metadata/collection 过滤会在 BM25 统计、评分与 Top-K 截断之前执行，避免其他集合占满预取结果。已有 BM25 索引在首次读取时会根据 `tokenizer_version` 从保存的 chunk 文本自动重建词项，不需要重建向量或重新摄取。混合检索可通过 `retrieval.candidate_multiplier`、`retrieval.rrf_rank_constant`、`retrieval.dense_weight` 与 `retrieval.sparse_weight` 调整；Query Trace 的 fusion 阶段记录最终 Top-K 和完整候选池的 Dense、Sparse 与最终排名。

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

- MCP Server 当前为无外部依赖的轻量 JSON-RPC 2.0 / Stdio 实现，已覆盖 5 项只读 Tools、Resources 与 Prompts，但尚未迁移到官方 `mcp` Python SDK。
- `ChromaStore` 当前不是 `chromadb`，而是保留接口名的 JSON 持久化实现；外部向量库支持 Qdrant REST Provider。
- 默认 `HashEmbedding` 适合 deterministic MVP 和离线验证；真实语义检索可切换到 `dashscope` / `volcengine` / `openai_compatible` embedding。
- Splitter 当前是无外部依赖的结构感知递归切分器 `RecursiveSplitter`（`recursive-structured-v2`），不是 LangChain splitter。
- LLM Top-M 与本地 Cross-Encoder provider 已接入；Cross-Encoder 已通过显式缓存模型预热、进程内内存复用与多轮评测验证，默认 provider 仍为 `none`。
- DeepSeek / OpenAI-compatible LLM provider 已可 smoke 验证；query/MCP 可通过 `AGENT_MINI_ENABLE_LLM_ANSWER=true` 显式开启自然语言答案合成，离线默认模式支持显式标注的抽取式证据摘要与句级引证核验。
- 真实 ingest/query 验证已提供 opt-in 脚本，但仍不进入默认 `scripts/verify.ps1`，以免外部网络或服务状态影响本地回归。
- DocumentManager 已提供库级能力、独立 CLI 与 Web 工作台对账界面；持久化 WAL 与 forced-process-exit recovery 已完成并有回归覆盖，WAL 定期压缩（Compaction）与 MCP 写管理入口仍在 backlog。
- 文本可提取 PDF 已支持 MarkItDown / PyMuPDF / hybrid 与页眉页脚去噪；扫描件 OCR、多格式（Markdown/DOCX）摄取与多租户鉴权仍在 backlog。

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

真实视觉工程基线必须显式提供样本目录、本机 settings 和 `.env`，不会进入默认验证：

```powershell
.\.venv\Scripts\python.exe scripts\verify_vision_caption_baseline.py `
  --source-dir <包含基线 PDF 的目录> `
  --settings config\settings.volcengine.local.yaml `
  --env-file .env
```

该脚本固定检查 4 份 fixture PDF 中的 9 张图片，只输出 case id、请求成功率、确定性概念覆盖、整例通过率、延迟和 provider 报告的 token usage；不输出 caption、密钥或 provider 响应正文，也不写入索引。质量未命中用于建立基线，不令进程失败；图片提取或 provider 调用失败返回非零。2026-09-03 当前火山视觉配置的实测结果为：9/9 请求成功，概念组命中 14/20（`0.7000`），整例通过 5/9（`0.5556`）；平均/P50/P95/最大延迟分别为 `28.34/22.15/53.55/53.55 s`，9 次请求均报告 usage，共 `12,023` prompt、`6,153` completion、`18,176` total tokens。样本是工程 fixture，不能替代真实业务图表准确率；当前配置也没有足够的 endpoint 计价信息，因而不推算人民币成本。

业务样本可以从 `config/vision-golden.example.jsonl` 复制为受忽略的 `config/vision-golden.local.jsonl`。每行一个用例，字段为 `case_id`、相对于 `--source-dir` 的 `filename`、从 1 开始的 `page`/`image_index`，以及 `concept_groups`；每个概念组中的词是“任意一个命中即通过”，所有概念组都命中才算整例通过。加载器拒绝重复 ID、空字段、非正整数、空概念组、绝对路径和 `..` 目录穿越。

一次命令只运行一个变体，建议分别保存 A/B 输出，避免脚本隐式加倍外部请求：

```powershell
# A：当前配置模型 + 默认 Prompt
.\.venv\Scripts\python.exe scripts\verify_vision_caption_baseline.py `
  --source-dir <业务 PDF 目录> --golden config\vision-golden.local.jsonl `
  --settings config\settings.volcengine.local.yaml --env-file .env `
  --label baseline-a

# B：可选模型覆盖 + 详细 Prompt；复制示例后可在本机修改 Prompt
.\.venv\Scripts\python.exe scripts\verify_vision_caption_baseline.py `
  --source-dir <业务 PDF 目录> --golden config\vision-golden.local.jsonl `
  --settings config\settings.volcengine.local.yaml --env-file .env `
  --model <候选视觉模型或 endpoint ID> `
  --prompt-file config\vision-prompt.local.txt --label candidate-b
```

`--label` 只接受 1–64 位 ASCII 字母、数字、点、下划线和连字符；Prompt 内容与 caption 均不进入输出。若不传 `--golden`、`--model`、`--prompt-file` 和自定义标签，命令保持原有九图行为与输出结构。`config/vision-prompt-detailed.example.txt` 是 B 方案起点；真实 A/B 会产生两倍于样本数的请求，必须分次显式运行。

JSONL 与 A/B 扩展的完整离线验证通过 Ruff（149 files）、432 个 pytest、sdist/wheel build 和 4 个离线 E2E；验证未发送真实视觉请求。

## 文档入口

- 产品/框架需求：[docs/SPEC.md](docs/SPEC.md)
- 验收标准：[docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)
- 实施计划：[docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)
- 优化 backlog：[docs/OPTIMIZATION_BACKLOG.md](docs/OPTIMIZATION_BACKLOG.md)
- 全栈性能优化记录：[docs/PERFORMANCE_OPTIMIZATION.md](docs/PERFORMANCE_OPTIMIZATION.md)
- 财务精排校准记录：[docs/FINANCE_RERANKER_CALIBRATION.md](docs/FINANCE_RERANKER_CALIBRATION.md)

### 精排治理说明

`reranker.timeout_seconds` 独立于 `llm.timeout`，避免答案合成与精排互相共享超时预算。`reranker.failure_threshold` 和 `reranker.cooldown_seconds` 控制进程内熔断：连续失败达到阈值后，冷却期内查询直接返回 RRF 排序，并在 Query Trace 中记录 `reason=circuit_open`。`cross_encoder` 使用延迟加载的本地 `sentence-transformers` 模型；首次查询期间记录 `reason=warming_up` 并立即回退 RRF，模型就绪后才执行精排。启动前可通过 `scripts/warm_reranker.py` 显式预热；启用前安装 `pip install -e ".[dev,pdf,rerank]"`。默认 `providers.reranker=none` 不受影响。
默认 Cross-Encoder 已切换为较小的多语言模型 `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`（约 471 MB 主权重）。首次下载和两候选加载约 102 秒；缓存命中后，完整 18 用例真实 PDF 基线约 45 秒。该模型使正例 Hit@3/MRR/source coverage 从 `0.7222/0.5833/0.8667` 提升到 `0.7778/0.7778/0.9333`，独立 no-answer accuracy 保持 `1.0`。

### 小型 Cross-Encoder 实测

真实 DashScope + Qdrant 验证使用 `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`。英文 Precision@5 表格问题和中文图片说明问题均从 RRF 第 6 位提升到重排第 1 位，二者 `Hit@3/MRR` 都从 `0/0` 变为 `1/1`。`scripts/verify_fixture_pdf_baseline.py` 的 `--case-index` 已修复为真正过滤指定用例，便于后续定向质量诊断。

## 阶段 H external-provider hardening 验证记录

2026-09-03 的 FinanceBench 证据级复核保留了 5/5 条上游证据正文和一基页码。在相同 Top-3、Embedding、Qdrant 与 CrossEncoder 配置下，`evidence_text_recall` 平均为 `0.3528`；排除被拒答且无结果的一例后，其余四例平均为 `0.4409`。来源级 Hit@3 `0.8000` 因此不能替代证据覆盖率；该指标是确定性词元覆盖，也不等同于最终答案正确率。

2026-09-05 增加仅对白名单集合生效的 `finance` 查询扩展 profile。相同正式 MarkItDown 索引、Top-3、qwen3.7 Embedding、MMARCO CrossEncoder 和既有拒答阈值下，FinanceBench 5 例 `evidence_text_recall` 从 `0.3528` 提升到 `0.4422`，Hit/MRR/source coverage 维持 `0.8/0.8/0.8`；关闭阈值的 recall 模式为 `0.4896`。现有 hybrid 索引的 recall 模式 evidence recall 从 `0.2819` 提升到 `0.4235`。修复跨页与来源匹配后，确认其中一例 Top-1 已覆盖目标页，page hit/MRR 从误报的 `0/0` 修正为 `0.2/0.2`。BM25 collection 过滤也已下沉到评分和截断之前；正式指标保持 `0.4422/0.8/0.8/0.8`，未产生回归。纯别名查询和粗放的全候选相邻块扩展未通过真实 A/B，均未固化。PPNE 正例及其数据域拒答阈值仍需专门解决。

2026-08-29 的聚焦离线回归通过 Ruff check/format 和 154 个测试（13 subtests）。完整 `scripts/verify.ps1` 在项目 Python 3.11.7 下通过：依赖安装因无 lockfile 明确 `SKIP`，Ruff 检查 140 个文件通过，pytest 为 355 passed，非隔离 sdist/wheel build 成功，4 个离线 E2E 通过。该记录不包含任何火山 live 调用；真实服务仍须由用户按上面的显式 wrapper 命令验收。

2026-08-30 已补齐正式入口的安全 runtime loader，并重新验收当前本机配置：阿里云百炼兼容 Embedding 返回 1024 维（约 653 ms），本地 Qdrant 写/查/删通过，火山 LLM 返回有效结果，火山视觉 Caption 返回 60 字符（约 13.94 s），本地 Cross-Encoder 缓存预热约 11.20 s。完整默认验证在主动清空外部禁用标志后仍通过 Ruff、398 个 pytest、sdist/wheel build 和 4 个离线 E2E；测试进程会隔离宿主真实服务变量，live 请求仍只由显式验证脚本发起。

2026-09-02 已按当前阿里云百炼 `qwen3.7-text-embedding`（1024 维）重新建立真实 PDF 基线。7 份 PDF 共 56 chunks、18 个用例：初始 `0.7/0.3` 融合权重关闭重排时 Hit@3/MRR/source coverage 为 `0.5556/0.4815/0.6667`，启用本地 `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` 后为 `0.7222/0.7222/0.8667`，暴露两个公式问题未命中。2026-09-03 根因诊断确认公式正文已正确解析，但正确 chunk 仅由 Sparse 召回并在偏 Dense 融合时被排除在 Top-M 外；将当前模型配置改为 `0.5/0.5` 后，完整基线达到 Hit@3 `0.8333`、MRR `0.7963`、正例 source coverage `1.0`，15/15 正例全部命中且无 rerank fallback。

Dense confidence 的正例最低 `0.49345` 与负例最高 `0.50195` 重叠，不能继续用单一 Dense 阈值消除医疗负例误答；CrossEncoder 的正例最低分 `-1.0549` 与负例最高分 `-4.2918` 则明显分离。因此当前配置保留 `no_answer.min_score=0.45`，并增加模型专属的 `no_answer.min_rerank_score=-3.0`。该阈值只在实际存在 `rerank_score` 时应用，RRF fallback 不受影响；最终 15/15 正例可回答、3/3 难负例拒答，answerability accuracy 为 `1.0`。两项阈值都依赖当前模型与语料，替换 embedding/reranker 或扩充语料后必须重新校准。

同日已将 7 份 PDF 文本正式摄取到本地 Qdrant 集合 `agent-mini-qwen37-text-1024-v1`：Qdrant、BM25 和 manifest 均为 56 条/7 份文档。该次摄取显式关闭 Vision 与 LLM，因此没有向火山发送 PDF 图片或生成回答。Windows CLI JSON 输出现会在 GBK 无法表示字符时自动使用 Unicode 转义；一次性 `scripts/query.py` 会等待本地 CrossEncoder 预热后再查询，避免进程每次都在 `warming_up` 阶段回退 RRF。当前实机冷启动约 95 秒，常驻 MCP/Dashboard 仍保留后台预热和可用性优先的 RRF 回退策略。

本次收口验证执行 `scripts/verify.ps1 -SkipInstall`，Ruff check/format、403 个 pytest、sdist/wheel build 和 4 个离线 E2E 全部通过。

2026-09-03 P1 质量修复后的完整验证再次通过：Ruff check/format、406 个 pytest、sdist/wheel build 和 4 个离线 E2E。

同日完成 OpenAI-compatible Embedding 瞬时故障加固：默认对 timeout、连接异常、HTTP 408/429/5xx 最多额外重试 2 次并按 1s/2s 退避，永久性 4xx 与响应契约错误立即失败。当前阿里云 `qwen3.7-text-embedding` live smoke 返回 1 个 1024 维向量，约 3.88 秒；完整验证通过 Ruff、413 个 pytest、sdist/wheel build 和 4 个离线 E2E。

同日完成真实视觉 Caption 九图工程基线：9/9 请求成功，概念覆盖率 `0.7000`、整例通过率 `0.5556`，平均/P95 延迟 `28.34/53.55 s`，总 usage 为 `18,176 tokens`。该结果证明批量调用和 usage 采集可用，同时暴露当前图表概念识别和尾延迟仍需优化。收口验证通过 Ruff（149 files）、419 个 pytest、sdist/wheel build 和 4 个离线 E2E。

同日完成公开 PDF 真实检索基线：MMLLongBench-Doc 的 2 份 PDF 共 76 chunks、13 个用例，Hit@3/MRR/source coverage 为 `0.9231/0.9231/0.9231`，no-answer accuracy 为 `0.7692`；FinanceBench 的 2 份 PDF 共 1,816 chunks、5 个用例，对应指标为 `0.8000/0.8000/0.8000/0.8000`。合并 18 个用例为 Hit@3/MRR/source coverage `0.8889/0.8889/0.8889`、no-answer accuracy `0.7778`。18/18 条 trace 均为 CrossEncoder `ready`，没有 fallback、超时或错误；正式集合仍保持 56 points，公开数据分别写入独立 Qdrant collection。这里的 hit/MRR 只按来源文件匹配，不能替代答案证据或最终回答正确率。

同日完成 MarkItDown/PyMuPDF 隔离 A/B：PyMuPDF 的 MMLLongBench 为 96 chunks，Hit@3/MRR/no-answer 与 MarkItDown 相同，page hit/MRR 从 `0/0` 提升到 `0.8182/0.5606`；FinanceBench 为 2,056 chunks，来源级指标与拒答准确率保持 `0.8`，page hit/MRR 为 `0.2/0.1`，但 evidence recall 从 `0.3528` 降至 `0.2989`。四份 PDF 的纯解析探针中 PyMuPDF 约快 12 倍且能保留物理页边界，但不保留 MarkItDown 的 Markdown 表格管道结构。因此默认继续使用 MarkItDown；页码优先的叙述型文档可显式选择 PyMuPDF，复杂财务表格仍优先 MarkItDown。FinanceBench 证据文本在 golden 指定物理页可完整离线匹配，低 page hit 属于检索排序问题，不是页码偏移。

2026-09-04 完成实验性 hybrid 解析器与真实隔离 A/B。MMLLongBench 为 77 chunks，来源 Hit@3/MRR/no-answer 与默认模式保持 `0.9231/0.9231/0.7692`，page hit/MRR 为 `0.8182/0.7121`，页级 MRR 高于纯 PyMuPDF 的 `0.5606`；FinanceBench 为 1,825 chunks，来源 Hit@3/MRR/no-answer 均为 `0.8`，原始单值页码口径的 page hit/MRR 为 `0/0`、evidence recall 为 `0.2819`，后续跨页与来源修复将页指标修正为 `0.2/0.2`。离线证据核对确认黄金证据仍存在于 60、58、27、25 等目标页附近，主要瓶颈是候选召回/排序而非正文丢失。hybrid 因此保持 opt-in，不替换默认 MarkItDown。本轮实机还暴露并修复了新 Qdrant collection 首次 upsert 前未建库、以及缺失 collection 上事务补偿删除不幂等的问题。独立复核补充了两个子解析结果的质量检查：异常或不可用文本都能安全单侧降级。最终完整离线验证通过 Ruff、469 个 pytest、sdist/wheel build 和 4 个离线 E2E。

同日新增 `reranker.fusion_rank_weight` 并修复真实 PDF baseline 未透传 retrieval/reranker 参数的问题。只读现有 56-chunk 正式索引的同口径复测确认：当前 `candidate_multiplier=3`、`fusion_rank_weight=0.0` 的 Hit@3/MRR/正例 source coverage 为 `0.8333/0.7963/1.0`，answerability accuracy 为 `1.0`；实验性 `20/1.0` 分别退化为 `0.4444/0.4444/0.5333/0.8333`，因此本地正式参数保持不变。该复测只向阿里云发送固定测试问题并只读既有索引，没有重新外发 PDF 正文、调用 LLM/视觉或改写 Qdrant。

公开样本暴露了阈值外推边界：两个正例被 `min_rerank_score=-3.0` 拒绝（MML `-3.0318`、Finance `-5.8116`），同时 MML 的两个难负例因与正文高度相似而被放行（`1.6995/1.1555`）。因此不直接下调生产阈值；后续应增加 chunk/page 级证据标注与更多语义负例，再评估分数据域阈值或独立 answerability verifier。本轮实现与记录后的完整离线验证通过 Ruff check/format、457 个 pytest、sdist/wheel build 和 4 个离线 E2E。

</details>

---

## 阶段 I 专项：FastAPI + Vue 3 + TypeScript 可观测 Web 全栈工作台

在完整保留既有核心链路、零运行时强依赖（`pyproject.toml` 核心 `dependencies = []`）与 Streamlit 管理台的前提下，项目新增轻量 FastAPI 后端适配层（`src/agent_mini/web_api/`）与基于 Vue 3 + TypeScript + Vite + Pinia + `pdfjs-dist` 的现代 Web 工作台（`frontend/`）。

### 1. 安装可选依赖与构建前端

```powershell
# 安装 Python Web 可选依赖组（FastAPI / Uvicorn / python-multipart / httpx）
.\.venv\Scripts\python.exe -m pip install -e ".[dev,pdf,web]"

# 安装前端依赖并执行类型检查与生产构建（产物输出至 frontend/dist）
cd frontend
npm install
npm run typecheck
npm run build
cd ..
```

### 2. 初始化多页演示 PDF 与离线评估集

```powershell
.\.venv\Scripts\python.exe scripts\seed_demo_docs.py
```

该脚本会使用 PyMuPDF 生成两份多页含表格的技术演示 PDF（`agent_mini_architecture_guide.pdf` 与 `pdf_parsing_and_evaluation_handbook.pdf`），以物理页码模式摄取到本地 `default` 集合，并写出配套离线测试集 `data/golden/web_demo.jsonl`，开箱即可体验 PDF 物理页点击跳转与离线评测。

### 3. 一键启动 Web 工作台

```powershell
# 开发联调模式（FastAPI :8000 + Vite :5173，首次可加 -SeedDemo 自动生成演示数据）
powershell -ExecutionPolicy Bypass -File scripts\run_web.ps1 -Mode dev -SeedDemo

# 单进程生产模式（FastAPI 自动托管 frontend/dist 静态资源，单端口访问 :8000）
powershell -ExecutionPolicy Bypass -File scripts\run_web.ps1 -Mode prod

# 公网只读演示模式（锁定所有写操作与外部付费评测，返回结构化 403）
powershell -ExecutionPolicy Bypass -File scripts\run_web.ps1 -Mode prod -DemoReadOnly
```

也可直接通过 Python 入口启动后端：

```powershell
$env:AGENT_MINI_DEMO_READONLY = "true"
.\.venv\Scripts\python.exe scripts\start_web_api.py --host 0.0.0.0 --port 8000 --demo-readonly
```

### 4. 公网只读演示模式（`AGENT_MINI_DEMO_READONLY=true`）

- **开放能力**：系统总览（`/api/overview`）、文档与分块浏览（`/api/documents`）、已注册文档的 PDF 预览（`/api/documents/{id}/pdf`，严格拒绝非 PDF 与任意路径穿越）、同步与 SSE 流式问答（`/api/query`、`/api/query/stream`）、Query/Ingestion Trace 查询（`/api/traces/*`）、MCP JSON-RPC 2.0 在线调试（`/api/mcp/rpc`）、只读对账（`POST /api/maintenance/reconcile` 且 `repair=false`）以及离线轻量评测（`quality_provider=none`）。
- **锁定能力**：上传 PDF、触发摄取、删除文档、重建索引、`reconcile(repair=true)`、WAL 恢复与外部付费质量评测（`ragas`/`deepeval`）统一返回 HTTP `403`：
  ```json
  {
    "status": "forbidden",
    "code": "demo_readonly_mode",
    "message": "当前为公网只读演示环境，写操作已锁定"
  }
  ```

### 5. 六大前端工作台模块

1. **溯源问答与 PDF 联动工作台（`/`）**：原生 `fetch + ReadableStream` 自研多事件 SSE 状态机（`stage` / `agent_step` / `results` / `answer_delta` / `verification`）与 `AbortController` 中断控制，支持「单跳 / 多跳 Agentic」一键切换、实时流式工具轨迹时间线（点击命中胶囊直跳 PDF）、离线证据摘要或 LLM 回答的**句级引证核验**（默认干净阅读 + 一键「核验透视」+ 点击任意句子精准定位右侧 PDF 物理页并标黄原文），以及基于 `pdfjs-dist` 的离线 PDF 渲染、分块抽屉、快捷键与 Pointer Events 可拖拽持久化双栏。
2. **检索链路可观测面板（`/traces`）**：阶段耗时瀑布图（覆盖标准阶段与 `agent_plan` / `agent_search` / `agent_expand` / `claim_verify`）+ Dense / BM25 / RRF / Rerank 排名跃迁对比矩阵 + Cross-Encoder `warming_up` 非阻塞回退提示 + JSONL 损坏行容错告警。
3. **文档库与摄取中心（`/documents`）**：Collection 筛选、解析器徽章（`markitdown` / `pymupdf` / `hybrid` 物理页映射统计）、分块检视器、PDF 拖拽上传（只读模式自动锁定）与摄取 Trace。
4. **多存储一致性对账与崩溃恢复看板（`/consistency`）**：可视化呈现 SQLite、IndexManifest、Vector Store 与 BM25 四方对齐健康度，提供 Reconcile 对账、Repair 修复与 WAL 挂起事务恢复。
5. **MCP JSON-RPC 2.0 协议沙盒（`/mcp`）**：按「只读工具 (Tools)」「数据资源 (Resources)」「提示词模板 (Prompts)」「协议握手与边界」四类分组内置完整交互模板，实时对比原始 JSON-RPC、Markdown 渲染与 `structuredContent`。
6. **评测基准与调参对比看板（`/evaluation`）**：支持选择本地基准集（含 67 题中文技术集与 14 题跨文档多跳专项集）运行离线评测；内置 5 项内存级临时调参抽屉（融合权重、拒答门槛、初筛放大倍数、本地精排开关、单跳/Agentic 多跳模式与步数上限，缺依赖时自动置灰）、本地跑分留存、A/B 指标/耗时/逐题差异对比、原生 SVG「准度 vs 纯耗时」帕累托甜点散点图（7 项纵轴指标含来源覆盖与句级核验），以及一键导出 Markdown 实验报告。

