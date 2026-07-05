# 验收标准

本文档定义项目任务完成时必须满足的验收条件。当前验收重点是 Python RAG MCP Server 的 MVP 闭环；M1/M2/M3 扩展项在进入对应阶段后再提升为必验项。

## 1. 总体验收

- [ ] 需求已记录在 `docs/SPEC.md`。
- [ ] 暂不实现但值得保留的优化项已记录在 `docs/OPTIMIZATION_BACKLOG.md`。
- [ ] 实施步骤已记录或更新在 `docs/IMPLEMENTATION_PLAN.md`。
- [ ] 可运行一键验证脚本 `scripts/verify.ps1`。
- [ ] 暂未配置的验证项会输出 `SKIP`，不会造成误失败。
- [ ] 最终交付说明包含变更摘要、验证结果和已知风险。

## 2. MVP 功能验收

- [ ] Python 工程结构可导入，基础包、配置加载和测试目录存在。
- [ ] 可摄取一个样例 PDF，并产出 canonical Markdown 或明确失败原因。
- [ ] Chunk 保留 `source`、`page` 或等价定位、`chunk_index`、offset、metadata。
- [ ] 相同文件重复摄取时能基于 SHA256 跳过或幂等更新。
- [ ] Dense 索引写入 Chroma，Sparse 索引写入 BM25，本地摄取历史写入 SQLite。
- [ ] `scripts/query.py` 能返回 Top-K chunks、scores 和 citations。
- [ ] `query_knowledge_hub` 能通过 MCP Stdio 被调用，返回 Markdown + structured citations。
- [ ] 无满足阈值的 citation 时，返回明确 no-answer，而不是生成确定性回答。
- [ ] Query 和 Ingestion 至少写入 JSONL trace，包含阶段名、耗时、method 和错误/fallback 信息。

## 3. MCP 协议验收

- [ ] Server 支持 `initialize`、`tools/list`、`tools/call` 的最小调用路径。
- [ ] 子进程测试证明 stdout 只包含合法 JSON-RPC 消息。
- [ ] 普通日志、调试信息和错误堆栈只能输出到 stderr 或日志文件。
- [ ] Tool 错误返回遵循 MCP/JSON-RPC 错误结构，不直接污染 stdout。

## 4. RAG 质量验收

- [ ] golden test set 至少包含 answerable 和 unanswerable 两类问题。
- [ ] 轻量评估输出 hit@k、MRR、citation coverage、no-answer accuracy。
- [ ] citations 能回溯到原文 source、chunk id、页码或等价定位。
- [ ] 检索阈值、`min_sources`、`citation_required` 可配置。

## 5. 质量验收

- [ ] 代码结构清晰，符合项目既有约定。
- [ ] 没有无关重构、无关格式化或临时调试代码。
- [ ] 关键逻辑有测试或可替代的验证说明。
- [ ] 错误信息便于定位问题。
- [ ] API Key、endpoint 等敏感配置不写入代码或测试快照。

## 6. 自动化验证

在 PowerShell 中运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/verify.ps1
```

期望结果：

- [ ] lint 阶段通过或明确跳过。
- [ ] test 阶段通过或明确跳过。
- [ ] build 阶段通过或明确跳过。
- [ ] e2e 阶段通过或明确跳过。

进入 Python MVP 后，验证脚本应优先接入：

- [ ] `ruff check .`
- [ ] `ruff format --check .`
- [ ] `pytest`
- [ ] MCP 子进程协议测试。
- [ ] 最小 ingest/query/evaluate 冒烟测试。

## 7. M1/M2 扩展验收触发条件

以下内容当前不是 MVP 必验项，进入对应阶段后再启用：

- [ ] M1：PDF fallback 解析器和解析质量基准。
- [ ] M1：`DocumentManager` / `IndexManifest` / `reconcile` 跨存储一致性能力。
- [ ] M2：Streamlit Dashboard 六页面可启动、可渲染、可读取 trace。
- [ ] M2：Rerank provider 超时和 fallback。
- [ ] M2：Ragas/DeepEval optional evaluator。
- [ ] M2：Image Caption 独立字段、可配置拼接和图片引用返回。

## 8. 文档验收

- [ ] 新增行为或约束已写入相关文档。
- [ ] 环境变量、命令和运行方式已说明。
- [ ] 剩余 TODO 明确，不影响当前交付使用。
- [ ] 暂缓实现的架构建议已写入 `docs/OPTIMIZATION_BACKLOG.md`，并说明适合修改的阶段。

## 9. 发布 / 合并前验收

- [ ] 工作区无意外文件。
- [ ] 验证命令已运行并记录结果。
- [ ] 已知问题已列出。
- [ ] 后续任务建议已列出。
