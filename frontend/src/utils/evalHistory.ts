// 功能：提供离线评测历史本地持久化存储及两次跑分（A/B）的指标涨跌与逐题差异对比算法。
import type {
  EvaluationCaseResult,
  EvaluationRetrievalParams,
  EvaluationSummaryPayload,
} from '@/types/api'

export const EVAL_HISTORY_STORAGE_KEY = 'agent-mini-eval-history-v1'
export const MAX_EVAL_HISTORY = 10

export interface EvalRunRecord {
  id: string
  runNumber: number
  createdAt: string
  datasetPath: string
  datasetName: string
  params: EvaluationRetrievalParams
  summary: EvaluationSummaryPayload
}

export interface MetricDiffItem {
  key: string
  baseline: number
  candidate: number
  delta: number
  deltaPctText: string
  direction: 'up' | 'down' | 'flat'
}

export type CaseDiffStatus = 'improved' | 'regressed' | 'mixed' | 'unchanged'

export interface CaseDiffItem {
  index: number
  query: string
  baseline: EvaluationCaseResult | null
  candidate: EvaluationCaseResult
  status: CaseDiffStatus
  changes: string[]
}

export interface TimingDiffItem {
  baselineMs: number
  candidateMs: number
  deltaMs: number
  deltaText: string
  direction: 'faster' | 'slower' | 'flat'
  summaryText: string
}

export interface EvalComparisonReport {
  baseline: EvalRunRecord
  candidate: EvalRunRecord
  metricDiffs: Record<string, MetricDiffItem>
  caseDiffs: CaseDiffItem[]
  improvedCount: number
  regressedCount: number
  mixedCount: number
  unchangedCount: number
  paramDiffs: string[]
  timingDiff: TimingDiffItem | null
}

export const DEFAULT_CANDIDATE_MULTIPLIER = 3
export const DEFAULT_AGENTIC_MAX_STEPS = 3

export function isAgenticMode(params: EvaluationRetrievalParams): boolean {
  return (params.retrieval_mode ?? 'standard').toLowerCase() === 'agentic'
}

export function isRerankerEnabled(params: EvaluationRetrievalParams): boolean {
  const provider = (params.reranker_provider ?? 'none').toLowerCase()
  return provider === 'cross_encoder' || provider === 'cross-encoder' || provider === 'crossencoder'
}

export function formatDurationMs(ms: number | undefined | null): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '—'
  if (ms < 1000) return `${Math.round(ms)} ms`
  const sec = ms / 1000
  if (sec < 10) return `${sec.toFixed(2)} s`
  return `${sec.toFixed(1)} s`
}

export function formatRunParamsShort(params: EvaluationRetrievalParams): string {
  const densePct = Math.round(params.dense_weight * 100)
  const sparsePct = Math.round(params.sparse_weight * 100)
  const mult = params.candidate_multiplier ?? DEFAULT_CANDIDATE_MULTIPLIER
  const multSuffix = mult !== DEFAULT_CANDIDATE_MULTIPLIER ? ` · 初筛${mult}×` : ''
  const rerankSuffix = isRerankerEnabled(params) ? ' · 精排开' : ''
  const agenticSuffix = isAgenticMode(params)
    ? ` · Agentic(${params.agentic_max_steps ?? DEFAULT_AGENTIC_MAX_STEPS}步)`
    : ''
  return `语义${densePct}/词法${sparsePct} · 门槛${params.min_score.toFixed(2)} · Top ${params.top_k}${multSuffix}${rerankSuffix}${agenticSuffix}`
}

export function formatRunOptionLabel(run: EvalRunRecord): string {
  const time = formatShortTime(run.createdAt)
  return `#${run.runNumber} ${formatRunParamsShort(run.params)} (${time})`
}

function formatShortTime(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso.slice(11, 16)
  return d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
}

