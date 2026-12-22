<!-- 功能：基于按需加载的 pdfjs-dist 渲染 PDF 物理页，支持文档实例 LRU 缓存、分块抽屉懒加载与高亮定位。 -->
<script setup lang="ts">
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  FileText,
  Layers,
  Loader2,
  Maximize2,
  ZoomIn,
  ZoomOut,
} from 'lucide-vue-next'
import type { PDFDocumentProxy, RenderTask, TextItem } from 'pdfjs-dist/types/src/display/api'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { apiClient } from '@/api/client'
import type { DocumentChunkItem } from '@/types/api'
import { clampPdfPage, cleanPdfChunkText, extractHighlightTokens } from '@/utils/pdfHighlight'

type PdfJsModule = typeof import('pdfjs-dist')

const MAX_CACHED_PDF_DOCS = 3
const MAX_CACHED_DOC_CHUNKS = 8

let pdfjsModulePromise: Promise<PdfJsModule> | null = null
let resolvedPdfjsModule: PdfJsModule | null = null

async function loadPdfjs(): Promise<PdfJsModule> {
  if (resolvedPdfjsModule) return resolvedPdfjsModule
  if (!pdfjsModulePromise) {
    pdfjsModulePromise = import('pdfjs-dist').then((mod) => {
      mod.GlobalWorkerOptions.workerSrc = new URL(
        'pdfjs-dist/build/pdf.worker.min.mjs',
        import.meta.url,
      ).toString()
      resolvedPdfjsModule = mod
      return mod
    })
  }
  return pdfjsModulePromise
}

interface HighlightBox {
  left: number
  top: number
  width: number
  height: number
}

const props = defineProps<{
  documentId: string | null
  documentName: string | null
  targetPage: number | null
  targetPages: number[]
  activeChunkId: string | null
  highlightSnippet: string | null
  pdfAvailable: boolean
}>()

const emit = defineEmits<{
  (e: 'select-chunk', chunk: DocumentChunkItem): void
}>()

const stageRef = ref<HTMLDivElement | null>(null)
const canvasRef = ref<HTMLCanvasElement | null>(null)
const pdfDoc = shallowRef<PDFDocumentProxy | null>(null)
const currentPage = ref(1)
const pageInput = ref('1')
const pageCount = ref(0)
const fitWidth = ref(true)
const zoom = ref(1.05)
const loadingPdf = ref(false)
const pdfError = ref<string | null>(null)
const highlightBoxes = ref<HighlightBox[]>([])
const activeHighlightIndex = ref(0)
const viewportSize = ref({ width: 0, height: 0 })

const drawerOpen = ref(false)
const docChunks = ref<DocumentChunkItem[]>([])
const chunksLoaded = ref(false)
const loadingChunks = ref(false)
const pdfDocCache = new Map<string, PDFDocumentProxy>()
const docChunksCache = new Map<string, DocumentChunkItem[]>()
let loadedKey: string | null = null
let renderGeneration = 0
let loadGeneration = 0
let chunksLoadGeneration = 0
let activeRenderTask: RenderTask | null = null
let resizeObserver: ResizeObserver | null = null
let resizeTimer: number | null = null

const activeTokens = computed(() => extractHighlightTokens(props.highlightSnippet))

async function cancelActiveRender() {
  const task = activeRenderTask
  if (!task) return
  activeRenderTask = null
  try {
    task.cancel()
    await task.promise
  } catch {
    // 忽略 pdfjs RenderingCancelledException
  }
}

function rememberPdfDoc(docId: string, doc: PDFDocumentProxy) {
  pdfDocCache.delete(docId)
  pdfDocCache.set(docId, doc)
  while (pdfDocCache.size > MAX_CACHED_PDF_DOCS) {
    const oldestKey = pdfDocCache.keys().next().value as string | undefined
    if (!oldestKey || oldestKey === docId) break
    const evicted = pdfDocCache.get(oldestKey)
    pdfDocCache.delete(oldestKey)
    if (evicted && evicted !== pdfDoc.value) {
      void evicted.destroy().catch(() => undefined)
    }
  }
}

