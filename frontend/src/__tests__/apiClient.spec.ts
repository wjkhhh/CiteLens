// 功能：验证 ApiError 只读模式识别、HTTP 异常兜底与 apiClient 请求序列化逻辑。
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, apiClient } from '@/api/client'
import type { OverviewResponse, TracesListResponse } from '@/types/api'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('ApiError and error handling', () => {
  it('identifies HTTP 403 demo_readonly_mode payload as isDemoReadOnly', async () => {
    const readonlyPayload = {
      status: 'forbidden',
      code: 'demo_readonly_mode',
      message: '当前为公网只读演示环境，写操作已锁定',
    }
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify(readonlyPayload), {
          status: 403,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    )

    let caught: unknown
    try {
      await apiClient.deleteDocument('manual.pdf', 'default', true)
    } catch (err) {
      caught = err
    }

    expect(caught).toBeInstanceOf(ApiError)
    const apiErr = caught as ApiError
    expect(apiErr.name).toBe('ApiError')
    expect(apiErr.status).toBe(403)
    expect(apiErr.code).toBe('demo_readonly_mode')
    expect(apiErr.isDemoReadOnly).toBe(true)
    expect(apiErr.message).toBe('当前为公网只读演示环境，写操作已锁定')
    expect(apiErr.payload).toEqual(readonlyPayload)
  })

  it('sets isDemoReadOnly to false for regular HTTP 403 without demo_readonly_mode', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({ status: 'forbidden', code: 'permission_denied', message: '无权访问该资源' }),
          {
            status: 403,
            headers: { 'Content-Type': 'application/json' },
          },
        ),
      ),
    )

    let caught: unknown
    try {
      await apiClient.rebuildDocument('manual.pdf', 'default')
    } catch (err) {
      caught = err
    }

    expect(caught).toBeInstanceOf(ApiError)
    const apiErr = caught as ApiError
    expect(apiErr.status).toBe(403)
    expect(apiErr.code).toBe('permission_denied')
    expect(apiErr.isDemoReadOnly).toBe(false)
    expect(apiErr.message).toBe('无权访问该资源')

    // 非 403 状态即使携带相同 code 也不应判定为只读演示锁定
    const non403 = new ApiError('conflict', 409, { code: 'demo_readonly_mode' })
    expect(non403.isDemoReadOnly).toBe(false)
  })

  it('falls back cleanly for HTTP 500 with detail JSON, plain text, or empty body', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: 'Chroma 索引读取异常' }), {
          status: 500,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    )
    await expect(apiClient.getOverview()).rejects.toMatchObject({
      name: 'ApiError',
      status: 500,
      message: 'Chroma 索引读取异常',
      isDemoReadOnly: false,
    })

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response('Internal Server Error plain text', { status: 500 })),
    )
    let plainErr: unknown
    try {
      await apiClient.getOverview()
    } catch (err) {
      plainErr = err
    }
    expect(plainErr).toBeInstanceOf(ApiError)
    expect((plainErr as ApiError).status).toBe(500)
    expect((plainErr as ApiError).message).toBe('请求失败 (HTTP 500)')
    expect((plainErr as ApiError).payload).toBe('Internal Server Error plain text')
    expect((plainErr as ApiError).isDemoReadOnly).toBe(false)

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 500 })))
    await expect(apiClient.getOverview()).rejects.toMatchObject({
      status: 500,
      message: '请求失败 (HTTP 500)',
      payload: null,
    })
  })
})

describe('apiClient endpoints and URL serialization', () => {
  it('fetches /api/overview and returns parsed payload in getOverview', async () => {
    const overviewMock = {
      project: 'agent-mini',
      demo_readonly: true,
      default_collection: 'default',
      collections: ['default'],
      pdf_parser: 'pymupdf',
      llm_answer_enabled: true,
      vision_enabled: false,
      image_captions_in_retrieval: false,
      providers: {
        embedding: 'local',
        vector_store: 'chroma',
        sparse_store: 'bm25',
        reranker: 'none',
        llm: 'openai',
      },
      documents: 3,
      expected_chunks: 42,
      present_vector_records: 42,
      present_bm25_records: 42,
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
        dense_weight: 0.6,
        sparse_weight: 0.4,
        query_expansion_profile: 'default',
        candidate_selection_profile: 'default',
      },
      reranker: {
        provider: 'none',
        model: '',
        top_m: 10,
        fusion_rank_weight: 0.2,
      },
      no_answer: {
        min_score: 0.25,
        min_rerank_score: null,
        min_sources: 1,
        citation_required: true,
      },
      sqlite: {
        exists: true,
        total: 3,
        by_status: { success: 3 },
        recent: [],
      },
      wal: {
        exists: false,
        pending_count: 0,
        pending: [],
        error: null,
      },
    } satisfies OverviewResponse

    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(overviewMock), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const data = await apiClient.getOverview()
    expect(fetchMock).toHaveBeenCalledWith('/api/overview', undefined)
    expect(data).toEqual(overviewMock)
  })

  it('serializes listQueryTraces query parameters and omits status when set to all', async () => {
    const emptyTraces: TracesListResponse = {
      total: 0,
      raw_total: 0,
      limit: 20,
      offset: 10,
      records: [],
      invalid_lines: [],
      missing: false,
    }
    const fetchMock = vi
      .fn()
      .mockImplementation(() =>
        Promise.resolve(new Response(JSON.stringify(emptyTraces), { status: 200 })),
      )
    vi.stubGlobal('fetch', fetchMock)

    await apiClient.listQueryTraces({
      limit: 20,
      offset: 10,
      q: '混合检索 & RRF',
      status: 'error',
    })
    const firstUrl = fetchMock.mock.calls[0]?.[0] as string
    const parsedFirst = new URL(firstUrl, 'http://localhost')
    expect(parsedFirst.pathname).toBe('/api/traces/query')
    expect(parsedFirst.searchParams.get('limit')).toBe('20')
    expect(parsedFirst.searchParams.get('offset')).toBe('10')
    expect(parsedFirst.searchParams.get('q')).toBe('混合检索 & RRF')
    expect(parsedFirst.searchParams.get('status')).toBe('error')

    await apiClient.listQueryTraces({
      limit: 15,
      offset: 0,
      q: '',
      status: 'all',
    })
    const secondUrl = fetchMock.mock.calls[1]?.[0] as string
    const parsedSecond = new URL(secondUrl, 'http://localhost')
    expect(parsedSecond.pathname).toBe('/api/traces/query')
    expect(parsedSecond.searchParams.get('limit')).toBe('15')
    expect(parsedSecond.searchParams.has('offset')).toBe(false)
    expect(parsedSecond.searchParams.has('q')).toBe(false)
    expect(parsedSecond.searchParams.has('status')).toBe(false)
  })

  it('URL-encodes documentId in getDocumentPdfUrl', () => {
    expect(apiClient.getDocumentPdfUrl('doc-simple')).toBe('/api/documents/doc-simple/pdf')
    expect(apiClient.getDocumentPdfUrl('folder/技术白皮书 #1?v=2')).toBe(
      `/api/documents/${encodeURIComponent('folder/技术白皮书 #1?v=2')}/pdf`,
    )
  })
})
