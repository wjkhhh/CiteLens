// 功能：提供多轮评测实验的帕累托甜点前沿计算，以及一键导出 Markdown 评测 / A/B 对比报告的纯函数工具。
import {
  formatDurationMs,
  formatRunParamsShort,
  type EvalComparisonReport,
  type EvalRunRecord,
} from '@/utils/evalHistory'

export interface TradeoffPoint {
  id: string
  runNumber: number
  latencyMs: number
  score: number
}

const SCORE_EPS = 1e-4

/**
 * 计算「低耗时 + 高得分」维度的帕累托最优前沿（不被任何其他实验同时在速度和准度上碾压）。
 * 对耗时引入温和的相对抖动容差（10%，上限 500 ms），避免毫秒级 CPU 波动把低分方案误判为甜点。
 */
export function computeParetoFrontierIds(points: TradeoffPoint[]): Set<string> {
  const valid = points.filter(
    (p) => Number.isFinite(p.latencyMs) && p.latencyMs >= 0 && Number.isFinite(p.score),
  )
  const frontier = new Set<string>()
  for (const cand of valid) {
    const latencyTol = Math.max(20, Math.min(500, cand.latencyMs * 0.1))
    const dominated = valid.some((other) => {
      if (other.id === cand.id) return false
      const noWorseLatency = other.latencyMs <= cand.latencyMs + latencyTol
      const noWorseScore = other.score >= cand.score - SCORE_EPS
      const strictlyBetter =
        other.latencyMs < cand.latencyMs - latencyTol || other.score > cand.score + SCORE_EPS
      return noWorseLatency && noWorseScore && strictlyBetter
    })
    if (!dominated) {
      frontier.add(cand.id)
    }
  }
  return frontier
}

function pct(val: number | undefined): string {
  return typeof val === 'number' ? `${(val * 100).toFixed(1)}%` : '—'
}

function escapePipe(text: string): string {
  return text.replace(/\|/g, '\\|').replace(/\r?\n/g, ' ')
}

export interface BuildReportOptions {
  datasetName: string
  runs: EvalRunRecord[]
  activeRun: EvalRunRecord | null
  comparison: EvalComparisonReport | null
}

/**
 * 生成结构清晰、可直接粘贴到文档或评审记录中的 Markdown 离线评测报告。
 */
