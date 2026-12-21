// 功能：管理工作台全局运行态、只读演示标识、主题切换、文档列表与通知队列。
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

const THEME_STORAGE_KEY = 'agent-mini-workbench-theme'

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

  async function refreshOverview() {
    loadingOverview.value = true
    try {
      overview.value = await apiClient.getOverview()
      apiReachable.value = true
    } catch (err) {
      apiReachable.value = false
      handleActionError(err, '无法连接后端 API 服务')
    } finally {
      loadingOverview.value = false
    }
  }

  async function refreshDocuments(collection?: string) {
    loadingDocuments.value = true
    try {
      const response = await apiClient.listDocuments(collection)
      documents.value = response.documents
      apiReachable.value = true
    } catch (err) {
      handleActionError(err, '加载文档列表失败')
    } finally {
      loadingDocuments.value = false
    }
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
    refreshOverview,
    refreshDocuments,
    bootstrap,
  }
})
