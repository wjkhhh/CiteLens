// 功能：验证评测历史持久化、配额降级与两次跑分 A/B 指标和逐题差异对比算法。
import { describe, expect, it } from 'vitest'
import {
  EVAL_HISTORY_STORAGE_KEY,
  clearEvalHistory,
  compareEvalRuns,
  formatDurationMs,
  formatRunParamsShort,
  loadEvalHistory,
  saveEvalHistory,
  type EvalRunRecord,
} from '@/utils/evalHistory'

function makeRun(
  id: string,
  runNumber: number,
  overrides: Partial<EvalRunRecord> = {},
): EvalRunRecord {
  return {
    id,
    runNumber,
    createdAt: '2026-12-21T14:00:00.000Z',
    datasetPath: 'data/golden/cn_tech_benchmark.jsonl',
    datasetName: 'cn_tech_benchmark.jsonl',
    params: {
      dense_weight: 0.7,
      sparse_weight: 0.3,
      min_score: 0.2,
      top_k: 5,
    },
    summary: {
      case_count: 3,
      timing: {
        total_ms: 220,
        eval_ms: 220,
        warmup_ms: 0,
        reranker_cache_hit: null,
      },
      averages: {
        hit: 0.67,
        mrr: 0.5,
        source_coverage: 1.0,
        page_hit: 0.5,
        no_answer_correct: 0.67,
        evidence_text_recall: 0.6,
      },
      cases: [
        {
          query: 'Q1: 开放寻址哈希表',
          expected_answerable: true,
          answered: true,
          hit: 1,
          mrr: 1,
          no_answer_correct: 1,
          source_coverage: 1,
          page_hit: 1,
        },
        {
          query: 'Q2: 思维树 ToT',
          expected_answerable: true,
          answered: true,
          hit: 1,
          mrr: 0.5,
          no_answer_correct: 1,
          source_coverage: 1,
          page_hit: 0,
        },
        {
          query: 'Q3: 超纲题 Vue 3.5',
          expected_answerable: false,
          answered: true,
          hit: 0,
          mrr: 0,
          no_answer_correct: 0,
          source_coverage: 0,
        },
      ],
    },
    ...overrides,
  }
}