export function buildEvaluationMarkdownReport(options: BuildReportOptions): string {
  const { datasetName, runs, activeRun, comparison } = options
  const lines: string[] = []
  const nowStr = new Date().toLocaleString('zh-CN', { hour12: false })

  if (comparison) {
    const base = comparison.baseline
    const cand = comparison.candidate
    lines.push(`# 离线评测 A/B 对比报告 · ${datasetName}`)
    lines.push('')
    lines.push(`- 导出时间：${nowStr}`)
    lines.push(
      `- 基线 A：\`#${base.runNumber}\` ${formatRunParamsShort(base.params)}（纯耗时 ${formatDurationMs(base.summary.timing?.eval_ms)}）`,
    )
    lines.push(
      `- 对比 B：\`#${cand.runNumber}\` ${formatRunParamsShort(cand.params)}（纯耗时 ${formatDurationMs(cand.summary.timing?.eval_ms)}）`,
    )
    if (comparison.paramDiffs.length) {
      lines.push(`- 参数变化：${comparison.paramDiffs.join('；')}`)
    }
    if (comparison.timingDiff) {
      lines.push(`- 耗时变化：${comparison.timingDiff.summaryText}`)
    }
    lines.push(
      `- 逐题结论（共 ${cand.summary.case_count} 题）：变好 **${comparison.improvedCount}** 题 · 退化 **${comparison.regressedCount}** 题 · 互有涨跌 **${comparison.mixedCount}** 题 · 无变化 **${comparison.unchangedCount}** 题`,
    )
    lines.push('')
    lines.push('## 核心指标对比')
    lines.push('')
    lines.push('| 指标 | 基线 A | 对比 B | 变化 (B - A) |')
    lines.push('| :--- | :---: | :---: | :---: |')

    const metricRows: Array<[string, string]> = [
      ['hit', `找对资料的比例 (Hit@${cand.params.top_k})`],
      ['mrr', '正确结果排得有多靠前 (MRR)'],
      ['source_coverage', '参考文档找全了吗 (来源覆盖)'],
      ['page_hit', 'PDF 页码定得准不准 (Page Hit)'],
      ['no_answer_correct', '该答就答 / 该拒答就拒答 (拒答判定)'],
      ['evidence_text_recall', '关键证据原文覆盖度 (证据召回)'],
      ['claim_grounded_rate', '回答句级引证核验率 (句级核验)'],
    ]
    for (const [key, label] of metricRows) {
      const diff = comparison.metricDiffs[key]
      if (!diff) continue
      lines.push(
        `| ${label} | ${pct(diff.baseline)} | ${pct(diff.candidate)} | ${diff.deltaPctText} |`,
      )
    }

    const changedCases = comparison.caseDiffs.filter((c) => c.status !== 'unchanged')
    if (changedCases.length) {
      lines.push('')
      lines.push(`## 有变化的题目明细（共 ${changedCases.length} 题）`)
      lines.push('')
      lines.push('| # | 测试问题 | 结论 | 具体变化（A → B） |')
      lines.push('| :---: | :--- | :---: | :--- |')
      for (const row of changedCases) {
        const statusText =
          row.status === 'improved' ? '变好' : row.status === 'regressed' ? '退化' : '互有涨跌'
        lines.push(
          `| ${row.index} | ${escapePipe(row.query)} | ${statusText} | ${escapePipe(row.changes.join('；'))} |`,
        )
      }
    }
  } else if (activeRun) {
    lines.push(`# 离线评测报告 · ${datasetName}`)
    lines.push('')
    lines.push(`- 导出时间：${nowStr}`)
    lines.push(`- 当前轮次：\`#${activeRun.runNumber}\`（共 ${activeRun.summary.case_count} 题）`)
    lines.push(`- 生效参数：${formatRunParamsShort(activeRun.params)}`)
    if (activeRun.summary.timing) {
      const warmNote =
        activeRun.summary.timing.warmup_ms > 5
          ? `（另含首次预热 ${formatDurationMs(activeRun.summary.timing.warmup_ms)}）`
          : ''
      lines.push(`- 评测耗时：${formatDurationMs(activeRun.summary.timing.eval_ms)}${warmNote}`)
    }
    lines.push('')
    lines.push('## 核心指标汇总')
    lines.push('')
    lines.push('| 指标 | 得分 |')
    lines.push('| :--- | :---: |')
    const avg = activeRun.summary.averages
    lines.push(`| 找对资料的比例 (Hit@${activeRun.params.top_k}) | ${pct(avg.hit)} |`)
    lines.push(`| 正确结果排得有多靠前 (MRR) | ${pct(avg.mrr)} |`)
    lines.push(`| 参考文档找全了吗 (来源覆盖) | ${pct(avg.source_coverage)} |`)
    lines.push(`| PDF 页码定得准不准 (Page Hit) | ${pct(avg.page_hit)} |`)
    lines.push(`| 该答就答 / 该拒答就拒答 (拒答判定) | ${pct(avg.no_answer_correct)} |`)
    lines.push(`| 关键证据原文覆盖度 (证据召回) | ${pct(avg.evidence_text_recall)} |`)
    if (typeof avg.claim_grounded_rate === 'number') {
      lines.push(`| 回答句级引证核验率 (句级核验) | ${pct(avg.claim_grounded_rate)} |`)
    }
  }

  if (runs.length >= 2) {
    lines.push('')
    lines.push(`## 近期多轮实验总览（共 ${runs.length} 轮）`)
    lines.push('')
    lines.push('| 轮次 | 生效参数 | Hit@K | MRR | 页码命中 | 拒答判定 | 证据覆盖 | 纯耗时 |')
    lines.push('| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |')
    for (const run of runs) {
      const avg = run.summary.averages
      lines.push(
        `| #${run.runNumber} | ${escapePipe(formatRunParamsShort(run.params))} | ${pct(avg.hit)} | ${pct(avg.mrr)} | ${pct(avg.page_hit)} | ${pct(avg.no_answer_correct)} | ${pct(avg.evidence_text_recall)} | ${formatDurationMs(run.summary.timing?.eval_ms)} |`,
      )
    }
  }

  return `${lines.join('\n')}\n`
}
