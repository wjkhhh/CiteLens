// 功能：验证 useChatStore 多轮会话增删改、localStorage 持久化及异常/中断态恢复逻辑。
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  CHAT_HISTORY_STORAGE_KEY,
  useChatStore,
  type ChatTurn,
} from '@/stores/chat'

function makePersistedTurn(overrides: Partial<ChatTurn> = {}): ChatTurn {
  return {
    id: 'turn-seed-1',
    query: '默认问题',
    collection: 'default',
    topK: 5,
    createdAt: '2026-01-01T00:00:00.000Z',
    status: 'done',
    stages: [],
    results: [],
    citations: [],
    answerable: true,
    noAnswerReason: null,
    answerText: '已生成的回答',
    synthesisSkipped: null,
    noAnswer: null,
    traceId: 'trace-1',
    traceSummary: null,
    elapsedMs: 45,
    errorMessage: null,
    ...overrides,
  }
}

beforeEach(() => {
  window.localStorage.clear()
  setActivePinia(createPinia())
  vi.restoreAllMocks()
})

describe('useChatStore', () => {
  it('creates, updates, removes, and clears turns while syncing CHAT_HISTORY_STORAGE_KEY', () => {
    const store = useChatStore()
    expect(store.turns).toEqual([])

    const first = store.createTurn({ query: '  什么是 RRF？  ', collection: 'docs', topK: 5 })
    expect(first.query).toBe('什么是 RRF？')
    expect(first.collection).toBe('docs')
    expect(first.topK).toBe(5)
    expect(first.status).toBe('streaming')
    expect(store.turns).toHaveLength(1)

    const savedAfterCreate = JSON.parse(
      window.localStorage.getItem(CHAT_HISTORY_STORAGE_KEY) ?? '[]',
    ) as ChatTurn[]
    expect(savedAfterCreate).toHaveLength(1)
    expect(savedAfterCreate[0]?.id).toBe(first.id)

    // 默认 shouldPersist = false：仅更新内存态，不写回 localStorage
    store.updateTurn(first.id, { answerText: '流式增量片段' })
    expect(store.turns[0]?.answerText).toBe('流式增量片段')
    const savedBeforePersist = JSON.parse(
      window.localStorage.getItem(CHAT_HISTORY_STORAGE_KEY) ?? '[]',
    ) as ChatTurn[]
    expect(savedBeforePersist[0]?.answerText).toBe('')

    // shouldPersist = true：同步写入 localStorage
    store.updateTurn(first.id, { status: 'done', answerText: '完整回答', elapsedMs: 64 }, true)
    const savedAfterPersist = JSON.parse(
      window.localStorage.getItem(CHAT_HISTORY_STORAGE_KEY) ?? '[]',
    ) as ChatTurn[]
    expect(savedAfterPersist[0]?.status).toBe('done')
    expect(savedAfterPersist[0]?.answerText).toBe('完整回答')
    expect(savedAfterPersist[0]?.elapsedMs).toBe(64)

    // 不存在的 turnId 不应抛错或污染状态
    store.updateTurn('missing-id', { answerText: 'ignored' }, true)
    expect(store.turns).toHaveLength(1)

    const second = store.createTurn({ query: '第二轮问题', collection: null, topK: 3 })
    expect(store.turns).toHaveLength(2)

    store.removeTurn(first.id)
    expect(store.turns.map((t) => t.id)).toEqual([second.id])
    const savedAfterRemove = JSON.parse(
      window.localStorage.getItem(CHAT_HISTORY_STORAGE_KEY) ?? '[]',
    ) as ChatTurn[]
    expect(savedAfterRemove.map((t) => t.id)).toEqual([second.id])

    store.clearTurns()
    expect(store.turns).toEqual([])
    expect(window.localStorage.getItem(CHAT_HISTORY_STORAGE_KEY)).toBe('[]')
  })

  it('degrades cleanly to [] when localStorage contains corrupted or non-array JSON', () => {
    window.localStorage.setItem(CHAT_HISTORY_STORAGE_KEY, '{corrupted-json!!!')
    setActivePinia(createPinia())
    const storeFromCorrupted = useChatStore()
    expect(storeFromCorrupted.turns).toEqual([])

    window.localStorage.setItem(CHAT_HISTORY_STORAGE_KEY, JSON.stringify({ notAnArray: true }))
    setActivePinia(createPinia())
    const storeFromObject = useChatStore()
    expect(storeFromObject.turns).toEqual([])
  })

  it('normalizes persisted streaming turns to aborted while preserving terminal statuses', () => {
    const persisted = [
      makePersistedTurn({ id: 'turn-streaming', status: 'streaming', answerText: '半截回答' }),
      makePersistedTurn({ id: 'turn-done', status: 'done', answerText: '已完成' }),
      makePersistedTurn({ id: 'turn-error', status: 'error', errorMessage: '请求失败' }),
      { invalidEntryWithoutId: true },
    ]
    window.localStorage.setItem(CHAT_HISTORY_STORAGE_KEY, JSON.stringify(persisted))

    setActivePinia(createPinia())
    const store = useChatStore()

    expect(store.turns).toHaveLength(3)
    expect(store.turns[0]).toMatchObject({
      id: 'turn-streaming',
      status: 'aborted',
      answerText: '半截回答',
    })
    expect(store.turns[1]).toMatchObject({ id: 'turn-done', status: 'done' })
    expect(store.turns[2]).toMatchObject({ id: 'turn-error', status: 'error' })
  })

  it('caps stored history to the latest 30 turns and tolerates storage quota failures', () => {
    const store = useChatStore()
    for (let i = 1; i <= 35; i += 1) {
      store.createTurn({ query: `问题 ${i}`, collection: null, topK: 5 })
    }

    expect(store.turns).toHaveLength(30)
    expect(store.turns[0]?.query).toBe('问题 6')
    expect(store.turns[29]?.query).toBe('问题 35')

    const setItemSpy = vi.spyOn(window.localStorage, 'setItem').mockImplementation(() => {
      throw new DOMException('QuotaExceededError', 'QuotaExceededError')
    })

    expect(() => {
      store.createTurn({ query: '配额受限仍可继续', collection: null, topK: 5 })
    }).not.toThrow()
    expect(setItemSpy).toHaveBeenCalled()
    expect(store.turns[29]?.query).toBe('配额受限仍可继续')
  })
})
