// 功能：验证多轮评测「准度 vs 耗时」SVG 权衡图组件渲染、指标切换与点击选择事件。
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, defineComponent, h, nextTick, type App } from 'vue'
import EvalTradeoffChart from '@/components/EvalTradeoffChart.vue'
import type { EvalRunRecord } from '@/utils/evalHistory'

interface MountedChart {
  container: HTMLDivElement
  app: App<Element>
  selectedIds: string[]
}

const mounted: MountedChart[] = []

afterEach(() => {
  while (mounted.length > 0) {
    const item = mounted.pop()
    if (!item) continue
    item.app.unmount()
    item.container.remove()
  }
})

function makeRun(id: string, num: number, evalMs: number, hit: number, pageHit: number): EvalRunRecord {
  return {
    id,
    runNumber: num,
    createdAt: '2026-12-22T02:00:00.000Z',
    datasetPath: 'data/golden/cn_tech_benchmark.jsonl',
    datasetName: 'cn_tech_benchmark.jsonl',
    params: {
      dense_weight: 0.7,
      sparse_weight: 0.3,
      min_score: 0.2,
      top_k: 5,
      candidate_multiplier: 3,
      reranker_provider: num === 2 ? 'cross_encoder' : 'none',
    },
    summary: {
      case_count: 10,
      timing: {
        total_ms: evalMs,
        eval_ms: evalMs,
        warmup_ms: 0,
        reranker_cache_hit: num === 2 ? true : null,
      },
      averages: {
        hit,
        mrr: hit,
        source_coverage: 1,
        page_hit: pageHit,
        no_answer_correct: 0.9,
        evidence_text_recall: 0.7,
      },
      cases: [],
    },
  }
}

describe('EvalTradeoffChart', () => {
  it('renders scatter points, Pareto frontier, switches metric, and emits selectRun', async () => {
    const runs = [makeRun('r2', 2, 18000, 0.92, 0.9), makeRun('r1', 1, 600, 0.9, 0.85)]
    const selectedIds: string[] = []
    const container = document.createElement('div')
    document.body.appendChild(container)

    const Host = defineComponent({
      setup() {
        return () =>
          h(EvalTradeoffChart, {
            runs,
            activeRunId: 'r2',
            compareMode: false,
            onSelectRun: (runId: string) => {
              selectedIds.push(runId)
            },
          })
      },
    })

    const app = createApp(Host)
    app.mount(container)
    mounted.push({ container, app, selectedIds })
    await nextTick()

    expect(container.querySelector('svg.tradeoff-svg')).not.toBeNull()
    expect(container.querySelectorAll('.scatter-node')).toHaveLength(2)
    expect(container.querySelector('polyline.frontier-line')).not.toBeNull()
    expect(container.textContent).toContain('甜点前沿')

    // 切换纵轴到「页码命中」
    const tabs = Array.from(container.querySelectorAll<HTMLButtonElement>('.metric-tab'))
    const pageTab = tabs.find((b) => b.textContent?.includes('页码命中'))
    expect(pageTab).toBeTruthy()
    pageTab!.click()
    await nextTick()
    expect(container.querySelector('.inspect-strip')?.textContent).toContain('页码命中')

    // 点击第一个散点（#1）触发 selectRun
    const firstNode = container.querySelector<SVGGElement>('.scatter-node')
    expect(firstNode).toBeTruthy()
    firstNode!.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await nextTick()
    expect(selectedIds).toEqual(['r1'])
  })
})