function rememberDocChunks(docId: string, chunks: DocumentChunkItem[]) {
  docChunksCache.delete(docId)
  docChunksCache.set(docId, chunks)
  while (docChunksCache.size > MAX_CACHED_DOC_CHUNKS) {
    const oldestKey = docChunksCache.keys().next().value as string | undefined
    if (!oldestKey) break
    docChunksCache.delete(oldestKey)
  }
}

async function destroyAllCachedPdfs() {
  await cancelActiveRender()
  const docs = new Set<PDFDocumentProxy>(pdfDocCache.values())
  if (pdfDoc.value) docs.add(pdfDoc.value)
  pdfDocCache.clear()
  pdfDoc.value = null
  pageCount.value = 0
  highlightBoxes.value = []
  await Promise.all(
    Array.from(docs, (doc) =>
      doc.destroy().catch(() => {
        // ignore teardown errors
      }),
    ),
  )
}

async function ensureDocChunks(docId: string | null) {
  if (!docId) {
    docChunks.value = []
    chunksLoaded.value = false
    loadingChunks.value = false
    return
  }
  const cached = docChunksCache.get(docId)
  if (cached) {
    docChunksCache.delete(docId)
    docChunksCache.set(docId, cached)
    docChunks.value = cached
    chunksLoaded.value = true
    loadingChunks.value = false
    return
  }
  const myGen = ++chunksLoadGeneration
  loadingChunks.value = true
  try {
    const detail = await apiClient.getDocument(docId)
    if (myGen !== chunksLoadGeneration || props.documentId !== docId) return
    rememberDocChunks(docId, detail.payload.chunks)
    docChunks.value = detail.payload.chunks
    chunksLoaded.value = true
  } catch {
    if (myGen !== chunksLoadGeneration || props.documentId !== docId) return
    docChunks.value = []
    chunksLoaded.value = false
  } finally {
    if (myGen === chunksLoadGeneration) {
      loadingChunks.value = false
    }
  }
}

async function loadDocument(docId: string | null, pdfAvailable: boolean) {
  const nextKey = `${docId ?? ''}:${pdfAvailable ? '1' : '0'}`
  if (nextKey === loadedKey && (docId === null || pdfDoc.value !== null || pdfError.value !== null)) {
    return
  }
  loadedKey = nextKey
  const myLoadGen = ++loadGeneration
  await cancelActiveRender()
  if (myLoadGen !== loadGeneration) return
  pdfError.value = null

  if (!docId) {
    pdfDoc.value = null
    pageCount.value = 0
    highlightBoxes.value = []
    docChunks.value = []
    chunksLoaded.value = false
    return
  }

  const cachedChunks = docChunksCache.get(docId)
  if (cachedChunks) {
    docChunks.value = cachedChunks
    chunksLoaded.value = true
  } else {
    docChunks.value = []
    chunksLoaded.value = false
    if (drawerOpen.value || !pdfAvailable) {
      void ensureDocChunks(docId)
    }
  }

  if (!pdfAvailable) {
    pdfDoc.value = null
    pageCount.value = 0
    highlightBoxes.value = []
    pdfError.value = '该文档源 PDF 暂不可读取，已为你打开分块原文对照。'
    drawerOpen.value = true
    void ensureDocChunks(docId)
    return
  }

  const cachedDoc = pdfDocCache.get(docId)
  if (cachedDoc) {
    rememberPdfDoc(docId, cachedDoc)
    pdfDoc.value = cachedDoc
    pageCount.value = cachedDoc.numPages
    const initial = clampPdfPage(props.targetPage ?? props.targetPages[0] ?? 1, cachedDoc.numPages)
    currentPage.value = initial
    pageInput.value = String(initial)
    loadingPdf.value = false
    await nextTick()
    if (myLoadGen !== loadGeneration) return
    await renderCurrentPage(true)
    return
  }

  pdfDoc.value = null
  pageCount.value = 0
  highlightBoxes.value = []
  loadingPdf.value = true
  try {
    const pdfjsLib = await loadPdfjs()
    if (myLoadGen !== loadGeneration) return
    const task = pdfjsLib.getDocument({
      url: apiClient.getDocumentPdfUrl(docId),
      withCredentials: false,
    })
    const loaded = await task.promise
    if (myLoadGen !== loadGeneration) {
      rememberPdfDoc(docId, loaded)
      return
    }
    rememberPdfDoc(docId, loaded)
    pdfDoc.value = loaded
    pageCount.value = loaded.numPages
    const initial = clampPdfPage(props.targetPage ?? props.targetPages[0] ?? 1, loaded.numPages)
    currentPage.value = initial
    pageInput.value = String(initial)
    loadingPdf.value = false
    await nextTick()
    if (myLoadGen !== loadGeneration) return
    await renderCurrentPage(true)
  } catch (err) {
    if (myLoadGen !== loadGeneration) return
    pdfError.value = err instanceof Error ? `PDF 渲染失败：${err.message}` : 'PDF 渲染失败。'
    drawerOpen.value = true
    loadingPdf.value = false
    void ensureDocChunks(docId)
  }
}

