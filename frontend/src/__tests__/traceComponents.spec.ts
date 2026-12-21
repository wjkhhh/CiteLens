// 功能：验证 StageWaterfall 与 RankFlowMatrix 组件的阶段展示、交互详情、排名变化与预热回退渲染。
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, nextTick, type App, type Component } from 'vue'
import RankFlowMatrix from '@/components/RankFlowMatrix.vue'
import StageWaterfall from '@/components/StageWaterfall.vue'
import type { TraceStageRecord } from '@/types/api'

interface MountedView {
  container: HTMLDivElement
  app: App<Element>
}

const mountedViews: MountedView[] = []

function mountComponent(component: Component, props: Record<string, unknown>): HTMLDivElement {
  const container = document.createElement('div')
  document.body.appendChild(container)
  const app = createApp(component, props)
  app.mount(container)
  mountedViews.push({ container, app })
  return container
}

afterEach(() => {
  while (mountedViews.length > 0) {
    const view = mountedViews.pop()
    if (!view) continue
    view.app.unmount()
    view.container.remove()
  }
})

function textOf(root: Element, selector: string): string {
  return root.querySelector(selector)?.textContent?.trim() ?? ''
}

function cellText(row: Element, index: number): string {
  return row.querySelectorAll('td')[index]?.textContent?.trim() ?? ''
}

const waterfallStages: TraceStageRecord[] = [
  {
    stage: 'dense_retrieve',
    method: 'chroma',
    elapsed_ms: 12.5,
    details: { count: 8 },
    error: null,
  },
  {
    stage: 'sparse_retrieve',
    method: 'bm25',
    elapsed_ms: 7.5,
    details: { count: 6 },
    error: null,
  },
  {
    stage: 'fusion',
    method: 'rrf',
    elapsed_ms: 5,
    details: { count: 4 },
    error: null,
  },
  {
    stage: 'rerank',
    method: 'BgeReranker',
    elapsed_ms: 10,
    details: {
      input_count: 4,
      fallback: true,
      reason: 'warming_up',
      fallback_method: 'fusion',
    },
    error: null,
  },
]

describe('StageWaterfall', () => {
  it('renders plain-Chinese stage names and total elapsed ms', () => {
    const container = mountComponent(StageWaterfall, { stages: waterfallStages })
    const labels = Array.from(container.querySelectorAll('.wf-label')).map(
      (node) => node.textContent?.trim() ?? '',
    )

    expect(labels).toEqual(['语义检索', '关键词检索', '综合排序', '二次精排'])
    expect(textOf(container, '.wf-total')).toBe('合计 35.00 ms')
    expect(container.querySelectorAll('.wf-row')).toHaveLength(4)
  })

  it('switches the detail summary to the clicked stage description and metrics', async () => {
    const container = mountComponent(StageWaterfall, { stages: waterfallStages })

    expect(textOf(container, '.detail-title')).toBe('语义检索')
    expect(textOf(container, '.detail-desc')).toBe(
      '在向量库中按语义相似度查找与问题最接近的文本片段。',
    )
    expect(textOf(container, '.detail-metrics')).toBe('12.50 ms · 占 35.7%')

    const rows = Array.from(container.querySelectorAll<HTMLButtonElement>('.wf-row'))
    const rerankRow = rows[3]
    if (!rerankRow) throw new Error('缺少 rerank 阶段行')
    rerankRow.click()
    await nextTick()

    expect(textOf(container, '.detail-title')).toBe('二次精排')
    expect(textOf(container, '.detail-code')).toBe('rerank')
    expect(textOf(container, '.detail-desc')).toBe(
      '用精排模型逐个给候选片段打分，并据此调整最终顺序。',
    )
    expect(textOf(container, '.detail-metrics')).toBe('10.00 ms · 占 28.6%')

    const facts = Array.from(container.querySelectorAll('.fact')).map(
      (node) => node.textContent?.trim() ?? '',
    )
    expect(facts).toContain('方法 BgeReranker')
    expect(facts).toContain('输入 4 个候选片段进行精排')
    expect(facts).toContain('已降级：精排模型正在后台预热，沿用综合排序结果')
    expect(rerankRow.classList.contains('active')).toBe(true)
  })

  it('handles empty stages cleanly', () => {
    const container = mountComponent(StageWaterfall, { stages: [] })

    expect(container.querySelectorAll('.wf-row')).toHaveLength(0)
    expect(container.querySelector('.wf-detail')).toBeNull()
    expect(textOf(container, '.wf-total')).toBe('合计 0.01 ms')
  })
})

