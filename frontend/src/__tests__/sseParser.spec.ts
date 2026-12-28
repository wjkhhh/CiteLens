// 功能：验证 SSE 缓冲区增量解析（粘包、半包、CRLF、注释、EOF）与 useSseQuery 流式状态机行为。
import { afterEach, describe, expect, it, vi } from 'vitest'
import { drainSseBuffer, useSseQuery } from '@/composables/useSseQuery'
import type {
  CitationItem,
  RetrievalResultItem,
  SseDoneEvent,
  SseErrorEvent,
  SseNoAnswerEvent,
  SseResultsEvent,
  SseStageEvent,
  SseSynthesisSkippedEvent,
  TraceSummary,
} from '@/types/api'

function createChunkedStream(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder()
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk))
      }
      controller.close()
    },
  })
}

function makeStage(
  stage: string,
  status: SseStageEvent['status'],
  elapsedMs = 12,
): SseStageEvent {
  return {
    stage,
    label: `阶段:${stage}`,
    method: 'hybrid',
    elapsed_ms: elapsedMs,
    status,
    details: {},
    error: null,
  }
}

function makeResultsPayload(overrides: Partial<SseResultsEvent> = {}): SseResultsEvent {
  const resultItem: RetrievalResultItem = {
    chunk_id: 'chunk-1',
    text: '检索命中内容片段',
    metadata: { source: 'handbook.pdf' },
    dense_score: 0.88,
    sparse_score: 6.2,
    fusion_score: 0.032,
    rerank_score: 0.91,
    best_score: 0.91,
    document_id: 'doc-1',
    page: 2,
    pages: [2],
    pdf_available: true,
    source_name: 'handbook.pdf',
  }
  const citation: CitationItem = {
    source: 'handbook.pdf',
    chunk_id: 'chunk-1',
    page: 2,
    pages: [2],
    score: 0.91,
    snippet: '检索命中内容片段',
    document_id: 'doc-1',
    pdf_available: true,
    source_name: 'handbook.pdf',
  }
  const traceSummary: TraceSummary = {
    trace_id: 'trace-001',
    total_elapsed_ms: 42,
    stage_timings: [{ stage: 'dense', label: '向量检索', method: 'chroma', elapsed_ms: 15 }],
    rerank_fallback: false,
    rerank_reason: null,
    warmup_state: 'ready',
  }
  return {
    query: 'RAG 架构是什么？',
    collection: 'default',
    top_k: 5,
    answerable: true,
    no_answer_reason: null,
    results: [resultItem],
    citations: [citation],
    trace_id: 'trace-001',
    trace_summary: traceSummary,
    stages: [],
    ...overrides,
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('drainSseBuffer', () => {
  it('parses a normal single SSE frame and defaults unnamed events to message', () => {
    const named = drainSseBuffer('event: stage\ndata: {"stage":"dense"}\n\n')
    expect(named.frames).toEqual([{ event: 'stage', data: '{"stage":"dense"}' }])
    expect(named.remaining).toBe('')

    const unnamed = drainSseBuffer('data: {"ok":true}\n\n')
    expect(unnamed.frames).toEqual([{ event: 'message', data: '{"ok":true}' }])
    expect(unnamed.remaining).toBe('')
  })

  it('splits sticky packets containing multiple frames in a single chunk', () => {
    const raw =
      'event: stage\ndata: {"stage":"started"}\n\n' +
      'event: answer_delta\ndata: {"index":0,"delta":"你好"}\n\n' +
      'event: done\ndata: {"elapsed_ms":35}\n\n'

    const drained = drainSseBuffer(raw)
    expect(drained.frames).toEqual([
      { event: 'stage', data: '{"stage":"started"}' },
      { event: 'answer_delta', data: '{"index":0,"delta":"你好"}' },
      { event: 'done', data: '{"elapsed_ms":35}' },
    ])
    expect(drained.remaining).toBe('')
  })

  it('preserves half-packet JSON split across two chunks until the boundary arrives', () => {
    const chunk1 = 'event: answer_delta\ndata: {"index":1,"del'
    const chunk2 = 'ta":"分段内容","accumulated_length":4}\n\n'

    const step1 = drainSseBuffer(chunk1, false)
    expect(step1.frames).toEqual([])
    expect(step1.remaining).toBe(chunk1)

    const step2 = drainSseBuffer(step1.remaining + chunk2, false)
    expect(step2.frames).toEqual([
      {
        event: 'answer_delta',
        data: '{"index":1,"delta":"分段内容","accumulated_length":4}',
      },
    ])
    expect(step2.remaining).toBe('')
  })

  it('normalizes CRLF line endings and frame delimiters', () => {
    const raw =
      'event: stage\r\ndata: {"stage":"bm25"}\r\n\r\n' +
      'event: done\r\ndata: {"elapsed_ms":18}\r\n\r\n'

    const drained = drainSseBuffer(raw)
    expect(drained.frames).toEqual([
      { event: 'stage', data: '{"stage":"bm25"}' },
      { event: 'done', data: '{"elapsed_ms":18}' },
    ])
    expect(drained.remaining).toBe('')
  })

  it('concatenates multi-line data fields with newline characters', () => {
    const raw = 'event: note\ndata: line-1\ndata: line-2\ndata:line-3\n\n'

    const drained = drainSseBuffer(raw)
    expect(drained.frames).toEqual([
      { event: 'note', data: 'line-1\nline-2\nline-3' },
    ])
    expect(drained.remaining).toBe('')
  })

  it('ignores standalone and inline SSE comment lines', () => {
    const raw =
      ': keepalive\n\n' +
      ': heartbeat before event\n' +
      'event: stage\n' +
      ': inline comment\n' +
      'data: {"stage":"rerank"}\n\n'

    const drained = drainSseBuffer(raw)
    expect(drained.frames).toEqual([{ event: 'stage', data: '{"stage":"rerank"}' }])
    expect(drained.remaining).toBe('')
  })

  it('flushes trailing frame on EOF only when flushFinal is true', () => {
    const trailing = 'event: done\ndata: {"elapsed_ms":99}'

    const buffered = drainSseBuffer(trailing, false)
    expect(buffered.frames).toEqual([])
    expect(buffered.remaining).toBe(trailing)

    const flushed = drainSseBuffer(buffered.remaining, true)
    expect(flushed.frames).toEqual([{ event: 'done', data: '{"elapsed_ms":99}' }])
    expect(flushed.remaining).toBe('')
  })
})

describe('useSseQuery', () => {
  it('handles full streaming lifecycle with stage transitions, results, deltas, and done', async () => {
    const startedStage = makeStage('started', 'running', 0)
    const denseRunning = makeStage('dense', 'running', 5)
    const denseDone = makeStage('dense', 'done', 14)
    const resultsPayload = makeResultsPayload()
    const donePayload: SseDoneEvent = {
      trace_id: 'trace-final',
      answerable: true,
      no_answer_reason: null,
      elapsed_ms: 88,
      stage_count: 2,
    }

    const fullWire =
      `event: stage\ndata: ${JSON.stringify(startedStage)}\n\n` +
      `: keepalive\n\n` +
      `event: stage\ndata: ${JSON.stringify(denseRunning)}\n\n` +
      `event: stage\ndata: ${JSON.stringify(denseDone)}\n\n` +
      `event: results\ndata: ${JSON.stringify(resultsPayload)}\n\n` +
      `event: answer_delta\ndata: ${JSON.stringify({ index: 0, delta: '检索增强生成', accumulated_length: 6 })}\n\n` +
      `event: answer_delta\ndata: ${JSON.stringify({ index: 1, delta: '结合知识库与大模型。', accumulated_length: 16 })}\n\n` +
      `event: done\ndata: ${JSON.stringify(donePayload)}\n\n`

    // 刻意在 JSON 与帧边界中间切分，同时验证流式消费时的半包与粘包拼接
    const splitPointA = Math.floor(fullWire.length * 0.27)
    const splitPointB = Math.floor(fullWire.length * 0.63)
    const stream = createChunkedStream([
      fullWire.slice(0, splitPointA),
      fullWire.slice(splitPointA, splitPointB),
      fullWire.slice(splitPointB),
    ])

    const fetchMock = vi.fn().mockResolvedValue(
      new Response(stream, {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const sse = useSseQuery()
    await sse.startQuery({ query: '  RAG 架构是什么？  ', topK: 5, collection: 'docs' })

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [requestUrl, requestInit] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(requestUrl).toBe('/api/query/stream')
    expect(requestInit.method).toBe('POST')
    expect(JSON.parse(String(requestInit.body))).toEqual({
      query: 'RAG 架构是什么？',
      top_k: 5,
      collection: 'docs',
    })

    expect(sse.status.value).toBe('done')
    expect(sse.currentQuery.value).toBe('RAG 架构是什么？')
    expect(sse.stages.value).toHaveLength(2)
    expect(sse.stages.value[0]).toMatchObject({ stage: 'started', status: 'done' })
    expect(sse.stages.value[1]).toMatchObject({ stage: 'dense', status: 'done', elapsed_ms: 14 })
    expect(sse.answerable.value).toBe(true)
    expect(sse.results.value).toHaveLength(1)
    expect(sse.citations.value).toHaveLength(1)
    expect(sse.traceSummary.value?.trace_id).toBe('trace-001')
    expect(sse.traceId.value).toBe('trace-final')
    expect(sse.answerText.value).toBe('检索增强生成结合知识库与大模型。')
    expect(sse.elapsedMs.value).toBe(88)
    expect(sse.errorMessage.value).toBeNull()
  })

  it('records synthesis_skipped event when LLM synthesis is bypassed', async () => {
    const skipped: SseSynthesisSkippedEvent = {
      reason: 'llm_disabled',
      message: '未配置外部 LLM，已仅返回检索证据',
      evidence_count: 3,
    }
    const donePayload: SseDoneEvent = {
      trace_id: 'trace-skip',
      answerable: true,
      no_answer_reason: null,
      elapsed_ms: 21,
      stage_count: 1,
    }
    const stream = createChunkedStream([
      `event: synthesis_skipped\ndata: ${JSON.stringify(skipped)}\n\n`,
      `event: done\ndata: ${JSON.stringify(donePayload)}\n\n`,
    ])

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(stream, { status: 200 })))

    const sse = useSseQuery()
    await sse.startQuery({ query: '查看配置', topK: 3 })

    expect(sse.status.value).toBe('done')
    expect(sse.synthesisSkipped.value).toEqual(skipped)
    expect(sse.answerText.value).toBe('')
    expect(sse.elapsedMs.value).toBe(21)
  })

  it('records no_answer event and marks answerable false', async () => {
    const noAnswerPayload: SseNoAnswerEvent = {
      reason: 'low_confidence',
      explanation: '最高相关度低于阈值，拒答以避免幻觉',
      thresholds: {
        min_score: 0.45,
        confidence_score: 0.12,
        min_rerank_score: 0.3,
        rerank_confidence_score: 0.1,
        min_sources: 1,
        citation_required: true,
      },
    }
    const donePayload: SseDoneEvent = {
      trace_id: 'trace-na',
      answerable: false,
      no_answer_reason: 'low_confidence',
      elapsed_ms: 19,
      stage_count: 2,
    }
    const stream = createChunkedStream([
      `event: stage\ndata: ${JSON.stringify(makeStage('started', 'running', 0))}\n\n`,
      `event: no_answer\ndata: ${JSON.stringify(noAnswerPayload)}\n\n`,
      `event: done\ndata: ${JSON.stringify(donePayload)}\n\n`,
    ])

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(stream, { status: 200 })))

    const sse = useSseQuery()
    await sse.startQuery({ query: '不存在的指标', topK: 5 })

    expect(sse.status.value).toBe('done')
    expect(sse.stages.value[0]).toMatchObject({ stage: 'started', status: 'done' })
    expect(sse.answerable.value).toBe(false)
    expect(sse.noAnswerReason.value).toBe('low_confidence')
    expect(sse.noAnswer.value).toEqual(noAnswerPayload)
  })

  it('handles SSE error frame without overwriting error status on trailing done', async () => {
    const sseError: SseErrorEvent = {
      code: 'retrieval_failed',
      error_type: 'RuntimeError',
      message: '索引后端暂不可用',
    }
    const donePayload: SseDoneEvent = {
      trace_id: 'trace-err',
      answerable: false,
      no_answer_reason: null,
      elapsed_ms: 10,
      stage_count: 1,
    }
    const stream = createChunkedStream([
      `event: error\ndata: ${JSON.stringify(sseError)}\n\n`,
      `event: done\ndata: ${JSON.stringify(donePayload)}\n\n`,
    ])

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(stream, { status: 200 })))

    const sse = useSseQuery()
    await sse.startQuery({ query: '故障排查', topK: 4 })

    expect(sse.status.value).toBe('error')
    expect(sse.errorMessage.value).toBe('索引后端暂不可用')
  })

  it('handles HTTP non-2xx JSON message, detail, and plain-text fallbacks', async () => {
    const sse = useSseQuery()

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ message: '查询参数非法' }), {
          status: 400,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    )
    await sse.startQuery({ query: 'test', topK: 5 })
    expect(sse.status.value).toBe('error')
    expect(sse.errorMessage.value).toBe('查询参数非法')

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: '模型服务超时' }), {
          status: 504,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    )
    await sse.startQuery({ query: 'test', topK: 5 })
    expect(sse.status.value).toBe('error')
    expect(sse.errorMessage.value).toBe('模型服务超时')

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response('Bad Gateway', { status: 502 })),
    )
    await sse.startQuery({ query: 'test', topK: 5 })
    expect(sse.status.value).toBe('error')
    expect(sse.errorMessage.value).toBe('流式请求失败 (HTTP 502)')
  })

  it('transitions to aborted when abort() cancels an in-flight stream', async () => {
    const encoder = new TextEncoder()
    let signalFirstChunkArrived: (() => void) | null = null
    const firstChunkArrived = new Promise<void>((resolve) => {
      signalFirstChunkArrived = resolve
    })

    const fetchMock = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      const abortSignal = init?.signal
      let emitted = false
      const stream = new ReadableStream<Uint8Array>({
        pull(controller) {
          if (!emitted) {
            emitted = true
            const frame = `event: stage\ndata: ${JSON.stringify(makeStage('started', 'running', 0))}\n\n`
            controller.enqueue(encoder.encode(frame))
            signalFirstChunkArrived?.()
            return
          }
          return new Promise<void>((_resolve, reject) => {
            const onAbort = () => {
              reject(new DOMException('The operation was aborted.', 'AbortError'))
            }
            if (abortSignal?.aborted) {
              onAbort()
              return
            }
            abortSignal?.addEventListener('abort', onAbort, { once: true })
          })
        },
      })
      return Promise.resolve(new Response(stream, { status: 200 }))
    })
    vi.stubGlobal('fetch', fetchMock)

    const sse = useSseQuery()
    const queryPromise = sse.startQuery({ query: '长流式回答', topK: 5 })

    await firstChunkArrived
    sse.abort()
    await queryPromise

    expect(sse.status.value).toBe('aborted')
    expect(sse.errorMessage.value).toBeNull()
  })

  it('ignores blank queries and clears state on reset()', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)

    const sse = useSseQuery()
    await sse.startQuery({ query: '   ', topK: 5 })
    expect(fetchMock).not.toHaveBeenCalled()
    expect(sse.status.value).toBe('idle')

    sse.answerText.value = '临时答案'
    sse.status.value = 'done'
    sse.reset()
    expect(sse.status.value).toBe('idle')
    expect(sse.answerText.value).toBe('')
    expect(sse.currentQuery.value).toBe('')
  })

  it('handles agent_step and verification SSE frames and forwards mode/verify_claims payload', async () => {
    const rawFrames = [
      'event: agent_step\ndata: {"step_index":1,"action":"plan_subqueries","tool":"query_planner","title":"拆解为 2 个子问题","status":"done","elapsed_ms":1.1,"summary":"拆解成功","input":{},"output":{"sub_queries":["Q1","Q2"]},"hits":[]}\n\n',
      `event: results\ndata: ${JSON.stringify({ ...makeResultsPayload(), mode: 'agentic', answer_source: 'extractive', sub_queries: ['Q1', 'Q2'] })}\n\n`,
      'event: answer_delta\ndata: {"index":0,"delta":"RAG 架构结合检索与生成 [1]。","accumulated_length":16}\n\n',
      'event: verification\ndata: {"answer_source":"extractive","method":"deterministic_lexical_numeric_v1","total_claims":1,"supported_count":1,"weak_count":0,"unsupported_count":0,"supported_ratio":1,"grounded_ratio":1,"elapsed_ms":0.9,"claims":[{"index":1,"text":"RAG 架构结合检索与生成 [1]。","status":"supported","support_score":0.92,"cited_indices":[1],"matched_chunk_id":"chunk-1","matched_document_id":"doc-1","matched_source_name":"handbook.pdf","matched_page":2,"matched_pages":[2],"evidence_snippet":"检索命中内容片段","reason":"吻合"}]}\n\n',
      'event: done\ndata: {"trace_id":"trace-001","answerable":true,"no_answer_reason":null,"elapsed_ms":55,"stage_count":2,"mode":"agentic","step_count":1,"supported_ratio":1}\n\n',
    ]
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(createChunkedStream(rawFrames), { status: 200 }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const sse = useSseQuery()
    await sse.startQuery({
      query: '复合多跳问题',
      topK: 5,
      collection: 'cn-tech-docs',
      mode: 'agentic',
      maxSteps: 3,
      verifyClaims: true,
    })

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const sentBody = JSON.parse(String(fetchMock.mock.calls[0]?.[1]?.body))
    expect(sentBody).toMatchObject({
      query: '复合多跳问题',
      top_k: 5,
      mode: 'agentic',
      max_steps: 3,
      verify_claims: true,
    })
    expect(sse.mode.value).toBe('agentic')
    expect(sse.agentSteps.value).toHaveLength(1)
    expect(sse.subQueries.value).toEqual(['Q1', 'Q2'])
    expect(sse.answerSource.value).toBe('extractive')
    expect(sse.verification.value?.supported_count).toBe(1)
    expect(sse.status.value).toBe('done')
  })
})