export function loadEvalHistory(storage?: Pick<Storage, 'getItem'>): EvalRunRecord[] {
  try {
    const store = storage ?? (typeof window !== 'undefined' ? window.localStorage : undefined)
    if (!store) return []
    const raw = store.getItem(EVAL_HISTORY_STORAGE_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed
      .filter(
        (item): item is EvalRunRecord =>
          Boolean(
            item &&
              typeof item === 'object' &&
              'id' in item &&
              'datasetPath' in item &&
              'params' in item &&
              'summary' in item,
          ),
      )
      .slice(0, MAX_EVAL_HISTORY)
  } catch {
    return []
  }
}

export function saveEvalHistory(
  records: EvalRunRecord[],
  storage?: Pick<Storage, 'setItem'>,
): EvalRunRecord[] {
  const trimmed = records.slice(0, MAX_EVAL_HISTORY)
  const store = storage ?? (typeof window !== 'undefined' ? window.localStorage : undefined)
  if (!store) return trimmed

  // 若本地配额紧张，逐步裁减最旧记录确保最新实验成功写入
  for (let count = trimmed.length; count >= 1; count -= 1) {
    try {
      store.setItem(EVAL_HISTORY_STORAGE_KEY, JSON.stringify(trimmed.slice(0, count)))
      return trimmed.slice(0, count)
    } catch {
      // retry with fewer entries
    }
  }
  return trimmed
}

export function clearEvalHistory(storage?: Pick<Storage, 'removeItem'>): void {
  try {
    const store = storage ?? (typeof window !== 'undefined' ? window.localStorage : undefined)
    store?.removeItem(EVAL_HISTORY_STORAGE_KEY)
  } catch {
    // ignore storage errors
  }
}

const METRIC_KEYS = [
  'hit',
  'mrr',
  'source_coverage',
  'page_hit',
  'no_answer_correct',
  'evidence_text_recall',
  'claim_grounded_rate',
] as const

const EPSILON = 0.0005

export function compareEvalRuns(
  baseline: EvalRunRecord,
  candidate: EvalRunRecord,
): EvalComparisonReport {
  const metricDiffs: Record<string, MetricDiffItem> = {}
  for (const key of METRIC_KEYS) {
    const baseVal = baseline.summary.averages[key]
    const candVal = candidate.summary.averages[key]
    if (typeof baseVal !== 'number' || typeof candVal !== 'number') continue
    const delta = candVal - baseVal
    const direction: 'up' | 'down' | 'flat' =
      delta > EPSILON ? 'up' : delta < -EPSILON ? 'down' : 'flat'
    const pctPoints = delta * 100
    const sign = pctPoints > 0 ? '+' : ''
    metricDiffs[key] = {
      key,
      baseline: baseVal,
      candidate: candVal,
      delta,
      deltaPctText: direction === 'flat' ? '持平' : `${sign}${pctPoints.toFixed(1)}%`,
      direction,
    }
  }

  const baseByQuery = new Map<string, EvaluationCaseResult>()
  for (const c of baseline.summary.cases) {
    if (!baseByQuery.has(c.query)) {
      baseByQuery.set(c.query, c)
    }
  }

  let improvedCount = 0
  let regressedCount = 0
  let mixedCount = 0
  let unchangedCount = 0

  const caseDiffs: CaseDiffItem[] = candidate.summary.cases.map((candCase, idx) => {
    const baseCase = baseByQuery.get(candCase.query) ?? baseline.summary.cases[idx] ?? null
    if (!baseCase) {
      unchangedCount += 1
      return {
        index: idx + 1,
        query: candCase.query,
        baseline: null,
        candidate: candCase,
        status: 'unchanged',
        changes: [],
      }
    }

    const changes: string[] = []
    let posSignals = 0
    let negSignals = 0

    // 1. 拒答判定变化
    if (candCase.no_answer_correct !== baseCase.no_answer_correct) {
      if (candCase.no_answer_correct > baseCase.no_answer_correct) {
        posSignals += 1
        changes.push('拒答判定：偏差 → 一致')
      } else {
        negSignals += 1
        changes.push('拒答判定：一致 → 偏差')
      }
    }

    // 2. 资料命中变化（可答题）
    if (candCase.expected_answerable && Math.abs(candCase.hit - baseCase.hit) > EPSILON) {
      if (candCase.hit > baseCase.hit) {
        posSignals += 1
        changes.push('资料命中：未命中 → 命中')
      } else {
        negSignals += 1
        changes.push('资料命中：命中 → 未命中')
      }
    }

    // 3. 物理页码命中变化
    if (
      candCase.expected_answerable &&
      typeof candCase.page_hit === 'number' &&
      typeof baseCase.page_hit === 'number' &&
      Math.abs(candCase.page_hit - baseCase.page_hit) > EPSILON
    ) {
      if (candCase.page_hit > baseCase.page_hit) {
        posSignals += 1
        changes.push('页码定位：未命中 → 命中')
      } else {
        negSignals += 1
        changes.push('页码定位：命中 → 未命中')
      }
    }

    // 3b. 来源覆盖度变化（跨文档多跳重点关注）
    if (
      candCase.expected_answerable &&
      Math.abs(candCase.source_coverage - baseCase.source_coverage) >= 0.05
    ) {
      if (candCase.source_coverage > baseCase.source_coverage) {
        posSignals += 1
        changes.push(
          `来源覆盖：${Math.round(baseCase.source_coverage * 100)}% → ${Math.round(candCase.source_coverage * 100)}%`,
        )
      } else {
        negSignals += 1
        changes.push(
          `来源覆盖：${Math.round(baseCase.source_coverage * 100)}% → ${Math.round(candCase.source_coverage * 100)}%`,
        )
      }
    }

    // 4. 排序分 (MRR) 明显变动
    if (candCase.expected_answerable && Math.abs(candCase.mrr - baseCase.mrr) >= 0.05) {
      if (candCase.mrr > baseCase.mrr) {
        posSignals += 1
        changes.push(`排序提升：${baseCase.mrr.toFixed(2)} → ${candCase.mrr.toFixed(2)}`)
      } else {
        negSignals += 1
        changes.push(`排序下降：${baseCase.mrr.toFixed(2)} → ${candCase.mrr.toFixed(2)}`)
      }
    }

    let status: CaseDiffStatus = 'unchanged'
    if (posSignals > 0 && negSignals === 0) {
      status = 'improved'
      improvedCount += 1
    } else if (negSignals > 0 && posSignals === 0) {
      status = 'regressed'
      regressedCount += 1
    } else if (posSignals > 0 && negSignals > 0) {
      status = 'mixed'
      mixedCount += 1
    } else {
      unchangedCount += 1
    }

    return {
      index: idx + 1,
      query: candCase.query,
      baseline: baseCase,
      candidate: candCase,
      status,
      changes,
    }
  })

  const paramDiffs: string[] = []
  if (
    Math.abs(baseline.params.dense_weight - candidate.params.dense_weight) > EPSILON ||
    Math.abs(baseline.params.sparse_weight - candidate.params.sparse_weight) > EPSILON
  ) {
    paramDiffs.push(
      `检索权重：${Math.round(baseline.params.dense_weight * 100)}/${Math.round(baseline.params.sparse_weight * 100)} → ${Math.round(candidate.params.dense_weight * 100)}/${Math.round(candidate.params.sparse_weight * 100)}`,
    )
  }
  if (Math.abs(baseline.params.min_score - candidate.params.min_score) > EPSILON) {
    paramDiffs.push(
      `拒答门槛：${baseline.params.min_score.toFixed(2)} → ${candidate.params.min_score.toFixed(2)}`,
    )
  }
  if (baseline.params.top_k !== candidate.params.top_k) {
    paramDiffs.push(`Top K：${baseline.params.top_k} → ${candidate.params.top_k}`)
  }
  const baseMult = baseline.params.candidate_multiplier ?? DEFAULT_CANDIDATE_MULTIPLIER
  const candMult = candidate.params.candidate_multiplier ?? DEFAULT_CANDIDATE_MULTIPLIER
  if (baseMult !== candMult) {
    paramDiffs.push(`初筛倍数：${baseMult}× → ${candMult}×`)
  }
  const baseRerank = isRerankerEnabled(baseline.params)
  const candRerank = isRerankerEnabled(candidate.params)
  if (baseRerank !== candRerank) {
    paramDiffs.push(`本地精排：${baseRerank ? '开启' : '关闭'} → ${candRerank ? '开启' : '关闭'}`)
  }
  const baseAgentic = isAgenticMode(baseline.params)
  const candAgentic = isAgenticMode(candidate.params)
  const baseSteps = baseline.params.agentic_max_steps ?? DEFAULT_AGENTIC_MAX_STEPS
  const candSteps = candidate.params.agentic_max_steps ?? DEFAULT_AGENTIC_MAX_STEPS
  if (baseAgentic !== candAgentic || (baseAgentic && candAgentic && baseSteps !== candSteps)) {
    const baseLabel = baseAgentic ? `Agentic 多跳 (${baseSteps}步)` : '标准单跳'
    const candLabel = candAgentic ? `Agentic 多跳 (${candSteps}步)` : '标准单跳'
    paramDiffs.push(`检索模式：${baseLabel} → ${candLabel}`)
  }

  let timingDiff: TimingDiffItem | null = null
  const baseMs = baseline.summary.timing?.eval_ms
  const candMs = candidate.summary.timing?.eval_ms
  if (typeof baseMs === 'number' && typeof candMs === 'number') {
    const deltaMs = candMs - baseMs
    const absDelta = Math.abs(deltaMs)
    const direction: 'faster' | 'slower' | 'flat' =
      absDelta < 20 ? 'flat' : deltaMs > 0 ? 'slower' : 'faster'
    const deltaText =
      direction === 'flat'
        ? '耗时持平'
        : `${deltaMs > 0 ? '+' : '-'}${formatDurationMs(absDelta)}`
    const ratioNote =
      direction === 'slower' && baseMs >= 10 && candMs / baseMs >= 1.5
        ? `，约 ${(candMs / baseMs).toFixed(1)}×`
        : ''
    timingDiff = {
      baselineMs: baseMs,
      candidateMs: candMs,
      deltaMs,
      deltaText,
      direction,
      summaryText: `评测耗时：${formatDurationMs(baseMs)} → ${formatDurationMs(candMs)}（${deltaText}${ratioNote}）`,
    }
  }

  return {
    baseline,
    candidate,
    metricDiffs,
    caseDiffs,
    improvedCount,
    regressedCount,
    mixedCount,
    unchangedCount,
    paramDiffs,
    timingDiff,
  }
}
