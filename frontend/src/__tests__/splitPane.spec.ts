// 功能：验证工作台拖拽分栏比例工具函数的边界夹紧、指针换算与本地存储容错行为。
import { describe, expect, it } from 'vitest'
import {
  DEFAULT_QA_RATIO,
  MAX_QA_RATIO,
  MIN_QA_RATIO,
  WORKSPACE_SPLIT_STORAGE_KEY,
  clampSplitRatio,
  computeSplitRatioFromPointer,
  loadSavedSplitRatio,
  saveSplitRatio,
} from '@/utils/splitPane'

describe('splitPane utilities', () => {
  it('clamps ratio within safe desktop bounds and handles invalid numbers', () => {
    expect(clampSplitRatio(10)).toBe(MIN_QA_RATIO)
    expect(clampSplitRatio(95)).toBe(MAX_QA_RATIO)
    expect(clampSplitRatio(52.36)).toBe(52.4)
    expect(clampSplitRatio(Number.NaN)).toBe(DEFAULT_QA_RATIO)
    expect(clampSplitRatio(Number.POSITIVE_INFINITY)).toBe(DEFAULT_QA_RATIO)
  })

  it('computes clamped split percentage from pointer X coordinates', () => {
    expect(computeSplitRatioFromPointer(600, 100, 1000)).toBe(50)
    expect(computeSplitRatioFromPointer(150, 100, 1000)).toBe(MIN_QA_RATIO)
    expect(computeSplitRatioFromPointer(980, 100, 1000)).toBe(MAX_QA_RATIO)
    expect(computeSplitRatioFromPointer(500, 100, 0)).toBe(DEFAULT_QA_RATIO)
  })

  it('persists and restores split ratio with graceful fallback on storage errors', () => {
    const mem = new Map<string, string>()
    const fakeStorage = {
      getItem: (k: string) => mem.get(k) ?? null,
      setItem: (k: string, v: string) => {
        mem.set(k, v)
      },
    }

    expect(loadSavedSplitRatio(fakeStorage)).toBe(DEFAULT_QA_RATIO)
    saveSplitRatio(38.4, fakeStorage)
    expect(mem.get(WORKSPACE_SPLIT_STORAGE_KEY)).toBe('38.4')
    expect(loadSavedSplitRatio(fakeStorage)).toBe(38.4)

    // 损坏或越界缓存应安全回落/夹紧
    mem.set(WORKSPACE_SPLIT_STORAGE_KEY, 'not-a-number')
    expect(loadSavedSplitRatio(fakeStorage)).toBe(DEFAULT_QA_RATIO)
    mem.set(WORKSPACE_SPLIT_STORAGE_KEY, '999')
    expect(loadSavedSplitRatio(fakeStorage)).toBe(MAX_QA_RATIO)

    // 存储抛出异常时不应崩溃
    const brokenStorage = {
      getItem: () => {
        throw new Error('denied')
      },
      setItem: () => {
        throw new Error('quota exceeded')
      },
    }
    expect(() => saveSplitRatio(40, brokenStorage)).not.toThrow()
    expect(loadSavedSplitRatio(brokenStorage)).toBe(DEFAULT_QA_RATIO)
  })
})
