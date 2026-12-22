// 功能：验证帕累托甜点前沿计算与 Markdown 评测/A/B 对比报告生成逻辑。
import { describe, expect, it } from 'vitest'
import { compareEvalRuns, type EvalRunRecord } from '@/utils/evalHistory'
import { buildEvaluationMarkdownReport, computeParetoFrontierIds } from '@/utils/evalReport'

function makeSampleRun(
  id: string,
  runNumber: number,
  evalMs: number,
  hit: number,
  rerank = false,
): EvalRunRecord {
  return {
    id,
    runNumber,
    createdAt: '2026-12-22T02:00:00.000Z',
    datasetPath: 'data/golden/cn_tech_benchmark.jsonl',
    datasetName: 'cn_tech_benchmark.jsonl',
    params: {
      dense_weight: 0.7,
      sparse_weight: 0.3,
      min_score: 0.2,
      top_k: 5,
      candidate_multiplier: 3,
      reranker_provider: rerank ? 'cross_encoder' : 'none',
    },
    summary: {
      case_count: 2,
      timing: {
        total_ms: evalMs,
        eval_ms: evalMs,
        warmup_ms: 0,
        reranker_cache_hit: rerank ? true : null,
      },
      averages: {
        hit,
        mrr: hit,
        source_coverage: 1,
        page_hit: hit,
        no_answer_correct: 1,
        evidence_text_recall: 0.72,
      },
      cases: [
        {
          query: '什么是 RAG？',
          expected_answerable: true,
          answered: true,
          hit: hit >= 0.8 ? 1 : 0,
          mrr: hit >= 0.8 ? 1 : 0,
          no_answer_correct: 1,
          source_coverage: 1,
          page_hit: hit >= 0.8 ? 1 : 0,
        },
        {
          query: '什么是混合检索？',
          expected_answerable: true,
          answered: true,
          hit: 1,
          mrr: 1,
          no_answer_correct: 1,
          source_coverage: 1,
          page_hit: 1,
        },
      ],
    },
  }
}

describe('evalReport utilities', () => {
  it('identifies Pareto-optimal sweet-spot runs (lower latency and higher score)', () => {
    const frontier = computeParetoFrontierIds([
      { id: 'fast-good', runNumber: 1, latencyMs: 500, score: 0.88 },
      { id: 'slow-worse', runNumber: 2, latencyMs: 2500, score: 0.85 }, // dominated by fast-good
      { id: 'slow-best', runNumber: 3, latencyMs: 3200, score: 0.95 }, // higher score -> on frontier
      { id: 'fastest-low', runNumber: 4, latencyMs: 200, score: 0.72 }, // faster -> on frontier
      { id: 'jitter-worse', runNumber: 5, latencyMs: 470, score: 0.52 }, // within jitter tolerance of fast-good -> dominated
    ])

    expect(frontier.has('fast-good')).toBe(true)
    expect(frontier.has('slow-best')).toBe(true)
    expect(frontier.has('fastest-low')).toBe(true)
    expect(frontier.has('slow-worse')).toBe(false)
    expect(frontier.has('jitter-worse')).toBe(false)
  })

  it('builds readable A/B comparison Markdown report with multi-run overview', () => {
    const r1 = makeSampleRun('r1', 1, 600, 0.75, false)
    const r2 = makeSampleRun('r2', 2, 4200, 0.92, true)
    const comparison = compareEvalRuns(r1, r2)

    const md = buildEvaluationMarkdownReport({
      datasetName: 'cn_tech_benchmark.jsonl',
      runs: [r2, r1],
      activeRun: r2,
      comparison,
    })

    expect(md).toContain('# 离线评测 A/B 对比报告 · cn_tech_benchmark.jsonl')
    expect(md).toContain('本地精排：关闭 → 开启')
    expect(md).toContain('评测耗时：600 ms → 4.20 s')
    expect(md).toContain('## 有变化的题目明细')
    expect(md).toContain('## 近期多轮实验总览（共 2 轮）')
  })
})
