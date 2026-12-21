// 功能：提供工作台双栏拖拽分栏的比例裁剪、坐标换算与本地持久化读写纯函数。

export const WORKSPACE_SPLIT_STORAGE_KEY = 'agent-mini-workspace-split-v1'
export const DEFAULT_QA_RATIO = 46
export const MIN_QA_RATIO = 30
export const MAX_QA_RATIO = 68

export function clampSplitRatio(ratio: number): number {
  if (!Number.isFinite(ratio)) return DEFAULT_QA_RATIO
  const rounded = Math.round(ratio * 10) / 10
  return Math.max(MIN_QA_RATIO, Math.min(MAX_QA_RATIO, rounded))
}

export function computeSplitRatioFromPointer(
  clientX: number,
  containerLeft: number,
  containerWidth: number,
): number {
  if (!Number.isFinite(containerWidth) || containerWidth <= 0) {
    return DEFAULT_QA_RATIO
  }
  const pct = ((clientX - containerLeft) / containerWidth) * 100
  return clampSplitRatio(pct)
}

export function loadSavedSplitRatio(storage?: Pick<Storage, 'getItem'>): number {
  try {
    const store = storage ?? (typeof window !== 'undefined' ? window.localStorage : undefined)
    if (!store) return DEFAULT_QA_RATIO
    const raw = store.getItem(WORKSPACE_SPLIT_STORAGE_KEY)
    if (!raw) return DEFAULT_QA_RATIO
    const parsed = Number.parseFloat(raw)
    return clampSplitRatio(parsed)
  } catch {
    return DEFAULT_QA_RATIO
  }
}

export function saveSplitRatio(ratio: number, storage?: Pick<Storage, 'setItem'>): void {
  try {
    const store = storage ?? (typeof window !== 'undefined' ? window.localStorage : undefined)
    if (!store) return
    store.setItem(WORKSPACE_SPLIT_STORAGE_KEY, String(clampSplitRatio(ratio)))
  } catch {
    // 隐私模式或存储配额受限时静默忽略
  }
}
