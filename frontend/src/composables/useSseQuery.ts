// 功能：实现基于 fetch + ReadableStream 与 AbortController 的自研 SSE 检索问答 Hook，妥善处理粘包与半包。
import { ref } from 'vue'
import type {
  CitationItem,
  ClaimVerificationReport,
  RetrievalMode,
  RetrievalResultItem,
  SseAgentStepEvent,
  SseAnswerDeltaEvent,
  SseDoneEvent,
  SseErrorEvent,
  SseNoAnswerEvent,
  SseResultsEvent,
  SseStageEvent,
  SseSynthesisSkippedEvent,
  TraceSummary,
} from '@/types/api'

export type StreamStatus = 'idle' | 'streaming' | 'done' | 'aborted' | 'error'

export interface ParsedSseFrame {
  event: string
  data: string
}

/**
 * 增量解析 SSE 文本缓冲区，分离完整帧并保留尾部半包等待下一批字节。
 */
export function drainSseBuffer(
  buffer: string,
  flushFinal = false,
): { frames: ParsedSseFrame[]; remaining: string } {
  const normalized = buffer.replace(/\r\n/g, '\n').replace(/\r/g, '\n')
  const frames: ParsedSseFrame[] = []
  let cursor = 0

  while (true) {
    const boundary = normalized.indexOf('\n\n', cursor)
    if (boundary === -1) break
    const block = normalized.slice(cursor, boundary)
    cursor = boundary + 2
    const parsed = parseSseBlock(block)
    if (parsed) frames.push(parsed)
  }

  let remaining = normalized.slice(cursor)
  if (flushFinal && remaining.trim()) {
    const parsed = parseSseBlock(remaining)
    if (parsed) frames.push(parsed)
    remaining = ''
  }
  return { frames, remaining }
}

function parseSseBlock(block: string): ParsedSseFrame | null {
  let eventName = 'message'
  const dataLines: string[] = []
  for (const rawLine of block.split('\n')) {
    if (!rawLine || rawLine.startsWith(':')) continue
    const sep = rawLine.indexOf(':')
    const field = sep === -1 ? rawLine : rawLine.slice(0, sep)
    let value = sep === -1 ? '' : rawLine.slice(sep + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') {
      eventName = value || 'message'
    } else if (field === 'data') {
      dataLines.push(value)
    }
  }
  if (!dataLines.length) return null
  return { event: eventName, data: dataLines.join('\n') }
}