function computeEffectiveScale(baseWidth: number): number {
  if (!fitWidth.value) return zoom.value
  const stageWidth = stageRef.value?.clientWidth ?? 0
  if (stageWidth <= 80 || baseWidth <= 0) return zoom.value
  const available = Math.max(280, stageWidth - 36)
  const fitted = available / baseWidth
  const clamped = Math.max(0.6, Math.min(1.65, fitted))
  zoom.value = Number(clamped.toFixed(2))
  return clamped
}

async function renderCurrentPage(scrollToHighlight = false) {
  const doc = pdfDoc.value
  const canvas = canvasRef.value
  if (!doc || !canvas) return

  const myGen = ++renderGeneration
  await cancelActiveRender()
  if (myGen !== renderGeneration || pdfDoc.value !== doc) return

  const pageNum = clampPdfPage(currentPage.value, doc.numPages)
  currentPage.value = pageNum
  pageInput.value = String(pageNum)

  const page = await doc.getPage(pageNum)
  if (myGen !== renderGeneration || pdfDoc.value !== doc) return

  const unscaled = page.getViewport({ scale: 1 })
  const scale = computeEffectiveScale(unscaled.width)
  const viewport = page.getViewport({ scale })
  const dpr = window.devicePixelRatio || 1

  canvas.width = Math.floor(viewport.width * dpr)
  canvas.height = Math.floor(viewport.height * dpr)
  canvas.style.width = `${viewport.width}px`
  canvas.style.height = `${viewport.height}px`
  viewportSize.value = { width: viewport.width, height: viewport.height }

  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, viewport.width, viewport.height)

  const task = page.render({ canvasContext: ctx, viewport })
  activeRenderTask = task
  try {
    await task.promise
  } catch (err) {
    if (err instanceof Error && err.name === 'RenderingCancelledException') {
      return
    }
    if (myGen !== renderGeneration) return
    throw err
  } finally {
    if (activeRenderTask === task) {
      activeRenderTask = null
    }
  }
  if (myGen !== renderGeneration) return

  await computeHighlights(page, viewport, myGen, scrollToHighlight)
}

