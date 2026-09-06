# FinanceBench 固定候选校准

本文档记录 2026-09-05 起的 M2 财务检索校准流程、实测结果与上线决策。所有 `data/benchmarks/` 产物和 `config/*.local.yaml` 均保持本机忽略，不进入 Git。2026-09-06 的候选选择离线验收见末节；之前的索引克隆与捕获命令仅为历史记录，本轮没有执行。

## 已完成范围

- 从 5 条 FinanceBench 原始正例构造 20 条校准用例：5 条原问、5 条确定性改写、10 条难负例。
- 固定一次检索候选后，离线比较 Fusion 与 CrossEncoder，避免不同请求时的候选漂移污染 A/B。
- 新增自动验收门，同时检查正例证据召回、页码命中、MRR、P95 延迟和正负分数可分性。
- 从只读 Qdrant collection `public-financebench-hybrid-v1` 克隆已有向量到隔离目标 `public-financebench-hybrid-pages-v2`，本地补齐 `pages` 并重建 BM25/manifest；不重新调用 Embedding、LLM 或视觉服务处理 PDF。
- LLM reranker 对无效格式增加一次严格纠错重试；第二次仍未完整、唯一地返回全部候选 ID 时继续失败并由运行管线回退。

## 本机产物

- 校准集：`data/benchmarks/financebench/calibration-golden.jsonl`
- Top-20 固定候选：`data/benchmarks/financebench/candidate-snapshot-hybrid-pages.jsonl`
- 生产形态 Top-8 固定候选：`data/benchmarks/financebench/candidate-snapshot-hybrid-pages-top8.jsonl`
- Top-20 本地报告：`data/benchmarks/financebench/reranker-bakeoff-hybrid-pages.json`
- Top-8 本地报告：`data/benchmarks/financebench/reranker-bakeoff-hybrid-pages-top8-local.json`
- Top-8 验收结论：`data/benchmarks/financebench/reranker-acceptance-hybrid-pages-top8-local.json`
- Hybrid 运行目录：`data/benchmarks/financebench/runtime-hybrid-pages/`

## 可复现命令

生成校准集：

```powershell
python scripts/prepare_finance_calibration.py `
  --source data/benchmarks/financebench/retrieval-golden.jsonl `
  --output data/benchmarks/financebench/calibration-golden.jsonl
```

安全克隆既有 Hybrid 向量并重建本地状态：

```powershell
python scripts/rebuild_qdrant_index.py `
  --source-collection public-financebench-hybrid-v1 `
  --settings config/settings.finance-hybrid.local.yaml `
  --env-file .env
```

捕获固定候选：

```powershell
python scripts/evaluate_finance_rerankers.py capture `
  --golden data/benchmarks/financebench/calibration-golden.jsonl `
  --snapshot data/benchmarks/financebench/candidate-snapshot-hybrid-pages.jsonl `
  --settings config/settings.finance-hybrid.local.yaml `
  --env-file .env `
  --candidate-limit 20
```

本地 A/B 与验收：

```powershell
python scripts/evaluate_finance_rerankers.py evaluate `
  --snapshot data/benchmarks/financebench/candidate-snapshot-hybrid-pages-top8.jsonl `
  --output data/benchmarks/financebench/reranker-bakeoff-hybrid-pages-top8-local.json `
  --top-k 3 `
  --cross-encoder-model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1

python scripts/assess_finance_rerankers.py `
  --report data/benchmarks/financebench/reranker-bakeoff-hybrid-pages-top8-local.json `
  --output data/benchmarks/financebench/reranker-acceptance-hybrid-pages-top8-local.json `
  --current-threshold -3.0 `
  --max-p95-ms 3000
```

## 实测结果

索引一致性：源/目标 Qdrant 均为 1,825 点，BM25 为 1,825 条，manifest 为 2 份，pending WAL 为 0；1,825 条目标 payload 均补有 `pages`。

Top-8 正例指标如下：