describe('evalHistory & A/B diff utilities', () => {
  it('computes metric deltas, parameter diffs, and per-case improved/regressed flips', () => {
    const runA = makeRun('a', 1)
    const runB = makeRun('b', 2, {
      params: {
        dense_weight: 0.5,
        sparse_weight: 0.5,
        min_score: 0.36,
        top_k: 5,
        candidate_multiplier: 6,
        reranker_provider: 'cross_encoder',
      },
      summary: {
        case_count: 3,
        timing: {
          total_ms: 5600,
          eval_ms: 4400,
          warmup_ms: 1200,
          reranker_cache_hit: false,
        },
        averages: {
          hit: 0.67,
          mrr: 0.67,
          source_coverage: 1.0,
          page_hit: 1.0,
          no_answer_correct: 1.0,
          evidence_text_recall: 0.65,
        },
        cases: [
          {
            query: 'Q1: 开放寻址哈希表',
            expected_answerable: true,
            answered: true,
            hit: 1,
            mrr: 0.5,
            no_answer_correct: 1,
            source_coverage: 1,
            page_hit: 1,
          },
          {
            query: 'Q2: 思维树 ToT',
            expected_answerable: true,
            answered: true,
            hit: 1,
            mrr: 1.0,
            no_answer_correct: 1,
            source_coverage: 1,
            page_hit: 1,
          },
          {
            query: 'Q3: 超纲题 Vue 3.5',
            expected_answerable: false,
            answered: false,
            no_answer_reason: 'low_score',
            hit: 0,
            mrr: 0,
            no_answer_correct: 1,
            source_coverage: 0,
          },
        ],
      },
    })

    const report = compareEvalRuns(runA, runB)

    expect(report.metricDiffs.hit?.direction).toBe('flat')
    expect(report.metricDiffs.hit?.deltaPctText).toBe('持平')
    expect(report.metricDiffs.page_hit?.direction).toBe('up')
    expect(report.metricDiffs.page_hit?.deltaPctText).toBe('+50.0%')
    expect(report.metricDiffs.no_answer_correct?.deltaPctText).toBe('+33.0%')

    expect(report.paramDiffs).toEqual([
      '检索权重：70/30 → 50/50',
      '拒答门槛：0.20 → 0.36',
      '初筛倍数：3× → 6×',
      '本地精排：关闭 → 开启',
    ])
    expect(report.timingDiff?.direction).toBe('slower')
    expect(report.timingDiff?.summaryText).toContain('220 ms → 4.40 s')
    expect(report.improvedCount).toBe(2) // Q2 + Q3
    expect(report.regressedCount).toBe(1) // Q1 mrr dropped 1.0 -> 0.5
    expect(report.unchangedCount).toBe(0)

    expect(report.caseDiffs[0]?.status).toBe('regressed')
    expect(report.caseDiffs[0]?.changes).toContain('排序下降：1.00 → 0.50')
    expect(report.caseDiffs[1]?.status).toBe('improved')
    expect(report.caseDiffs[1]?.changes).toContain('页码定位：未命中 → 命中')
    expect(report.caseDiffs[2]?.status).toBe('improved')
    expect(report.caseDiffs[2]?.changes).toContain('拒答判定：偏差 → 一致')
  })

  it('persists, reloads, clears, and gracefully prunes history on quota overflow', () => {
    const mem = new Map<string, string>()
    const storage = {
      getItem: (k: string) => mem.get(k) ?? null,
      setItem: (k: string, v: string) => {
        mem.set(k, v)
      },
      removeItem: (k: string) => {
        mem.delete(k)
      },
    }

    const r1 = makeRun('r1', 1)
    const r2 = makeRun('r2', 2)
    saveEvalHistory([r2, r1], storage)
    expect(loadEvalHistory(storage).map((r) => r.id)).toEqual(['r2', 'r1'])

    clearEvalHistory(storage)
    expect(loadEvalHistory(storage)).toEqual([])

    // 模拟配额限制：仅允许存 1 条时应自动裁剪保住最新一条
    const tightStorage = {
      setItem: (k: string, v: string) => {
        const parsed = JSON.parse(v) as unknown[]
        if (parsed.length > 1) throw new Error('QuotaExceededError')
        mem.set(k, v)
      },
    }
    const saved = saveEvalHistory([r2, r1], tightStorage)
    expect(saved.map((r) => r.id)).toEqual(['r2'])
    expect(mem.get(EVAL_HISTORY_STORAGE_KEY)).toBeTruthy()
  })

  it('formats parameter summary concisely', () => {
    expect(
      formatRunParamsShort({ dense_weight: 0.7, sparse_weight: 0.3, min_score: 0.2, top_k: 5 }),
    ).toBe('语义70/词法30 · 门槛0.20 · Top 5')
    expect(
      formatRunParamsShort({
        dense_weight: 0.7,
        sparse_weight: 0.3,
        min_score: 0.2,
        top_k: 5,
        candidate_multiplier: 5,
        reranker_provider: 'cross_encoder',
        retrieval_mode: 'agentic',
        agentic_max_steps: 3,
      }),
    ).toBe('语义70/词法30 · 门槛0.20 · Top 5 · 初筛5× · 精排开 · Agentic(3步)')
    expect(formatDurationMs(345)).toBe('345 ms')
    expect(formatDurationMs(2350)).toBe('2.35 s')
    expect(formatDurationMs(18420)).toBe('18.4 s')
  })

  it('tracks Agentic retrieval mode parameter diffs and claim_grounded_rate metric diffs', () => {
    const base = makeRun('std', 1, {
      params: {
        dense_weight: 0.7,
        sparse_weight: 0.3,
        min_score: 0.2,
        top_k: 5,
        retrieval_mode: 'standard',
      },
      summary: {
        ...makeRun('std', 1).summary,
        averages: {
          ...makeRun('std', 1).summary.averages,
          source_coverage: 0.83,
          claim_grounded_rate: 0.9,
        },
      },
    })
    const cand = makeRun('ag', 2, {
      params: {
        dense_weight: 0.7,
        sparse_weight: 0.3,
        min_score: 0.2,
        top_k: 5,
        retrieval_mode: 'agentic',
        agentic_max_steps: 3,
      },
      summary: {
        ...makeRun('ag', 2).summary,
        averages: {
          ...makeRun('ag', 2).summary.averages,
          source_coverage: 0.96,
          claim_grounded_rate: 1.0,
        },
      },
    })

    const report = compareEvalRuns(base, cand)
    expect(report.paramDiffs).toContain('检索模式：标准单跳 → Agentic 多跳 (3步)')
    expect(report.metricDiffs.source_coverage?.deltaPctText).toBe('+13.0%')
    expect(report.metricDiffs.claim_grounded_rate?.deltaPctText).toBe('+10.0%')
  })
})