async function computeHighlights(
  page: Awaited<ReturnType<PDFDocumentProxy['getPage']>>,
  viewport: ReturnType<Awaited<ReturnType<PDFDocumentProxy['getPage']>>['getViewport']>,
  gen: number,
  scrollToHighlight: boolean,
) {
  const tokens = activeTokens.value
  if (!tokens.length) {
    highlightBoxes.value = []
    return
  }
  try {
    const pdfjsLib = await loadPdfjs()
    const content = await page.getTextContent()
    if (gen !== renderGeneration) return
    const boxes: HighlightBox[] = []
    for (const rawItem of content.items) {
      const item = rawItem as Partial<TextItem>
      if (typeof item.str !== 'string' || !item.str.trim() || !item.transform) continue
      const lower = item.str.toLowerCase()
      const hit = tokens.some((token) => lower.includes(token))
      if (!hit) continue

      const tx = pdfjsLib.Util.transform(viewport.transform, item.transform)
      const fontHeight = Math.hypot(tx[2] ?? 0, tx[3] ?? 0) || 12
      const width = (item.width ?? 24) * viewport.scale
      boxes.push({
        left: Math.max(0, (tx[4] ?? 0) - 2),
        top: Math.max(0, (tx[5] ?? 0) - fontHeight),
        width: Math.max(12, width + 4),
        height: Math.max(12, fontHeight * 1.15),
      })
      if (boxes.length >= 48) break
    }
    boxes.sort((a, b) => (a.top !== b.top ? a.top - b.top : a.left - b.left))
    highlightBoxes.value = boxes
    activeHighlightIndex.value = 0

    if (scrollToHighlight && boxes.length > 0 && stageRef.value) {
      await nextTick()
      scrollToHighlightBox(0)
    }
  } catch {
    highlightBoxes.value = []
    activeHighlightIndex.value = 0
  }
}

function scrollToHighlightBox(index: number) {
  const box = highlightBoxes.value[index]
  if (!box || !stageRef.value) return
  const targetScrollTop = Math.max(0, box.top - stageRef.value.clientHeight * 0.28)
  stageRef.value.scrollTo({ top: targetScrollTop, behavior: 'smooth' })
}

function stepHighlight(delta: number) {
  const total = highlightBoxes.value.length
  if (!total) return
  const nextIdx = (activeHighlightIndex.value + delta + total) % total
  activeHighlightIndex.value = nextIdx
  scrollToHighlightBox(nextIdx)
}

function goToPage(page: number, scrollToHighlight = false) {
  if (!pdfDoc.value) return
  const next = clampPdfPage(page, pageCount.value)
  currentPage.value = next
  pageInput.value = String(next)
  void renderCurrentPage(scrollToHighlight)
}

function commitPageInput() {
  if (!pdfDoc.value) return
  const parsed = Number.parseInt(pageInput.value.trim(), 10)
  if (Number.isNaN(parsed)) {
    pageInput.value = String(currentPage.value)
    return
  }
  const target = clampPdfPage(parsed, pageCount.value)
  pageInput.value = String(target)
  if (target !== currentPage.value) {
    goToPage(target, true)
  }
}

function toggleFitWidth() {
  fitWidth.value = !fitWidth.value
  void renderCurrentPage(false)
}

function changeZoom(delta: number) {
  fitWidth.value = false
  zoom.value = Number(Math.max(0.6, Math.min(2.2, zoom.value + delta)).toFixed(2))
  void renderCurrentPage(false)
}

function chunkPageNumber(chunk: DocumentChunkItem): number | null {
  const page = chunk.metadata?.page
  if (typeof page === 'number' && page >= 1) return page
  return null
}

function cleanChunkText(text: string | null): string {
  return cleanPdfChunkText(text)
}

function handleDrawerChunkClick(chunk: DocumentChunkItem) {
  const page = chunkPageNumber(chunk)
  if (page !== null && pdfDoc.value) {
    goToPage(page, true)
  }
  emit('select-chunk', chunk)
}

watch(
  () => [props.documentId, props.pdfAvailable] as const,
  ([docId, pdfAvailable]) => {
    void loadDocument(docId, pdfAvailable)
  },
  { immediate: true },
)

