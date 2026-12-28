// 功能：验证 AgentTimelineCard 与 ClaimVerifiedAnswer 组件的交互渲染、核验透视切换与点击联动事件。
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, defineComponent, h, nextTick, type App } from 'vue'
import AgentTimelineCard from '@/components/AgentTimelineCard.vue'
import ClaimVerifiedAnswer from '@/components/ClaimVerifiedAnswer.vue'
import type {
  AgentStepHit,
  ClaimVerificationReport,
  SseAgentStepEvent,
  VerifiedClaimItem,
} from '@/types/api'

const mountedApps: Array<{ app: App<Element>; container: HTMLDivElement }> = []

afterEach(() => {
  while (mountedApps.length > 0) {
    const entry = mountedApps.pop()
    if (!entry) continue
    entry.app.unmount()
    entry.container.remove()
  }
})

function mountComponent(renderFn: () => ReturnType<typeof h>): HTMLDivElement {
  const container = document.createElement('div')
  document.body.appendChild(container)
  const Host = defineComponent({ setup: () => renderFn })
  const app = createApp(Host)
  app.mount(container)
  mountedApps.push({ app, container })
  return container
}

describe('AgentTimelineCard', () => {
  it('renders decomposed sub-queries, tool steps, and emits selectHit on pill click', async () => {
    const selectedHits: AgentStepHit[] = []
    const steps: SseAgentStepEvent[] = [
      {
        step_index: 1,
        action: 'plan_subqueries',
        tool: 'query_planner',
        title: '拆解为 2 个子问题并行检索',
        status: 'done',
        elapsed_ms: 1.2,
        summary: '检测到 2 个独立主题子问句',
        input: { query: 'Q' },
        output: { sub_queries: ['Faiss 与 Milvus 区别', 'TOMBSTONE 懒删除'] },
        hits: [],
      },
      {
        step_index: 2,
        action: 'subquery_search',
        tool: 'query_knowledge_hub',
        title: '子检索 1/2：召回 3 段',
        status: 'done',
        elapsed_ms: 42.5,
        summary: '命中 1 份文档',
        input: { query: 'Faiss 与 Milvus 区别' },
        output: { answerable: true, result_count: 3 },
        hits: [
          {
            chunk_id: 'doc-rag:12',
            document_id: 'doc-rag',
            source_name: 'ZJU_LLM_Ch6_RAG.pdf',
            page: 25,
            pages: [25, 26],
            score: 0.88,
            snippet: 'Faiss 是向量相似度检索库...',
            pdf_available: true,
          },
        ],
      },
    ]

    const container = mountComponent(() =>
      h(AgentTimelineCard, {
        steps,
        subQueries: ['Faiss 与 Milvus 区别', 'TOMBSTONE 懒删除'],
        streaming: false,
        elapsedMs: 68.4,
        onSelectHit: (hit: AgentStepHit) => selectedHits.push(hit),
      }),
    )
    await nextTick()

    expect(container.textContent).toContain('Agentic 多跳轨迹 · 共 2 步')
    expect(container.textContent).toContain('拆解 2 个子问题')
    expect(container.textContent).toContain('Q1')
    expect(container.textContent).toContain('Q2')
    expect(container.textContent).toContain('query_knowledge_hub')

    const hitBtn = container.querySelector<HTMLButtonElement>('.hit-pill')
    expect(hitBtn).not.toBeNull()
    expect(hitBtn!.textContent).toContain('P.25–26')
    hitBtn!.click()
    await nextTick()

    expect(selectedHits).toHaveLength(1)
    expect(selectedHits[0]?.chunk_id).toBe('doc-rag:12')
  })
})

describe('ClaimVerifiedAnswer', () => {
  it('supports clean reading default, inspect overlay toggle, and click-to-highlight emit', async () => {
    const selectedClaims: VerifiedClaimItem[] = []
    const report: ClaimVerificationReport = {
      answer_source: 'llm',
      method: 'deterministic_lexical_numeric_v1',
      total_claims: 2,
      supported_count: 1,
      weak_count: 0,
      unsupported_count: 1,
      supported_ratio: 0.5,
      grounded_ratio: 0.5,
      elapsed_ms: 1.8,
      claims: [
        {
          index: 1,
          text: 'LLMLingua 可将 Prompt 压缩至原来的 50% [1]。',
          status: 'supported',
          support_score: 0.91,
          cited_indices: [1],
          matched_chunk_id: 'doc-p:4',
          matched_document_id: 'doc-p',
          matched_source_name: 'ZJU_LLM_Ch3_Prompt_Engineering.pdf',
          matched_page: 5,
          matched_pages: [5],
          evidence_snippet: 'LLMLingua 可将长度压缩至原来的 50%',
          reason: '与《ZJU_LLM_Ch3_Prompt_Engineering.pdf》第 5 页原文高度吻合',
        },
        {
          index: 2,
          text: '该技术由火星基地在 2099 年发明 [1]。',
          status: 'unsupported',
          support_score: 0.12,
          cited_indices: [1],
          matched_chunk_id: 'doc-p:4',
          matched_document_id: 'doc-p',
          matched_source_name: 'ZJU_LLM_Ch3_Prompt_Engineering.pdf',
          matched_page: 5,
          matched_pages: [5],
          evidence_snippet: null,
          reason: '未在引用原文中找到「2099」等关键依据，疑似过度推断或幻觉',
        },
      ],
    }

    const container = mountComponent(() =>
      h(ClaimVerifiedAnswer, {
        answerText: report.claims.map((c) => c.text).join('\n'),
        answerSource: 'llm',
        verification: report,
        streaming: false,
        onSelectClaim: (claim: VerifiedClaimItem) => selectedClaims.push(claim),
      }),
    )
    await nextTick()

    const card = container.querySelector('.verified-answer-card')
    expect(card).not.toBeNull()
    expect(card!.classList.contains('inspect-active')).toBe(false)
    expect(container.textContent).toContain('LLM 生成回答')
    expect(container.textContent).toContain('1/2 句已核验')
    expect(container.textContent).toContain('1 句待核实')

    // 开启核验透视开关
    const toggleBtn = container.querySelector<HTMLButtonElement>('.inspect-toggle')
    expect(toggleBtn).not.toBeNull()
    toggleBtn!.click()
    await nextTick()
    expect(card!.classList.contains('inspect-active')).toBe(true)

    // 点击第 1 句，触发 PDF 联动事件并展示溯源说明条
    const rows = container.querySelectorAll<HTMLButtonElement>('.claim-row')
    expect(rows).toHaveLength(2)
    rows[0]!.click()
    await nextTick()
    expect(selectedClaims).toHaveLength(1)
    expect(selectedClaims[0]?.evidence_snippet).toContain('50%')
    expect(container.querySelector('.claim-detail-strip')?.textContent).toContain('第 5 页')
  })
})