export function useSseQuery() {
  const status = ref<StreamStatus>('idle')
  const currentQuery = ref('')
  const mode = ref<RetrievalMode>('standard')
  const stages = ref<SseStageEvent[]>([])
  const agentSteps = ref<SseAgentStepEvent[]>([])
  const subQueries = ref<string[]>([])
  const results = ref<RetrievalResultItem[]>([])
  const citations = ref<CitationItem[]>([])
  const answerable = ref<boolean | null>(null)
  const noAnswerReason = ref<string | null>(null)
  const answerText = ref('')
  const answerSource = ref<'llm' | 'extractive' | null>(null)
  const verification = ref<ClaimVerificationReport | null>(null)
  const synthesisSkipped = ref<SseSynthesisSkippedEvent | null>(null)
  const noAnswer = ref<SseNoAnswerEvent | null>(null)
  const traceId = ref<string | null>(null)
  const traceSummary = ref<TraceSummary | null>(null)
  const elapsedMs = ref<number | null>(null)
  const errorMessage = ref<string | null>(null)

  let activeController: AbortController | null = null

  function reset() {
    abort()
    status.value = 'idle'
    currentQuery.value = ''
    mode.value = 'standard'
    stages.value = []
    agentSteps.value = []
    subQueries.value = []
    results.value = []
    citations.value = []
    answerable.value = null
    noAnswerReason.value = null
    answerText.value = ''
    answerSource.value = null
    verification.value = null
    synthesisSkipped.value = null
    noAnswer.value = null
    traceId.value = null
    traceSummary.value = null
    elapsedMs.value = null
    errorMessage.value = null
  }

  function abort() {
    if (activeController) {
      activeController.abort()
      activeController = null
    }
  }

  function completeStartedStage() {
    const idx = stages.value.findIndex((item) => item.stage === 'started' && item.status === 'running')
    if (idx >= 0) {
      const current = stages.value[idx]!
      stages.value.splice(idx, 1, { ...current, status: 'done' })
    }
  }

  function applyStageEvent(stageEvent: SseStageEvent) {
    if (stageEvent.stage !== 'started') {
      completeStartedStage()
    }
    const existingIndex = stages.value.findIndex((item) => item.stage === stageEvent.stage)
    if (existingIndex >= 0) {
      stages.value.splice(existingIndex, 1, stageEvent)
    } else {
      stages.value.push(stageEvent)
    }
  }

  function applyAgentStepEvent(stepEvent: SseAgentStepEvent) {
    completeStartedStage()
    const existingIndex = agentSteps.value.findIndex(
      (item) => item.step_index === stepEvent.step_index,
    )
    if (existingIndex >= 0) {
      agentSteps.value.splice(existingIndex, 1, stepEvent)
    } else {
      agentSteps.value.push(stepEvent)
    }
  }

  function dispatchFrame(frame: ParsedSseFrame) {
    let payload: unknown
    try {
      payload = JSON.parse(frame.data)
    } catch {
      return
    }
    switch (frame.event) {
      case 'stage':
        applyStageEvent(payload as SseStageEvent)
        break
      case 'agent_step':
        applyAgentStepEvent(payload as SseAgentStepEvent)
        break
      case 'results': {
        const data = payload as SseResultsEvent
        answerable.value = data.answerable
        noAnswerReason.value = data.no_answer_reason
        results.value = data.results
        citations.value = data.citations
        traceId.value = data.trace_id
        traceSummary.value = data.trace_summary
        if (data.mode) mode.value = data.mode
        if (data.answer_source !== undefined) answerSource.value = data.answer_source
        if (Array.isArray(data.sub_queries)) subQueries.value = data.sub_queries
        if (Array.isArray(data.agent_steps) && !agentSteps.value.length) {
          agentSteps.value = data.agent_steps
        }
        break
      }
      case 'answer_delta': {
        const data = payload as SseAnswerDeltaEvent
        answerText.value += data.delta
        break
      }
      case 'verification': {
        const report = payload as ClaimVerificationReport
        verification.value = report
        if (report.answer_source === 'llm' || report.answer_source === 'extractive') {
          answerSource.value = report.answer_source
        }
        break
      }
      case 'synthesis_skipped':
        synthesisSkipped.value = payload as SseSynthesisSkippedEvent
        break
      case 'no_answer':
        noAnswer.value = payload as SseNoAnswerEvent
        answerable.value = false
        noAnswerReason.value = (payload as SseNoAnswerEvent).reason
        break
      case 'error': {
        const data = payload as SseErrorEvent
        errorMessage.value = data.message || '流式检索出现错误'
        status.value = 'error'
        break
      }
      case 'done': {
        completeStartedStage()
        const data = payload as SseDoneEvent
        elapsedMs.value = data.elapsed_ms
        if (data.trace_id) traceId.value = data.trace_id
        if (status.value === 'streaming') status.value = 'done'
        break
      }
      default:
        break
    }
  }

  async function startQuery(params: {
    query: string
    topK: number
    collection?: string | null
    mode?: RetrievalMode
    maxSteps?: number
    verifyClaims?: boolean
  }): Promise<void> {
    const trimmed = params.query.trim()
    if (!trimmed) return

    abort()
    const controller = new AbortController()
    activeController = controller

    const requestedMode: RetrievalMode = params.mode ?? 'standard'
    status.value = 'streaming'
    currentQuery.value = trimmed
    mode.value = requestedMode
    stages.value = []
    agentSteps.value = []
    subQueries.value = []
    results.value = []
    citations.value = []
    answerable.value = null
    noAnswerReason.value = null
    answerText.value = ''
    answerSource.value = null
    verification.value = null
    synthesisSkipped.value = null
    noAnswer.value = null
    traceId.value = null
    traceSummary.value = null
    elapsedMs.value = null
    errorMessage.value = null

    try {
      const requestBody: Record<string, unknown> = {
        query: trimmed,
        top_k: params.topK,
        collection: params.collection || null,
      }
      if (params.mode !== undefined) requestBody.mode = requestedMode
      if (typeof params.maxSteps === 'number') requestBody.max_steps = params.maxSteps
      if (typeof params.verifyClaims === 'boolean') requestBody.verify_claims = params.verifyClaims

      const response = await fetch('/api/query/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'text/event-stream',
        },
        body: JSON.stringify(requestBody),
        signal: controller.signal,
      })

      if (!response.ok) {
        const raw = await response.text()
        let msg = `流式请求失败 (HTTP ${response.status})`
        try {
          const parsed = JSON.parse(raw) as Record<string, unknown>
          if (typeof parsed.message === 'string') msg = parsed.message
          else if (typeof parsed.detail === 'string') msg = parsed.detail
        } catch {
          // keep fallback message
        }
        errorMessage.value = msg
        status.value = 'error'
        return
      }

      if (!response.body) {
        errorMessage.value = '浏览器不支持 ReadableStream 流式响应。'
        status.value = 'error'
        return
      }

      const reader = response.body.getReader()
      const decoder = new TextDecoder('utf-8')
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const drained = drainSseBuffer(buffer, false)
        buffer = drained.remaining
        for (const frame of drained.frames) {
          dispatchFrame(frame)
        }
      }

      buffer += decoder.decode()
      const finalDrained = drainSseBuffer(buffer, true)
      for (const frame of finalDrained.frames) {
        dispatchFrame(frame)
      }

      if (status.value === 'streaming') {
        status.value = 'done'
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        status.value = 'aborted'
        return
      }
      errorMessage.value = err instanceof Error ? err.message : '网络连接中断，请重试。'
      status.value = 'error'
    } finally {
      if (activeController === controller) {
        activeController = null
      }
    }
  }

  return {
    status,
    currentQuery,
    mode,
    stages,
    agentSteps,
    subQueries,
    results,
    citations,
    answerable,
    noAnswerReason,
    answerText,
    answerSource,
    verification,
    synthesisSkipped,
    noAnswer,
    traceId,
    traceSummary,
    elapsedMs,
    errorMessage,
    startQuery,
    abort,
    reset,
  }
}