| 策略 | evidence recall | page hit | MRR | P95 |
| --- | ---: | ---: | ---: | ---: |
| Fusion | 0.5176 | 0.20 | 0.75 | 约 0 ms |
| MMARCO CrossEncoder | 0.4657 | 0.10 | 0.95 | 1163 ms |

CrossEncoder 提升了 MRR，但证据召回和页面命中均退化，未通过排序验收。其正例最低分为 `-6.9509`，负例最高分为 `6.2054`，无法得到无重叠阈值。现有 `-3.0` 下正例召回为 `0.9`、负例拒答率为 `0.0`、平衡准确率为 `0.45`，因此不改生产阈值、不切换 reranker。

PPNE 目标页在 Fusion Top-20 中排第 12，超出生产 `top_m=8`；MMARCO 看满 20 条时可提升到第 4，但仍未进入 Top-3。后续应先优化表格/财务候选召回，再评估财务专用 reranker；不应继续放宽全局阈值。

## LLM 对照边界

火山 LLM 短 smoke 正常。列表式精排先暴露 20 秒超时，隔离评估配置提升为 60 秒后又出现非确定性返回格式错误，现已增加一次严格纠错重试。完整候选片段出境未获得明确授权，因此最终 LLM A/B 未继续执行，不能声明其质量通过。

## 2026-09-06 财务期间候选选择（M2）

结论：selector 独立验收通过；selector + 现有 MMARCO 联合链路未通过上线门，本机配置保持不变，profile 继续关闭。下一个任务是财务/表格 reranker 评估及负例扩充。

### 配置与 Trace

```yaml
retrieval:
  candidate_selection_profile: none  # none | finance_period，默认关闭
  candidate_selection_collections: ""  # 显式 collection 白名单，默认空
```

`finance_period` 仅在请求显式携带白名单 collection 时生效。无年份、多年份或没有来源年份匹配时原样回退；有匹配时按年份亲和及 `0.25/(60+fusion_rank)+0.75/(60+sparse_rank)` 重排完整候选，不做硬过滤。该 profile 的最小检索池为 15，`candidate_multiplier=3` 和实际送入 CrossEncoder 的 `top_m=8` 不变。

Query Trace 的 `candidate_selection` details 包含 `profile`、`applied`、`reason`、`query_year`、`input_count`、`matched_count`、`minimum_pool` 和 `rankings`。每条 ranking 包含 `chunk_id`、`fusion_rank`、`sparse_rank`、`selected_rank`、`year_match`。精排失败时沿用选择后的完整候选顺序。

### 固定输入及复现命令

本次实验在 Python 3.11.7 虚拟环境下执行。输入快照为 20 条校准用例（10 正例、10 难负例），每例原始 Top-20 仅截取前 15 条后选择，最终 Top-3。只读取 `data/benchmarks/financebench/candidate-snapshot-hybrid-pages.jsonl`，SHA256 为 `B69F6529DD868963760A3A95EB0D5628AD4AA593C67DFE80E0E09D4CF3687ACB`。

以下命令在仓库根目录执行；输出写入受忽略的 `data/` 目录，不重新检索，不读取本机服务配置，也不下载模型。第二组报告的 `fusion` 字段代表 selector-only baseline，两个策略使用同一个已转换 snapshot。

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'

.\.venv\Scripts\python.exe scripts/evaluate_finance_rerankers.py evaluate --snapshot data/benchmarks/financebench/candidate-snapshot-hybrid-pages.jsonl --output data/benchmarks/financebench/candidate-selection-only.json --candidate-selection-profile finance_period --candidate-pool 15 --rank-constant 60 --top-k 3

.\.venv\Scripts\python.exe scripts/evaluate_finance_rerankers.py evaluate --snapshot data/benchmarks/financebench/candidate-snapshot-hybrid-pages.jsonl --output data/benchmarks/financebench/candidate-selection-cross-encoder.json --candidate-selection-profile finance_period --candidate-pool 15 --rank-constant 60 --top-k 3 --cross-encoder-model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1

