# FinanceBench 固定候选校准

本文档记录 2026-09-05 的 M2 财务检索校准流程、实测结果与上线决策。所有 `data/benchmarks/` 产物和 `config/*.local.yaml` 均保持本机忽略，不进入 Git。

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
