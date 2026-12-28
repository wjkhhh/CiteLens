// 功能：定义前端与 FastAPI Web 工作台交互的全部强类型数据结构。

export interface ProviderConfigSummary {
  embedding: string
  vector_store: string
  sparse_store: string
  reranker: string
  llm: string
}

export interface ReconcileSummary {
  missing_vector_ids: Record<string, string[]>
  missing_bm25_ids: Record<string, string[]>
  duplicate_source_count: number
}

export interface SqliteHistoryRow {
  file_hash: string
  file_name: string
  file_path: string
  file_size: number
  status: string
  processed_at: string
  error_msg: string | null
  chunk_count: number | null
}

export interface SqliteStats {
  exists: boolean
  total: number
  by_status: Record<string, number>
  recent: SqliteHistoryRow[]
  error?: string
}

export interface PendingWalItem {
  transaction_id: string
  source_path: string
  source_name: string
  collection: string
  new_ids_count: number
  new_manifest_id: string | null
}

export interface WalStats {
  exists: boolean
  pending_count: number
  pending: PendingWalItem[]
  error: string | null
}

export interface OverviewResponse {
  project: string
  demo_readonly: boolean
  default_collection: string
  collections: string[]
  pdf_parser: string
  llm_answer_enabled: boolean
  vision_enabled: boolean
  image_captions_in_retrieval: boolean
  providers: ProviderConfigSummary
  documents: number
  expected_chunks: number
  present_vector_records: number
  present_bm25_records: number
  consistent: boolean
  reconcile: ReconcileSummary
  retrieval: {
    top_k: number
    candidate_multiplier: number
    rrf_rank_constant: number
    dense_weight: number
    sparse_weight: number
    query_expansion_profile: string
    candidate_selection_profile: string
  }
  reranker: {
    provider: string
    model: string
    top_m: number
    fusion_rank_weight: number
  }
  no_answer: {
    min_score: number
    min_rerank_score: number | null
    min_sources: number
    citation_required: boolean
  }
  sqlite: SqliteStats
  wal: WalStats
}

export interface ParserMeta {
  parser?: string
  page_count?: number
  fallback_used?: boolean
  hybrid_mode?: string
  hybrid_physical_pages?: number
  hybrid_mapped_blocks?: number
  hybrid_low_confidence_blocks?: number
  pdf_quality?: {
    acceptable?: boolean
    non_whitespace_chars?: number
    alnum_chars?: number
    control_char_ratio?: number
    reasons?: string[]
  }
  parser_attempts?: Array<{
    parser: string
    status: string
    reason?: string
  }>
}

export interface DocumentSummary {
  document_id: string
  collection: string
  source_path: string
  source_name: string
  content_hash: string
  chunk_ids: string[]
  vector_store_ids: string[]
  bm25_doc_ids: string[]
  image_ids: string[]
  created_at: string
  chunk_count: number
  vector_record_count: number
  bm25_record_count: number
  pdf_available: boolean
  parser_meta: ParserMeta
}

export interface DocumentsListResponse {
  documents: DocumentSummary[]
  total: number
  demo_readonly: boolean
}

export interface ImageCaptionItem {
  image_id: string
  page: number | string | null
  source_ref: string
  caption: string
  provider?: string | null
  confidence?: number | null
}

export interface DocumentChunkItem {
  chunk_id: string
  text: string | null
  metadata: Record<string, unknown>
  image_captions: ImageCaptionItem[]
  storage: 'vector' | 'bm25' | 'missing'
}

export interface DocumentDetailResponse {
  status: string
  message: string
  payload: {
    manifest: DocumentSummary
    chunks: DocumentChunkItem[]
    source_name: string
    pdf_available: boolean
    parser_meta: ParserMeta
  }
}

export interface RetrievalResultItem {
  chunk_id: string
  text: string
  metadata: Record<string, unknown>
  dense_score: number | null
  sparse_score: number | null
  fusion_score: number | null
  rerank_score: number | null
  best_score: number | null
  document_id: string | null
  page: number | string | null
  pages: number[]
  pdf_available: boolean
  source_name: string
}

export interface CitationItem {
  source: string
  chunk_id: string
  page: number | string | null
  pages: number[]
  score: number | null
  snippet: string | null
  image_captions?: ImageCaptionItem[]
  document_id: string | null
  pdf_available: boolean
  source_name: string
}

export type RetrievalMode = 'standard' | 'agentic'

export type ClaimStatus = 'supported' | 'weak' | 'unsupported'

export interface AgentStepHit {
  chunk_id: string
  document_id: string | null
  source_name: string
  page: number | null
  pages: number[]
  score: number | null
  snippet: string
  pdf_available: boolean
}

export interface SseAgentStepEvent {
  step_index: number
  action: string
  tool: string
  title: string
  status: 'running' | 'done' | 'skipped' | 'error' | string
  elapsed_ms: number
  summary: string
  input: Record<string, unknown>
  output: Record<string, unknown>
  hits: AgentStepHit[]
}