watch(drawerOpen, (open) => {
  if (open && props.documentId && !chunksLoaded.value && !loadingChunks.value) {
    void ensureDocChunks(props.documentId)
  }
})

watch(
  () => [props.targetPage, props.targetPages.join(','), props.highlightSnippet] as const,
  ([nextPage]) => {
    if (!pdfDoc.value) return
    const target = nextPage ?? props.targetPages[0]
    if (target && target !== currentPage.value) {
      goToPage(target, true)
    } else {
      void renderCurrentPage(true)
    }
  },
)

onMounted(() => {
  if (typeof ResizeObserver !== 'undefined' && stageRef.value) {
    resizeObserver = new ResizeObserver(() => {
      if (!fitWidth.value || !pdfDoc.value || !stageRef.value || stageRef.value.clientWidth <= 80) {
        return
      }
      if (resizeTimer !== null) window.clearTimeout(resizeTimer)
      resizeTimer = window.setTimeout(() => {
        void renderCurrentPage(false)
      }, 120)
    })
    resizeObserver.observe(stageRef.value)
  }
})

onBeforeUnmount(() => {
  if (resizeTimer !== null) window.clearTimeout(resizeTimer)
  resizeObserver?.disconnect()
  void destroyAllCachedPdfs()
})
</script>

<template>
  <section class="pdf-panel panel">
    <header class="panel-header pdf-toolbar">
      <div class="pdf-title-wrap">
        <FileText :size="14" class="muted-icon" />
        <span class="pdf-doc-name" :title="documentName ?? '原文预览'">
          {{ documentName ?? '选择左侧引用查看对应 PDF 原文' }}
        </span>
        <div v-if="targetPages.length" class="page-jumps">
          <button
            v-for="p in targetPages"
            :key="p"
            type="button"
            class="page-jump-btn mono"
            :class="{ active: p === currentPage }"
            @click="goToPage(p, true)"
          >
            第 {{ p }} 页
          </button>
        </div>
      </div>

      <div class="pdf-controls">
        <div v-if="pageCount > 0" class="control-group">
          <button
            class="btn btn-sm btn-ghost"
            type="button"
            :disabled="currentPage <= 1"
            title="上一页"
            @click="goToPage(currentPage - 1)"
          >
            <ChevronLeft :size="14" />
          </button>
          <label class="page-jump-field" title="输入目标页码后按回车直达">
            <input
              v-model="pageInput"
              class="page-input mono"
              inputmode="numeric"
              aria-label="跳转到指定页码"
              @keyup.enter="commitPageInput"
              @blur="commitPageInput"
            />
            <span class="mono page-total">/ {{ pageCount }}</span>
          </label>
          <button
            class="btn btn-sm btn-ghost"
            type="button"
            :disabled="currentPage >= pageCount"
            title="下一页"
            @click="goToPage(currentPage + 1)"
          >
            <ChevronRight :size="14" />
          </button>
        </div>

        <div v-if="pageCount > 0" class="control-group">
          <button class="btn btn-sm btn-ghost" type="button" title="缩小" @click="changeZoom(-0.15)">
            <ZoomOut :size="13" />
          </button>
          <span class="mono zoom-label">{{ Math.round(zoom * 100) }}%</span>
          <button class="btn btn-sm btn-ghost" type="button" title="放大" @click="changeZoom(0.15)">
            <ZoomIn :size="13" />
          </button>
          <button
            class="btn btn-sm btn-ghost"
            :class="{ 'fit-active': fitWidth }"
            type="button"
            title="自适应容器宽度"
            @click="toggleFitWidth"
          >
            <Maximize2 :size="12" />
            <span>适应宽度</span>
          </button>
        </div>

        <button
          class="btn btn-sm"
          :class="{ 'btn-primary': drawerOpen }"
          type="button"
          :disabled="!documentId"
          @click="drawerOpen = !drawerOpen"
        >
          <Layers :size="13" />
          <span>原文分块<template v-if="chunksLoaded"> ({{ docChunks.length }})</template></span>
        </button>
      </div>
    </header>

    <div class="pdf-workspace">
      <div ref="stageRef" class="pdf-stage">
        <div v-if="!documentId" class="empty-state">
          <FileText :size="28" />
          <div class="empty-state-title">PDF 原文对照区</div>
          <div class="empty-state-desc">
            在左侧提问后，点击任意回答中的引用角标，这里会自动切到对应文件、翻至命中页码并滚到高亮段落。
          </div>
        </div>

        <div v-else-if="loadingPdf" class="empty-state">
          <Loader2 :size="22" class="spin accent" />
          <div class="empty-state-title">正在渲染 PDF 页面...</div>
        </div>

        <div v-else-if="pdfError" class="empty-state">
          <FileText :size="24" />
          <div class="empty-state-title">当前无法加载源 PDF</div>
          <div class="empty-state-desc">{{ pdfError }}</div>
        </div>

        <div v-else class="canvas-scroll">
          <div
            class="canvas-frame"
            :style="{
              width: `${viewportSize.width}px`,
              height: `${viewportSize.height}px`,
            }"
          >
            <canvas ref="canvasRef" class="pdf-canvas" />
            <div class="highlight-layer" aria-hidden="true">
              <div
                v-for="(box, idx) in highlightBoxes"
                :key="idx"
                class="hl-box"
                :class="{ 'hl-active': idx === activeHighlightIndex }"
                :style="{
                  left: `${box.left}px`,
                  top: `${box.top}px`,
                  width: `${box.width}px`,
                  height: `${box.height}px`,
                }"
              />
            </div>
          </div>
          <div v-if="highlightBoxes.length > 0" class="hl-legend">
            <span>
              第 {{ currentPage }} 页命中 {{ highlightBoxes.length }} 处（当前第
              {{ activeHighlightIndex + 1 }} 处）
            </span>
            <div v-if="highlightBoxes.length > 1" class="hl-nav">
              <button
                type="button"
                class="hl-nav-btn"
                title="定位上一处命中文本"
                @click="stepHighlight(-1)"
              >
                <ChevronUp :size="12" />
                <span>上一处</span>
              </button>
              <button
                type="button"
                class="hl-nav-btn"
                title="定位下一处命中文本"
                @click="stepHighlight(1)"
              >
                <span>下一处</span>
                <ChevronDown :size="12" />
              </button>
            </div>
          </div>
        </div>
      </div>

      <aside v-if="drawerOpen && documentId" class="chunk-drawer">
        <div class="drawer-head">
          <span>文档分块原文</span>
          <span class="mono muted">{{ docChunks.length }} 段</span>
        </div>

        <div v-if="loadingChunks" class="drawer-body">
          <div v-for="n in 4" :key="n" class="skeleton" style="height: 68px; margin-bottom: 8px" />
        </div>

        <div v-else class="drawer-body">
          <button
            v-for="chunk in docChunks"
            :key="chunk.chunk_id"
            type="button"
            class="chunk-item"
            :class="{ active: chunk.chunk_id === activeChunkId }"
            @click="handleDrawerChunkClick(chunk)"
          >
            <div class="chunk-item-head">
              <span class="mono chunk-id">{{ chunk.chunk_id.slice(-12) }}</span>
              <span v-if="chunkPageNumber(chunk)" class="badge mono">
                第 {{ chunkPageNumber(chunk) }} 页
              </span>
            </div>
            <p class="chunk-snippet">{{ cleanChunkText(chunk.text) }}</p>
          </button>
        </div>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.pdf-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 540px;
  min-width: 0;
  overflow: hidden;
}

