// 功能：管理多轮知识库问答历史会话、本地持久化存储与重试/删除操作。
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type {
  CitationItem,
  ClaimVerificationReport,
  RetrievalMode,
  RetrievalResultItem,
  SseAgentStepEvent,
  SseNoAnswerEvent,
  SseStageEvent,
  SseSynthesisSkippedEvent,
  TraceSummary,
} from '@/types/api'

export type TurnStatus = 'streaming' | 'done' | 'aborted' | 'error'

export interface ChatTurn {
  id: string
  query: string
  collection: string | null
  topK: number
  mode: RetrievalMode
  maxSteps?: number
  createdAt: string
  status: TurnStatus
  stages: SseStageEvent[]
  agentSteps: SseAgentStepEvent[]
  subQueries: string[]
  results: RetrievalResultItem[]
  citations: CitationItem[]
  answerable: boolean | null
  noAnswerReason: string | null
  answerText: string
  answerSource: 'llm' | 'extractive' | null
  verification: ClaimVerificationReport | null
  synthesisSkipped: SseSynthesisSkippedEvent | null
  noAnswer: SseNoAnswerEvent | null
  traceId: string | null
  traceSummary: TraceSummary | null
  elapsedMs: number | null
  errorMessage: string | null
}

export const CHAT_HISTORY_STORAGE_KEY = 'agent-mini-chat-turns-v1'
const MAX_STORED_TURNS = 30

function loadStoredTurns(): ChatTurn[] {
  if (typeof window === 'undefined') return []
  try {
    const raw = window.localStorage.getItem(CHAT_HISTORY_STORAGE_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed
      .filter((item): item is ChatTurn => Boolean(item && typeof item === 'object' && 'id' in item))
      .map((turn) => ({
        ...turn,
        mode: turn.mode === 'agentic' ? 'agentic' : 'standard',
        agentSteps: Array.isArray(turn.agentSteps) ? turn.agentSteps : [],
        subQueries: Array.isArray(turn.subQueries) ? turn.subQueries : [],
        answerSource: turn.answerSource ?? null,
        verification: turn.verification ?? null,
        status: turn.status === 'streaming' ? 'aborted' : turn.status,
      }))
      .slice(-MAX_STORED_TURNS)
  } catch {
    return []
  }
}

export const useChatStore = defineStore('chat', () => {
  const turns = ref<ChatTurn[]>(loadStoredTurns())

  function persist() {
    if (typeof window === 'undefined') return
    try {
      const trimmed = turns.value.slice(-MAX_STORED_TURNS)
      window.localStorage.setItem(CHAT_HISTORY_STORAGE_KEY, JSON.stringify(trimmed))
    } catch {
      // 存储空间受限时静默降级为内存态，不中断交互
    }
  }

  function createTurn(params: {
    query: string
    collection: string | null
    topK: number
    mode?: RetrievalMode
    maxSteps?: number
  }): ChatTurn {
    const turn: ChatTurn = {
      id: `turn-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      query: params.query.trim(),
      collection: params.collection,
      topK: params.topK,
      mode: params.mode ?? 'standard',
      maxSteps: params.maxSteps,
      createdAt: new Date().toISOString(),
      status: 'streaming',
      stages: [],
      agentSteps: [],
      subQueries: [],
      results: [],
      citations: [],
      answerable: null,
      noAnswerReason: null,
      answerText: '',
      answerSource: null,
      verification: null,
      synthesisSkipped: null,
      noAnswer: null,
      traceId: null,
      traceSummary: null,
      elapsedMs: null,
      errorMessage: null,
    }
    turns.value.push(turn)
    if (turns.value.length > MAX_STORED_TURNS) {
      turns.value = turns.value.slice(-MAX_STORED_TURNS)
    }
    persist()
    return turn
  }

  function updateTurn(turnId: string, patch: Partial<ChatTurn>, shouldPersist = false) {
    const target = turns.value.find((item) => item.id === turnId)
    if (!target) return
    Object.assign(target, patch)
    if (shouldPersist) persist()
  }

  function removeTurn(turnId: string) {
    turns.value = turns.value.filter((item) => item.id !== turnId)
    persist()
  }

  function clearTurns() {
    turns.value = []
    persist()
  }

  return {
    turns,
    createTurn,
    updateTurn,
    removeTurn,
    clearTurns,
    persist,
  }
})
