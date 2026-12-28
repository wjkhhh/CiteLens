// 功能：封装强类型 REST API 客户端与公网只读模式 403 异常识别。
import type {
  DemoReadOnlyPayload,
  DocumentDetailResponse,
  DocumentsListResponse,
  EvaluationDatasetItem,
  EvaluationRetrievalParams,
  EvaluationSummaryPayload,
  McpRpcEnvelope,
  OperationResultResponse,
  OverviewResponse,
  RerankerCapability,
  TracesListResponse,
} from '@/types/api'

export class ApiError extends Error {
  status: number
  code?: string
  isDemoReadOnly: boolean
  payload?: unknown

  constructor(message: string, status: number, payload?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.payload = payload
    const readonlyCandidate = payload as Partial<DemoReadOnlyPayload> | undefined
    this.code = typeof readonlyCandidate?.code === 'string' ? readonlyCandidate.code : undefined
    this.isDemoReadOnly = status === 403 && this.code === 'demo_readonly_mode'
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init)
  const text = await response.text()
  let parsed: unknown = null
  if (text) {
    try {
      parsed = JSON.parse(text)
    } catch {
      parsed = text
    }
  }
  if (!response.ok) {
    const record = parsed as Record<string, unknown> | null
    const message =
      (typeof record?.message === 'string' && record.message) ||
      (typeof record?.detail === 'string' && record.detail) ||
      `请求失败 (HTTP ${response.status})`
    throw new ApiError(message, response.status, parsed)
  }
  return parsed as T
}

export const apiClient = {
  getOverview(): Promise<OverviewResponse> {
    return requestJson<OverviewResponse>('/api/overview')
  },

  listDocuments(collection?: string): Promise<DocumentsListResponse> {
    const query = collection ? `?collection=${encodeURIComponent(collection)}` : ''
    return requestJson<DocumentsListResponse>(`/api/documents${query}`)
  },

  getDocument(documentId: string): Promise<DocumentDetailResponse> {
    return requestJson<DocumentDetailResponse>(
      `/api/documents/${encodeURIComponent(documentId)}`,
    )
  },

  getDocumentPdfUrl(documentId: string): string {
    return `/api/documents/${encodeURIComponent(documentId)}/pdf`
  },

  async uploadDocument(
    file: File,
    collection: string,
    autoIngest = true,
    force = false,
  ): Promise<OperationResultResponse> {
    const form = new FormData()
    form.append('file', file)
    form.append('collection', collection)
    form.append('auto_ingest', String(autoIngest))
    form.append('force', String(force))
    return requestJson<OperationResultResponse>('/api/documents/upload', {
      method: 'POST',
      body: form,
    })
  },

  deleteDocument(
    source: string,
    collection: string,
    confirmed: boolean,
  ): Promise<OperationResultResponse> {
    return requestJson<OperationResultResponse>('/api/documents', {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source, collection, confirmed }),
    })
  },

  rebuildDocument(source: string, collection: string): Promise<OperationResultResponse> {
    return requestJson<OperationResultResponse>('/api/documents/rebuild', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source, collection }),
    })
  },

  reconcile(repair = false, confirmed = false): Promise<OperationResultResponse> {
    return requestJson<OperationResultResponse>('/api/maintenance/reconcile', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ repair, confirmed }),
    })
  },

  recoverWal(confirmed: boolean): Promise<OperationResultResponse<{ recovered_count: number }>> {
    return requestJson<OperationResultResponse<{ recovered_count: number }>>(
      '/api/maintenance/recover',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirmed }),
      },
    )
  },

  listQueryTraces(params: {
    limit?: number
    offset?: number
    q?: string
    status?: string
  }): Promise<TracesListResponse> {
    const search = new URLSearchParams()
    if (params.limit) search.set('limit', String(params.limit))
    if (params.offset) search.set('offset', String(params.offset))
    if (params.q) search.set('q', params.q)
    if (params.status && params.status !== 'all') search.set('status', params.status)
    return requestJson<TracesListResponse>(`/api/traces/query?${search.toString()}`)
  },

  listIngestionTraces(params: {
    limit?: number
    offset?: number
    q?: string
    status?: string
  }): Promise<TracesListResponse> {
    const search = new URLSearchParams()
    if (params.limit) search.set('limit', String(params.limit))
    if (params.offset) search.set('offset', String(params.offset))
    if (params.q) search.set('q', params.q)
    if (params.status && params.status !== 'all') search.set('status', params.status)
    return requestJson<TracesListResponse>(`/api/traces/ingestion?${search.toString()}`)
  },

  invokeMcpRpc(message: Record<string, unknown>): Promise<McpRpcEnvelope> {
    return requestJson<McpRpcEnvelope>('/api/mcp/rpc', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(message),
    })
  },

  listEvaluationDatasets(): Promise<{
    datasets: EvaluationDatasetItem[]
    demo_readonly: boolean
    defaults?: EvaluationRetrievalParams
    reranker_capability?: RerankerCapability
  }> {
    return requestJson('/api/evaluation/datasets')
  },

  runEvaluation(params: {
    golden_path: string
    top_k: number
    quality_provider?: string
    confirmed_external?: boolean
    dense_weight?: number
    sparse_weight?: number
    min_score?: number
    candidate_multiplier?: number
    reranker_provider?: 'none' | 'cross_encoder'
    retrieval_mode?: 'standard' | 'agentic'
    agentic_max_steps?: number
  }): Promise<OperationResultResponse<EvaluationSummaryPayload>> {
    const body: Record<string, unknown> = {
      golden_path: params.golden_path,
      top_k: params.top_k,
      quality_provider: params.quality_provider ?? 'none',
      confirmed_external: params.confirmed_external ?? false,
    }
    if (typeof params.dense_weight === 'number') body.dense_weight = params.dense_weight
    if (typeof params.sparse_weight === 'number') body.sparse_weight = params.sparse_weight
    if (typeof params.min_score === 'number') body.min_score = params.min_score
    if (typeof params.candidate_multiplier === 'number') {
      body.candidate_multiplier = params.candidate_multiplier
    }
    if (params.reranker_provider) {
      body.reranker_provider = params.reranker_provider
    }
    if (params.retrieval_mode) {
      body.retrieval_mode = params.retrieval_mode
    }
    if (typeof params.agentic_max_steps === 'number') {
      body.agentic_max_steps = params.agentic_max_steps
    }
    return requestJson<OperationResultResponse<EvaluationSummaryPayload>>('/api/evaluation/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
  },
}
