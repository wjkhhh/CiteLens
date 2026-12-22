// 功能：验证 workbench Store 的并发请求去重、TTL 短时缓存复用与强制刷新语义。
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { apiClient } from '@/api/client'
import { useWorkbenchStore } from '@/stores/workbench'
import type { DocumentsListResponse, OverviewResponse } from '@/types/api'

function makeOverview(docs: number): OverviewResponse {
  return {
    project: 'CiteLens',
    demo_readonly: false,
    default_collection: 'default',
    collections: ['default'],
    pdf_parser: 'hybrid',
    llm_answer_enabled: false,
    vision_enabled: false,
    image_captions_in_retrieval: false,
    providers: {
      embedding: 'hash',
      vector_store: 'local_chroma',
      sparse_store: 'bm25',
      reranker: 'none',
      llm: 'deepseek',
    },
    documents: docs,
    expected_chunks: docs * 10,
    present_vector_records: docs * 10,
    present_bm25_records: docs * 10,
    consistent: true,
    reconcile: {
      missing_vector_ids: {},
      missing_bm25_ids: {},
      duplicate_source_count: 0,
    },
    retrieval: {
      top_k: 5,
      candidate_multiplier: 3,
      rrf_rank_constant: 60,
      dense_weight: 0.7,
      sparse_weight: 0.3,
      query_expansion_profile: 'none',
      candidate_selection_profile: 'none',
    },
    reranker: {
      provider: 'none',
      model: 'cross-encoder/mmarco-mMiniLMv2-L12-H384-v1',
      top_m: 15,
      fusion_rank_weight: 0.35,
    },
    no_answer: {
      min_score: 0.2,
      min_rerank_score: null,
      min_sources: 1,
      citation_required: true,
    },
    sqlite: { exists: true, total: docs, by_status: { ok: docs }, recent: [] },
    wal: { exists: true, pending_count: 0, pending: [], error: null },
  }
}

function makeDocsResponse(total: number): DocumentsListResponse {
  return {
    documents: [],
    total,
    demo_readonly: false,
  }
}

describe('useWorkbenchStore caching & deduplication', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('deduplicates concurrent overview requests and reuses fresh cache until forced', async () => {
    let resolveFetch!: (value: OverviewResponse) => void
    const overviewSpy = vi.spyOn(apiClient, 'getOverview').mockImplementation(
      () =>
        new Promise<OverviewResponse>((resolve) => {
          resolveFetch = resolve
        }),
    )

    const store = useWorkbenchStore()
    const p1 = store.refreshOverview()
    const p2 = store.refreshOverview()
    expect(overviewSpy).toHaveBeenCalledTimes(1)

    resolveFetch(makeOverview(3))
    await Promise.all([p1, p2])
    expect(store.overview?.documents).toBe(3)

    // Subsequent non-forced refresh within TTL hits cache
    await store.refreshOverview()
    expect(overviewSpy).toHaveBeenCalledTimes(1)

    // Forced refresh bypasses TTL cache
    overviewSpy.mockResolvedValueOnce(makeOverview(5))
    await store.refreshOverview({ force: true })
    expect(overviewSpy).toHaveBeenCalledTimes(2)
    expect(store.overview?.documents).toBe(5)
  })

  it('caches documents per collection and refreshes when collection changes or forced', async () => {
    const docsSpy = vi
      .spyOn(apiClient, 'listDocuments')
      .mockResolvedValueOnce(makeDocsResponse(10))
      .mockResolvedValueOnce(makeDocsResponse(4))
      .mockResolvedValueOnce(makeDocsResponse(11))

    const store = useWorkbenchStore()
    await store.refreshDocuments()
    await store.refreshDocuments()
    expect(docsSpy).toHaveBeenCalledTimes(1)

    // Switching collection triggers a fresh request
    await store.refreshDocuments('cn-tech-docs')
    expect(docsSpy).toHaveBeenCalledTimes(2)
    expect(docsSpy).toHaveBeenLastCalledWith('cn-tech-docs')

    // Force refresh bypasses TTL
    await store.refreshDocuments('cn-tech-docs', { force: true })
    expect(docsSpy).toHaveBeenCalledTimes(3)
  })
})