.pdf-toolbar {
  flex-wrap: wrap;
  padding: 9px 13px;
  gap: 8px;
}

.pdf-title-wrap {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 190px;
  flex: 1 1 240px;
}

.muted-icon {
  color: var(--text-muted);
  flex-shrink: 0;
}

.accent {
  color: var(--accent);
}

.pdf-doc-name {
  font-size: 12.5px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.page-jumps {
  display: inline-flex;
  gap: 4px;
  flex-shrink: 0;
}

.page-jump-btn {
  border: 1px solid var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent);
  border-radius: 5px;
  padding: 1px 6px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}

.page-jump-btn.active {
  background: var(--accent);
  color: #ffffff;
  border-color: var(--accent);
}

.pdf-controls {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.control-group {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  padding: 1px 3px;
}

.fit-active {
  color: var(--accent);
  background: var(--accent-soft);
}

.page-jump-field {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 0 3px;
}

.page-input {
  width: 42px;
  height: 22px;
  padding: 0 4px;
  text-align: center;
  font-size: 11.5px;
  color: var(--text-primary);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: 4px;
  outline: none;
}

.page-input:focus {
  border-color: var(--accent);
}

.page-total,
.zoom-label {
  font-size: 11px;
  color: var(--text-secondary);
  padding: 0 3px;
}

.pdf-workspace {
  flex: 1;
  min-height: 0;
  display: flex;
  overflow: hidden;
}

.pdf-stage {
  flex: 1;
  min-width: 0;
  background: var(--bg-subtle);
  overflow: auto;
  display: flex;
  flex-direction: column;
}

.canvas-scroll {
  padding: 16px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}

.canvas-frame {
  position: relative;
  background: #ffffff;
  border-radius: 4px;
  box-shadow: var(--shadow-md);
  overflow: hidden;
}

.pdf-canvas {
  display: block;
}

.highlight-layer {
  position: absolute;
  inset: 0;
  pointer-events: none;
}

.hl-box {
  position: absolute;
  border-radius: 2px;
  background: rgba(250, 204, 21, 0.34);
  outline: 1px solid rgba(202, 138, 4, 0.6);
  transition: background 0.15s ease, outline-color 0.15s ease;
}

.hl-box.hl-active {
  background: rgba(245, 158, 11, 0.45);
  outline: 2px solid rgba(180, 83, 9, 0.95);
  z-index: 2;
}

.hl-legend {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 11.5px;
  color: var(--warning);
  background: var(--bg-surface);
  border: 1px solid var(--warning-border);
  padding: 4px 10px;
  border-radius: 999px;
}

.hl-nav {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.hl-nav-btn {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  border: 1px solid var(--warning-border);
  background: var(--warning-soft);
  color: var(--warning);
  border-radius: 999px;
  padding: 1px 7px;
  font-family: inherit;
  font-size: 11px;
  cursor: pointer;
}

.hl-nav-btn:hover {
  background: var(--bg-elevated);
}

.chunk-drawer {
  width: 270px;
  flex-shrink: 0;
  border-left: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.drawer-head {
  padding: 9px 12px;
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  font-weight: 600;
}

.muted {
  color: var(--text-muted);
  font-weight: 500;
}

.drawer-body {
  flex: 1;
  overflow-y: auto;
  padding: 9px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.chunk-item {
  text-align: left;
  width: 100%;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  border-radius: var(--radius-sm);
  padding: 8px 9px;
  cursor: pointer;
  color: inherit;
  transition: border-color 0.14s ease, background 0.14s ease;
}

.chunk-item:hover {
  border-color: var(--border-strong);
}

.chunk-item.active {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.chunk-item-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  margin-bottom: 4px;
}

.chunk-id {
  font-size: 11px;
  color: var(--text-muted);
}

.chunk-snippet {
  margin: 0;
  font-size: 12px;
  color: var(--text-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 4;
  -webkit-box-orient: vertical;
  overflow: hidden;
  white-space: pre-wrap;
}

.spin {
  animation: spin 0.9s linear infinite;
}

@keyframes spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}
</style>