const rankStages: TraceStageRecord[] = [
  {
    stage: 'fusion',
    method: 'rrf',
    elapsed_ms: 5,
    details: {
      candidate_rankings: [
        { chunk_id: 'chunk-b', dense_rank: 2, sparse_rank: 1, fusion_rank: 1 },
        { chunk_id: 'chunk-c', dense_rank: 1, sparse_rank: 3, fusion_rank: 2 },
        { chunk_id: 'chunk-a', dense_rank: 3, sparse_rank: 2, fusion_rank: 3 },
        { chunk_id: 'chunk-d', dense_rank: 4, sparse_rank: 4, fusion_rank: 4 },
      ],
    },
    error: null,
  },
  {
    stage: 'rerank',
    method: 'BgeReranker',
    elapsed_ms: 9,
    details: {
      fallback: false,
      rankings: [
        { chunk_id: 'chunk-c', rerank_rank: 3, final_rank: 3, rerank_score: 0.7123 },
        { chunk_id: 'chunk-a', rerank_rank: 1, final_rank: 1, rerank_score: 0.9123 },
        { chunk_id: 'chunk-b', rerank_rank: 2, final_rank: 2, rerank_score: 0.8234 },
        { chunk_id: 'chunk-d', rerank_rank: 4, final_rank: 4, rerank_score: 0.5 },
      ],
    },
    error: null,
  },
]

describe('RankFlowMatrix', () => {
  it('sorts rows by finalRank and shows rank columns and deltas', () => {
    const container = mountComponent(RankFlowMatrix, { stages: rankStages })
    const rows = Array.from(container.querySelectorAll<HTMLTableRowElement>('tbody tr'))

    expect(rows).toHaveLength(4)
    expect(rows.map((row) => cellText(row, 1))).toEqual([
      'chunk-a',
      'chunk-b',
      'chunk-c',
      'chunk-d',
    ])

    const rowA = rows[0]
    if (!rowA) throw new Error('缺少 chunk-a 行')
    expect(textOf(rowA, '.rank-pill.final')).toBe('#1')
    expect(cellText(rowA, 0)).toBe('#1')
    expect(cellText(rowA, 2)).toBe('#3')
    expect(cellText(rowA, 3)).toBe('#2')
    expect(cellText(rowA, 4)).toBe('#3')
    expect(cellText(rowA, 5)).toBe('#1')
    expect(cellText(rowA, 6)).toBe('+2')
    expect(rowA.querySelector('.delta')?.classList.contains('delta-up')).toBe(true)
    expect(cellText(rowA, 7)).toBe('0.9123')

    const rowB = rows[1]
    if (!rowB) throw new Error('缺少 chunk-b 行')
    expect(cellText(rowB, 0)).toBe('#2')
    expect(cellText(rowB, 1)).toBe('chunk-b')
    expect(cellText(rowB, 2)).toBe('#2')
    expect(cellText(rowB, 3)).toBe('#1')
    expect(cellText(rowB, 4)).toBe('#1')
    expect(cellText(rowB, 5)).toBe('#2')
    expect(cellText(rowB, 6)).toBe('-1')
    expect(rowB.querySelector('.delta')?.classList.contains('delta-down')).toBe(true)
    expect(cellText(rowB, 7)).toBe('0.8234')

    const rowD = rows[3]
    if (!rowD) throw new Error('缺少 chunk-d 行')
    expect(cellText(rowD, 0)).toBe('#4')
    expect(cellText(rowD, 6)).toBe('0')
    expect(rowD.querySelector('.delta')?.classList.contains('delta-flat')).toBe(true)
    expect(cellText(rowD, 7)).toBe('0.5000')
  })

  it('renders the warming_up fallback banner and badges', () => {
    const stages: TraceStageRecord[] = [
      {
        stage: 'rerank',
        method: 'NoneReranker',
        elapsed_ms: 1.2,
        details: {
          fallback: true,
          reason: 'warming_up',
          warmup_state: 'warming',
          rankings: [],
        },
        error: null,
      },
    ]
    const container = mountComponent(RankFlowMatrix, { stages })

    expect(textOf(container, '.warmup-banner')).toContain(
      '精排模型正在后台预热，本次查询直接沿用综合排序返回，未阻塞请求。',
    )
    expect(textOf(container, '.rank-badges .badge')).toBe('NoneReranker')
    expect(textOf(container, '.badge-purple')).toBe('预热：预热中')
    expect(textOf(container, '.badge-warning')).toContain('精排已跳过 · 模型预热中')
    expect(textOf(container, '.empty-state-desc')).toContain('该条记录没有候选排名明细')
  })

  it('handles empty stages cleanly', () => {
    const container = mountComponent(RankFlowMatrix, { stages: [] })

    expect(container.querySelector('.rank-flow')).not.toBeNull()
    expect(container.querySelector('.rank-table')).toBeNull()
    expect(container.querySelector('.warmup-banner')).toBeNull()
    expect(textOf(container, '.rank-badges .badge')).toBe('NoneReranker')
    expect(textOf(container, '.empty-state-desc')).toContain('该条记录没有候选排名明细')
  })
})