.\.venv\Scripts\python.exe scripts/assess_finance_rerankers.py --report data/benchmarks/financebench/candidate-selection-cross-encoder.json --output data/benchmarks/financebench/candidate-selection-acceptance.json --current-threshold -3.0 --max-p95-ms 3000
```

CrossEncoder 使用已有缓存、默认 `max_length=512`，评估路径固定 `rerank_top_m=8`；不使用 `--include-llm`。未调用外部 Embedding、LLM、Vision、模型下载或 Qdrant 写入。

### 实测与部署门

质量均按 10 条正例计算，延迟按全部 20 例计算。MRR 是既有来源/块级指标，不能代替页码或证据指标；CLI 总体 MRR 包括 10 条负例，分别为 `0.5/0.475`，不作为下表正例 MRR。

| 策略 | evidence text recall | page hit | MRR | page MRR | PPNE 原问/改写 page rank | 平均/P95 ms |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| selector-only（独立运行） | 0.6025238143100345 | 0.6 | 1.0 | 0.38333333333333336 | 2 / 3 | 0.0005499969120137393 / 0.0009999785106629133 |
| selector + MMARCO | 0.4732342684507923 | 0.3 | 0.95 | 0.11666666666666665 | 3 / null（改写未进 Top-3） | 778.9317100017797 / 942.543699988164 |

联合报告内 selector baseline 的质量与独立运行完全一致，平均/P95 为 `0.0007149967132136226/0.001600012183189392 ms`。计时从已转换候选读取后开始，排除 selector 转换、检索、模型加载和指标计算；近零 baseline 时间不代表选择算法或端到端延迟，CrossEncoder 时间也不是冷启动 SLA。

- selector 门：page hit `0.6 >= 0.60`、evidence recall `0.6025238143100345 >= 0.60`，两条 PPNE page rank `2/3 <= 3`，全部通过。
- 联合排序门：相对同候选 selector baseline，evidence/page/MRR 均下降；`ranking_gate=false`。改写 PPNE 在 Top-3 中缺页；`null` 不代表已测得完整序列的具体排名。
- 联合延迟门：P95 `942.543699988164 <= 3000 ms`，`latency_gate=true`。
- 联合 answerability 门：`positive_min=-4.674201488494873`、`negative_max=6.205390930175781`，`status=not_separable`、校准 `recommended_threshold=null`，`answerability_gate=false`。当前 `-3.0` 下正例保留率 `0.9`、负例拒答率 `0.0`、平衡准确率 `0.45`；原问 PPNE 的 Top-1 分数低于当前阈值。
- 最终 `accepted_strategies=[]`，失败原因为 `ranking_regression`、`answerability_not_separable`。验收报告因否决而保留原阈值 `-3.0`，这不是新的校准推荐。

保持 `config/settings.volcengine.local.yaml`、默认 `none`/空白名单、`top_m=8`、`candidate_multiplier=3` 及所有 no-answer 阈值不变。回滚只需 `candidate_selection_profile: none`，不需要重建索引。单独 selector 通过不构成启用联合生产链路的理由。

### 验证与剩余风险

在项目 Python 3.11.7 虚拟环境下运行完整验证：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/verify.ps1
```

最终 exit 0：Ruff check/format 通过（178 files）、560 pytest passed（22.78 s）、非隔离 sdist/wheel build 通过、4 个离线 E2E passed（3.85 s）；无 lockfile 的依赖安装为预期 `SKIP`。`git diff --check` 作为提交前卫生检查另行运行。

剩余风险：证据 recall 仅略高于 selector 门，10 正例来自 5 原问及其确定性改写，样本相关且规模小；文件名年份可能不等于财务期间；缺失年份、比较多年度和语义负例仍需补充。词元覆盖不证明最终答案正确。下一任务优先评估财务/表格 reranker 与更广泛业务 golden，保持模型、候选、拒答校准的边界，不放宽全局阈值。
