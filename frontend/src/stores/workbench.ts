// 功能：管理工作台全局运行态、只读演示标识、主题切换、文档列表与通知队列，内置并发去重与短时缓存。
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { ApiError, apiClient } from '@/api/client'
import type { DocumentSummary, OverviewResponse } from '@/types/api'

export type ThemeMode = 'light' | 'dark'

export interface ToastNotice {
  id: number
  kind: 'info' | 'success' | 'warning' | 'error'
  title: string
  detail?: string
}

export interface RefreshOptions {
  force?: boolean
}

const THEME_STORAGE_KEY = 'agent-mini-workbench-theme'
const DATA_FRESHNESS_MS = 15_000

function loadInitialTheme(): ThemeMode {
  if (typeof window === 'undefined') return 'light'
  const saved = window.localStorage.getItem(THEME_STORAGE_KEY)
  if (saved === 'dark' || saved === 'light') return saved
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export const useWorkbenchStore = defineStore('workbench', () => {
  const overview = ref<OverviewResponse | null>(null)
  const documents = ref<DocumentSummary[]>([])
  const loadingOverview = ref(false)
  const loadingDocuments = ref(false)
  const apiReachable = ref(true)
  const theme = ref<ThemeMode>(loadInitialTheme())
  const toasts = ref<ToastNotice[]>([])
  let nextToastId = 1

  let overviewFetchedAt = 0
  let documentsFetchedAt = 0
  let documentsFetchedCollection: string | undefined = undefined
  let inFlightOverview: Promise<void> | null = null
  let inFlightDocuments: Promise<void> | null = null
  let inFlightDocumentsCollection: string | undefined = undefined

  const demoReadonly = computed(() => Boolean(overview.value?.demo_readonly))
  const collections = computed(() => overview.value?.collections ?? ['default'])
  const defaultCollection = computed(() => overview.value?.default_collection ?? 'default')

  function applyTheme(next: ThemeMode) {
    theme.value = next
    if (typeof document !== 'undefined') {
      document.documentElement.dataset.theme = next
    }
    if (typeof window !== 'undefined') {
      window.localStorage.setItem(THEME_STORAGE_KEY, next)
    }
  }

  function toggleTheme() {
    applyTheme(theme.value === 'dark' ? 'light' : 'dark')
  }

  function notify(kind: ToastNotice['kind'], title: string, detail?: string) {
    const id = nextToastId++
    toasts.value.push({ id, kind, title, detail })
    window.setTimeout(() => {
      dismissToast(id)
    }, 4500)
  }

  function dismissToast(id: number) {
    toasts.value = toasts.value.filter((item) => item.id !== id)
  }

  function handleActionError(err: unknown, fallbackTitle: string) {
    if (err instanceof ApiError && err.isDemoReadOnly) {
      notify('warning', '公网只读演示模式已锁定写操作', err.message)
      return
    }
    const detail = err instanceof Error ? err.message : String(err)
    notify('error', fallbackTitle, detail)
  }

  function invalidateCache() {
    overviewFetchedAt = 0
    documentsFetchedAt = 0
  }

  async function refreshOverview(options: RefreshOptions = {}) {
    const force = Boolean(options.force)
    if (!force && overview.value && Date.now() - overviewFetchedAt < DATA_FRESHNESS_MS) {
      return
    }
    if (!force && inFlightOverview) {
      return inFlightOverview
    }

    const request = (async () => {
      loadingOverview.value = true
      try {
        overview.value = await apiClient.getOverview()
        overviewFetchedAt = Date.now()
        apiReachable.value = true
      } catch (err) {
        apiReachable.value = false
        handleActionError(err, '无法连接后端 API 服务')
      } finally {
        loadingOverview.value = false
        if (inFlightOverview === request) {
          inFlightOverview = null
        }
      }
    })()

    inFlightOverview = request
    return request
  }

  async function refreshDocuments(collection?: string, options: RefreshOptions = {}) {
    const force = Boolean(options.force)
    const normalizedCollection = collection || undefined
    if (
      !force &&
      documentsFetchedAt > 0 &&
      documentsFetchedCollection === normalizedCollection &&
      Date.now() - documentsFetchedAt < DATA_FRESHNESS_MS
    ) {
      return
    }
    if (!force && inFlightDocuments && inFlightDocumentsCollection === normalizedCollection) {
      return inFlightDocuments
    }

    const request = (async () => {
      loadingDocuments.value = true
      try {
        const response = await apiClient.listDocuments(normalizedCollection)
        documents.value = response.documents
        documentsFetchedCollection = normalizedCollection
        documentsFetchedAt = Date.now()
        apiReachable.value = true
      } catch (err) {
        handleActionError(err, '加载文档列表失败')
      } finally {
        loadingDocuments.value = false
        if (inFlightDocuments === request) {
          inFlightDocuments = null
          inFlightDocumentsCollection = undefined
        }
      }
    })()

    inFlightDocuments = request
    inFlightDocumentsCollection = normalizedCollection
    return request
  }

  async function bootstrap() {
    applyTheme(theme.value)
    await Promise.all([refreshOverview(), refreshDocuments()])
  }

  return {
    overview,
    documents,
    loadingOverview,
    loadingDocuments,
    apiReachable,
    theme,
    toasts,
    demoReadonly,
    collections,
    defaultCollection,
    applyTheme,
    toggleTheme,
    notify,
    dismissToast,
    handleActionError,
    invalidateCache,
    refreshOverview,
    refreshDocuments,
    bootstrap,
  }
})