export interface VerifiedClaimItem {
  index: number
  text: string
  status: ClaimStatus
  support_score: number
  cited_indices: number[]
  matched_chunk_id: string | null
  matched_document_id: string | null
  matched_source_name: string | null
  matched_page: number | null
  matched_pages: number[]
  evidence_snippet: string | null
  reason: string
}

export interface ClaimVerificationReport {
  answer_source: 'llm' | 'extractive' | string
  method: string
  total_claims: number
  supported_count: number
  weak_count: number
  unsupported_count: number
  supported_ratio: number
  grounded_ratio: number
  elapsed_ms: number
  claims: VerifiedClaimItem[]
}

export interface SseStageEvent {
  stage: string
  label: string
  method: string
  elapsed_ms: number
  status: 'running' | 'done' | 'error'
  details: Record<string, unknown>
  error: string | null
}

export interface TraceSummary {
  trace_id: string | null
  started_at?: string
  finished_at?: string | null
  total_elapsed_ms: number
  stage_timings: Array<{
    stage: string
    label: string
    method: string
    elapsed_ms: number
  }>
  rerank_fallback: boolean
  rerank_reason: string | null
  warmup_state: string | null
}

export interface SseResultsEvent {
  query: string
  collection: string | null
  top_k: number
  answerable: boolean
  no_answer_reason: string | null
  results: RetrievalResultItem[]
  citations: CitationItem[]
  trace_id: string | null
  trace_summary: TraceSummary
  stages: SseStageEvent[]
  mode?: RetrievalMode
  answer_source?: 'llm' | 'extractive' | null
  agent_steps?: SseAgentStepEvent[]
  sub_queries?: string[]
  planner?: string | null
}

export interface SseAnswerDeltaEvent {
  index: number
  delta: string
  accumulated_length: number
}

export interface SseSynthesisSkippedEvent {
  reason: string
  message: string
  evidence_count: number
}

export interface SseNoAnswerEvent {
  reason: string
  explanation: string
  thresholds: {
    min_score: number
    confidence_score: number | null
    min_rerank_score: number | null
    rerank_confidence_score: number | null
    min_sources: number
    citation_required: boolean
  }
}

export interface SseDoneEvent {
  trace_id: string | null
  answerable: boolean
  no_answer_reason: string | null
  elapsed_ms: number
  stage_count: number
  mode?: RetrievalMode
  step_count?: number
  supported_ratio?: number
}

export interface SseErrorEvent {
  code: string
  error_type: string
  message: string
}

export interface TraceStageRecord {
  stage: string
  method: string
  elapsed_ms: number
  details: Record<string, unknown>
  error: string | null
}

export interface TraceRecord {
  trace_id: string
  trace_type: 'query' | 'ingestion' | string
  started_at: string
  finished_at: string | null
  stages: TraceStageRecord[]
}

export interface TracesListResponse {
  total: number
  raw_total: number
  limit: number
  offset: number
  records: TraceRecord[]
  invalid_lines: number[]
  missing: boolean
}

export interface OperationResultResponse<T = Record<string, unknown>> {
  status: 'ok' | 'skip' | 'error'
  message: string
  payload: T
  sqlite?: SqliteStats
  wal?: WalStats
}

export interface McpRpcEnvelope {
  response: Record<string, unknown> | null
  elapsed_ms: number
  stderr_logs: string[]
}

export interface EvaluationDatasetItem {
  name: string
  path: string
  case_count: number
}

export interface EvaluationCaseResult {
  query: string
  collection?: string | null
  expected_answerable: boolean
  answered?: boolean
  actual_answerable?: boolean
  no_answer_reason?: string | null
  hit: number
  mrr: number
  no_answer_correct: number
  source_coverage: number
  evidence_text_recall?: number
  page_hit?: number
  page_rank?: number | null
  page_mrr?: number
  claim_grounded_rate?: number
  claim_supported_rate?: number
  agent_steps?: number
  sub_query_count?: number
  retrieved_chunk_ids?: string[]
  retrieved_sources?: string[]
}

export interface EvaluationRetrievalParams {
  dense_weight: number
  sparse_weight: number
  min_score: number
  top_k: number
  candidate_multiplier?: number
  reranker_provider?: 'none' | 'cross_encoder' | string
  reranker_model?: string | null
  retrieval_mode?: RetrievalMode | string
  agentic_max_steps?: number | null
}

export interface RerankerCapability {
  available: boolean
  model: string
  cached_locally: boolean
  warmed_up: boolean
  reason: string | null
}

export interface EvaluationTiming {
  total_ms: number
  eval_ms: number
  warmup_ms: number
  reranker_cache_hit: boolean | null
}

export interface EvaluationSummaryPayload {
  case_count: number
  averages: Record<string, number>
  cases: EvaluationCaseResult[]
  retrieval_params?: EvaluationRetrievalParams
  timing?: EvaluationTiming
  quality?: {
    provider: string
    status: string
    reason?: string
    averages?: Record<string, number>
  }
}

export interface DemoReadOnlyPayload {
  status: 'forbidden'
  code: 'demo_readonly_mode'
  message: string
}
