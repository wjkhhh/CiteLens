<!-- 功能：实现多轮流式文档问答与 PDF 物理页联动工作台，支持历史会话持久化、滚底防冲突与引用跳页高亮。 -->
<script setup lang="ts">
import {
  Activity,
  ArrowDown,
  BookOpen,
  Check,
  Copy,
  Info,
  RotateCw,
  Send,
  ShieldAlert,
  Sparkles,
  Square,
  Trash2,
  Zap,
} from 'lucide-vue-next'
import {
  computed,
  nextTick,
  onActivated,
  onBeforeUnmount,
  onDeactivated,
  onMounted,
  ref,
  watch,
} from 'vue'
import { useRouter } from 'vue-router'
import AgentTimelineCard from '@/components/AgentTimelineCard.vue'
import ClaimVerifiedAnswer from '@/components/ClaimVerifiedAnswer.vue'
import PdfViewerPanel from '@/components/PdfViewerPanel.vue'
import StagePipelineBar from '@/components/StagePipelineBar.vue'
import UiSelect, { type UiSelectOption } from '@/components/UiSelect.vue'
import { useSseQuery } from '@/composables/useSseQuery'
import { type ChatTurn, useChatStore } from '@/stores/chat'
import { useWorkbenchStore } from '@/stores/workbench'
import type {
  AgentStepHit,
  CitationItem,
  DocumentChunkItem,
  RetrievalMode,
  RetrievalResultItem,
  VerifiedClaimItem,
} from '@/types/api'
import {
  DEFAULT_QA_RATIO,
  MAX_QA_RATIO,
  MIN_QA_RATIO,
  clampSplitRatio,
  computeSplitRatioFromPointer,
  loadSavedSplitRatio,
  saveSplitRatio,
} from '@/utils/splitPane'

const store = useWorkbenchStore()
const chatStore = useChatStore()
const router = useRouter()
const sse = useSseQuery()

const queryInput = ref('')
const textareaRef = ref<HTMLTextAreaElement | null>(null)
const selectedCollection = ref<string>('')
const topK = ref<number>(5)
const retrievalMode = ref<RetrievalMode>('agentic')
const agenticMaxSteps = ref<number>(3)

const collectionOptions = computed<UiSelectOption<string>[]>(() => [
  { value: '', label: '全部集合' },
  ...store.collections.map((col) => ({ value: col, label: col })),
])

const topKOptions: UiSelectOption<number>[] = [
  { value: 3, label: '3 段' },
  { value: 5, label: '5 段' },
  { value: 8, label: '8 段' },
]
const activeTurnId = ref<string | null>(null)
const copiedTurnId = ref<string | null>(null)

const scrollRef = ref<HTMLDivElement | null>(null)
const workspaceGridRef = ref<HTMLDivElement | null>(null)
const userPinnedUp = ref(false)
const qaRatio = ref<number>(loadSavedSplitRatio())
const isResizing = ref(false)

const workspaceGridStyle = computed(() => ({
  '--qa-split': `${qaRatio.value}%`,
}))

function startSplitResize(event: PointerEvent) {
  if (event.button !== 0) return
  const target = event.currentTarget as HTMLElement | null
  target?.setPointerCapture?.(event.pointerId)
  isResizing.value = true
  updateSplitFromPointer(event.clientX)
}

function updateSplitFromPointer(clientX: number) {
  const grid = workspaceGridRef.value
  if (!grid) return
  const rect = grid.getBoundingClientRect()
  qaRatio.value = computeSplitRatioFromPointer(clientX, rect.left, rect.width)
}

function moveSplitResize(event: PointerEvent) {
  if (!isResizing.value) return
  updateSplitFromPointer(event.clientX)
}

function endSplitResize(event: PointerEvent) {
  if (!isResizing.value) return
  const target = event.currentTarget as HTMLElement | null
  if (target?.hasPointerCapture?.(event.pointerId)) {
    target.releasePointerCapture(event.pointerId)
  }
  isResizing.value = false
  saveSplitRatio(qaRatio.value)
}

function resetSplitRatio() {
  qaRatio.value = DEFAULT_QA_RATIO
  saveSplitRatio(DEFAULT_QA_RATIO)
}

function handleSplitKeydown(event: KeyboardEvent) {
  if (event.key === 'ArrowLeft') {
    event.preventDefault()
    qaRatio.value = clampSplitRatio(qaRatio.value - 2)
    saveSplitRatio(qaRatio.value)
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    qaRatio.value = clampSplitRatio(qaRatio.value + 2)
    saveSplitRatio(qaRatio.value)
  } else if (event.key === 'Home') {
    event.preventDefault()
    qaRatio.value = MIN_QA_RATIO
    saveSplitRatio(qaRatio.value)
  } else if (event.key === 'End') {
    event.preventDefault()
    qaRatio.value = MAX_QA_RATIO
    saveSplitRatio(qaRatio.value)
  } else if (event.key === 'Enter' || event.key === '0') {
    event.preventDefault()
    resetSplitRatio()
  }
}

const activeDocumentId = ref<string | null>(null)
const activeDocumentName = ref<string | null>(null)
const activeTargetPage = ref<number | null>(null)
const activeTargetPages = ref<number[]>([])
const activeChunkId = ref<string | null>(null)
const activeHighlightSnippet = ref<string | null>(null)
const activePdfAvailable = ref<boolean>(false)

const NO_ANSWER_REASON_LABELS: Record<string, string> = {
  insufficient_sources: '命中来源数量不足',
  low_score: '最高相关度低于门槛',
  low_rerank_score: '精排分数低于门槛',
  missing_citations: '缺少可引用的原文依据',
  retrieval_failed: '检索过程异常',
  unknown: '未达到可回答条件',
}

function noAnswerReasonLabel(reason: string): string {
  return NO_ANSWER_REASON_LABELS[reason] ?? reason
}

const examplePrompts = computed(() => {
  if (
    selectedCollection.value === 'cn-tech-docs' ||
    (!selectedCollection.value && store.collections.includes('cn-tech-docs'))
  ) {
    return [
      '向量检索工具 Faiss 与 Milvus、Qdrant 有什么区别？《Hello 算法》中开放寻址哈希表的 TOMBSTONE 懒删除机制如何避免性能退化？（测多跳跨文档）',
      'REPLUG LSR 在黑盒增强环境下如何微调检索器？',
      '香港生成式人工智能指引的四层风险分类系统分为哪四个层级？',
      '火星轨道空间站 2099 年所得税率是多少？（测拒答）',
    ]
  }
  return [
    '混合检索 RRF 融合和 Cross-Encoder 精排是怎么配合的？IndexManifest 和 WAL 崩溃恢复怎么保证索引一致？（测多跳）',
    'PDF 解析的 MarkItDown、PyMuPDF 与 Hybrid 模式有什么区别？',
    '火星轨道空间站 2099 年所得税率是多少？（测拒答）',
  ]
})

const isStreaming = computed(() => sse.status.value === 'streaming')

function handleChatScroll() {
  const el = scrollRef.value
  if (!el) return
  const distanceToBottom = el.scrollHeight - el.scrollTop - el.clientHeight
  userPinnedUp.value = distanceToBottom > 64
}

function scrollToBottom(force = false) {
  const el = scrollRef.value
  if (!el) return
  if (force) userPinnedUp.value = false
  if (userPinnedUp.value && !force) return
  el.scrollTo({ top: el.scrollHeight, behavior: force ? 'smooth' : 'auto' })
}

function selectEvidence(params: {
  documentId: string | null
  sourceName: string
  page: number | string | null
  pages: number[]
  chunkId: string
  snippet: string | null
  pdfAvailable: boolean
}) {
  activeDocumentId.value = params.documentId
  activeDocumentName.value = params.sourceName
  const numericPage =
    typeof params.page === 'number'
      ? params.page
      : typeof params.page === 'string' && /^\d+$/.test(params.page)
        ? Number(params.page)
        : (params.pages[0] ?? 1)
  activeTargetPage.value = numericPage
  activeTargetPages.value = params.pages.length ? params.pages : [numericPage]
  activeChunkId.value = params.chunkId
  activeHighlightSnippet.value = params.snippet
  activePdfAvailable.value = params.pdfAvailable
}

function handleCitationClick(turn: ChatTurn, citation: CitationItem) {
  const matchedResult = turn.results.find((item) => item.chunk_id === citation.chunk_id)
  selectEvidence({
    documentId: citation.document_id,
    sourceName: citation.source_name,
    page: citation.page,
    pages: citation.pages,
    chunkId: citation.chunk_id,
    snippet: matchedResult?.text ?? citation.snippet,
    pdfAvailable: citation.pdf_available,
  })
}

function handleResultClick(result: RetrievalResultItem) {
  selectEvidence({
    documentId: result.document_id,
    sourceName: result.source_name,
    page: result.page,
    pages: result.pages,
    chunkId: result.chunk_id,
    snippet: result.text,
    pdfAvailable: result.pdf_available,
  })
}

function handleAgentHitSelect(turn: ChatTurn, hit: AgentStepHit) {
  const matchedResult = turn.results.find((item) => item.chunk_id === hit.chunk_id)
  selectEvidence({
    documentId: hit.document_id ?? matchedResult?.document_id ?? null,
    sourceName: hit.source_name,
    page: hit.page,
    pages: hit.pages,
    chunkId: hit.chunk_id,
    snippet: matchedResult?.text ?? hit.snippet,
    pdfAvailable: hit.pdf_available || Boolean(matchedResult?.pdf_available),
  })
}

function handleClaimSelect(turn: ChatTurn, claim: VerifiedClaimItem) {
  if (!claim.matched_chunk_id) return
  const matchedResult = turn.results.find((item) => item.chunk_id === claim.matched_chunk_id)
  const matchedCit = turn.citations.find((item) => item.chunk_id === claim.matched_chunk_id)
  selectEvidence({
    documentId:
      claim.matched_document_id ?? matchedResult?.document_id ?? matchedCit?.document_id ?? null,
    sourceName:
      claim.matched_source_name ?? matchedResult?.source_name ?? matchedCit?.source_name ?? '文档',
    page: claim.matched_page ?? matchedResult?.page ?? matchedCit?.page ?? null,
    pages: claim.matched_pages.length
      ? claim.matched_pages
      : (matchedResult?.pages ?? matchedCit?.pages ?? []),
    chunkId: claim.matched_chunk_id,
    snippet: claim.evidence_snippet ?? matchedResult?.text ?? matchedCit?.snippet ?? null,
    pdfAvailable: Boolean(matchedResult?.pdf_available ?? matchedCit?.pdf_available ?? true),
  })
}

function handleDrawerChunkSelect(chunk: DocumentChunkItem) {
  activeChunkId.value = chunk.chunk_id
  activeHighlightSnippet.value = chunk.text
  const page = chunk.metadata?.page
  if (typeof page === 'number' && page >= 1) {
    activeTargetPage.value = page
    activeTargetPages.value = [page]
  }
}

function syncActiveTurn(shouldPersist = false) {
  if (!activeTurnId.value) return
  const turnStatus =
    sse.status.value === 'streaming'
      ? 'streaming'
      : sse.status.value === 'aborted'
        ? 'aborted'
        : sse.status.value === 'error'
          ? 'error'
          : 'done'
  chatStore.updateTurn(
    activeTurnId.value,
    {
      status: turnStatus,
      mode: sse.mode.value,
      stages: [...sse.stages.value],
      agentSteps: [...sse.agentSteps.value],
      subQueries: [...sse.subQueries.value],
      results: [...sse.results.value],
      citations: [...sse.citations.value],
      answerable: sse.answerable.value,
      noAnswerReason: sse.noAnswerReason.value,
      answerText: sse.answerText.value,
      answerSource: sse.answerSource.value,
      verification: sse.verification.value,
      synthesisSkipped: sse.synthesisSkipped.value,
      noAnswer: sse.noAnswer.value,
      traceId: sse.traceId.value,
      traceSummary: sse.traceSummary.value,
      elapsedMs: sse.elapsedMs.value,
      errorMessage: sse.errorMessage.value,
    },
    shouldPersist,
  )
}

async function submitQuery(preset?: string, modeOverride?: RetrievalMode) {
  if (isStreaming.value) return
  const raw = preset ?? queryInput.value
  const trimmed = raw.trim()
  if (!trimmed) return

  const effectiveMode = modeOverride ?? retrievalMode.value
  queryInput.value = ''
  const turn = chatStore.createTurn({
    query: trimmed,
    collection: selectedCollection.value || null,
    topK: topK.value,
    mode: effectiveMode,
    maxSteps: effectiveMode === 'agentic' ? agenticMaxSteps.value : undefined,
  })
  activeTurnId.value = turn.id
  userPinnedUp.value = false
  await nextTick()
  scrollToBottom(true)

  await sse.startQuery({
    query: trimmed,
    topK: turn.topK,
    collection: turn.collection,
    mode: effectiveMode,
    maxSteps: effectiveMode === 'agentic' ? agenticMaxSteps.value : undefined,
    verifyClaims: true,
  })

  syncActiveTurn(true)
  activeTurnId.value = null
}

function handleTextareaKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    void submitQuery()
    return
  }
  if (event.key === 'ArrowUp' && !queryInput.value.trim() && chatStore.turns.length > 0) {
    const lastTurn = chatStore.turns[chatStore.turns.length - 1]
    if (lastTurn) {
      event.preventDefault()
      queryInput.value = lastTurn.query
    }
    return
  }
  if (event.key === 'Escape' && isStreaming.value) {
    event.preventDefault()
    sse.abort()
  }
}

function handleGlobalKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && isStreaming.value) {
    event.preventDefault()
    sse.abort()
    return
  }
  const target = event.target as HTMLElement | null
  const inEditable =
    target?.tagName === 'INPUT' ||
    target?.tagName === 'TEXTAREA' ||
    target?.tagName === 'SELECT' ||
    Boolean(target?.isContentEditable)
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    textareaRef.value?.focus()
    return
  }
  if (event.key === '/' && !inEditable && !event.ctrlKey && !event.metaKey && !event.altKey) {
    event.preventDefault()
    textareaRef.value?.focus()
  }
}

let keydownAttached = false

function attachGlobalKeydown() {
  if (keydownAttached) return
  window.addEventListener('keydown', handleGlobalKeydown)
  keydownAttached = true
}

function detachGlobalKeydown() {
  if (!keydownAttached) return
  window.removeEventListener('keydown', handleGlobalKeydown)
  keydownAttached = false
}

onMounted(attachGlobalKeydown)
onActivated(attachGlobalKeydown)
onDeactivated(detachGlobalKeydown)
onBeforeUnmount(detachGlobalKeydown)

async function copyTurnContent(turn: ChatTurn) {
  const text =
    turn.answerText ||
    turn.results
      .map((item, idx) => `[${idx + 1}] ${item.source_name} (第${item.page ?? '?'}页)\n${item.text}`)
      .join('\n\n') ||
    turn.noAnswer?.explanation ||
    ''
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    copiedTurnId.value = turn.id
    window.setTimeout(() => {
      if (copiedTurnId.value === turn.id) copiedTurnId.value = null
    }, 1800)
  } catch {
    store.notify('warning', '复制失败', '当前浏览器环境限制访问剪贴板')
  }
}

function openInTraceExplorer(traceId: string | null) {
  if (traceId) {
    void router.push({ name: 'traces', query: { traceId } })
  } else {
    void router.push({ name: 'traces' })
  }
}

function formatPages(pages: number[], fallback: number | string | null): string {
  if (pages.length > 1) return `第 ${pages[0]}–${pages[pages.length - 1]} 页`
  if (pages.length === 1) return `第 ${pages[0]} 页`
  if (fallback !== null && fallback !== undefined && fallback !== '') return `第 ${fallback} 页`
  return '页码未知'
}

function fmtScore(value: number | null | undefined): string {
  return typeof value === 'number' ? value.toFixed(3) : '—'
}

function cleanChunkPreview(text: string): string {
  return text.replace(/<!--\s*page:\s*\d+\s*-->\s*/gi, '').trim()
}

watch(
  () => [
    sse.stages.value.length,
    sse.agentSteps.value.length,
    sse.results.value.length,
    sse.answerText.value.length,
    sse.verification.value?.total_claims ?? 0,
    sse.status.value,
  ],
  async () => {
    if (!activeTurnId.value) return
    syncActiveTurn(false)
    await nextTick()
    scrollToBottom(false)
  },
)

watch(
  () => sse.results.value,
  (list) => {
    const first = list[0]
    if (first && first.document_id) {
      handleResultClick(first)
    }
  },
)

watch(
  () => store.documents,
  (docs) => {
    if (!activeDocumentId.value && docs.length > 0) {
      const firstPdf = docs.find((doc) => doc.pdf_available) ?? docs[0]
      if (firstPdf) {
        activeDocumentId.value = firstPdf.document_id
        activeDocumentName.value = firstPdf.source_name
        activeTargetPage.value = 1
        activeTargetPages.value = [1]
        activePdfAvailable.value = firstPdf.pdf_available
      }
    }
  },
  { immediate: true },
)
</script>

<template>
  <div
    ref="workspaceGridRef"
    class="workspace-grid"
    :class="{ 'is-resizing': isResizing }"
    :style="workspaceGridStyle"
  >
    <!-- 左栏：多轮流式问答区 -->
    <section class="panel qa-column">
      <header class="panel-header">
        <h2 class="panel-title">
          <BookOpen :size="15" />
          <span>文档问答</span>
          <span v-if="chatStore.turns.length" class="badge mono">{{ chatStore.turns.length }} 轮</span>
        </h2>
        <div class="qa-controls">
          <div
            class="mode-switch"
            role="radiogroup"
            aria-label="选择检索模式"
            title="标准单跳：极速单轮混合检索；深度多跳：自动拆解复杂/跨文档问题、相邻扩窗并执行句级核验"
          >
            <button
              type="button"
              role="radio"
              class="mode-btn"
              :aria-checked="retrievalMode === 'standard'"
              :class="{ active: retrievalMode === 'standard' }"
              :disabled="isStreaming"
              @click="retrievalMode = 'standard'"
            >
              <Zap :size="12" />
              <span>单跳</span>
            </button>
            <button
              type="button"
              role="radio"
              class="mode-btn"
              :aria-checked="retrievalMode === 'agentic'"
              :class="{ active: retrievalMode === 'agentic' }"
              :disabled="isStreaming"
              @click="retrievalMode = 'agentic'"
            >
              <Sparkles :size="12" />
              <span>多跳 Agentic</span>
            </button>
          </div>
          <UiSelect
            v-model="selectedCollection"
            class="control-select"
            size="sm"
            :options="collectionOptions"
            :menu-min-width="190"
            align="right"
            aria-label="文档集合"
          />
          <UiSelect
            v-model="topK"
            class="control-topk"
            size="sm"
            :options="topKOptions"
            :menu-min-width="96"
            align="right"
            aria-label="召回数量"
          />
          <button
            v-if="chatStore.turns.length"
            class="btn btn-sm btn-ghost"
            type="button"
            :disabled="isStreaming"
            title="清空当前对话记录"
            @click="chatStore.clearTurns()"
          >
            <Trash2 :size="13" />
          </button>
        </div>
      </header>

      <!-- 多轮对话滚动区域 -->
      <div class="qa-scroll-wrap">
        <div ref="scrollRef" class="qa-scroll" @scroll="handleChatScroll">
          <div v-if="!chatStore.turns.length" class="empty-state welcome-box">
            <BookOpen :size="26" />
            <div class="empty-state-title">向已导入的 PDF 文档提问</div>
            <div class="empty-state-desc">
              每次提问都会实时展示检索进度与文档来源；点击任意引用角标，右侧会自动翻到对应物理页并标黄原文。
            </div>
            <div class="welcome-prompts">
              <button
                v-for="prompt in examplePrompts"
                :key="prompt"
                type="button"
                class="prompt-card"
                :disabled="isStreaming"
                @click="submitQuery(prompt)"
              >
                {{ prompt }}
              </button>
            </div>
          </div>

          <div v-else class="turn-list">
            <article v-for="turn in chatStore.turns" :key="turn.id" class="turn-block">
              <!-- 用户提问气泡 -->
              <div class="user-row">
                <div class="user-bubble">{{ turn.query }}</div>
              </div>

              <!-- 系统检索与回答区域 -->
              <div class="assistant-block">
                <AgentTimelineCard
                  v-if="turn.mode === 'agentic' && (turn.agentSteps.length || turn.status === 'streaming')"
                  :steps="turn.agentSteps"
                  :sub-queries="turn.subQueries"
                  :streaming="turn.status === 'streaming'"
                  :elapsed-ms="turn.elapsedMs"
                  :active-chunk-id="activeChunkId"
                  @select-hit="handleAgentHitSelect(turn, $event)"
                />

                <StagePipelineBar
                  v-else-if="turn.stages.length"
                  :stages="turn.stages"
                  :streaming="turn.status === 'streaming'"
                  :elapsed-ms="turn.elapsedMs"
                />

                <div v-if="turn.status === 'aborted'" class="callout callout-warn">
                  <Info :size="14" />
                  <span>已手动停止本次请求。</span>
                </div>

                <div v-if="turn.errorMessage" class="callout callout-danger">
                  <ShieldAlert :size="14" />
                  <span>{{ turn.errorMessage }}</span>
                </div>

                <!-- 可解释拒答卡片 -->
                <div v-if="turn.noAnswer" class="no-answer-card">
                  <div class="no-answer-head">
                    <div class="no-answer-title">
                      <ShieldAlert :size="15" />
                      <span>未找到足够依据，已主动拒答</span>
                    </div>
                    <span class="badge badge-danger" :title="`原因码：${turn.noAnswer.reason}`">
                      {{ noAnswerReasonLabel(turn.noAnswer.reason) }}
                    </span>
                  </div>
                  <p class="no-answer-desc">{{ turn.noAnswer.explanation }}</p>
                  <div class="threshold-grid mono">
                    <div class="th-cell" title="检索返回最高综合相关度得分 vs 系统允许作答的最低门槛">
                      <span class="th-label">最高综合分 / 门槛</span>
                      <span class="th-val">
                        {{ fmtScore(turn.noAnswer.thresholds.confidence_score) }} /
                        {{ turn.noAnswer.thresholds.min_score }}
                      </span>
                    </div>
                    <div class="th-cell" title="精排模型复核后的最高相关性得分 vs 精排最低门槛">
                      <span class="th-label">精排复核分 / 门槛</span>
                      <span class="th-val">
                        {{ fmtScore(turn.noAnswer.thresholds.rerank_confidence_score) }} /
                        {{ turn.noAnswer.thresholds.min_rerank_score ?? '未启用' }}
                      </span>
                    </div>
                  </div>
                </div>

                <!-- 大模型生成回答或离线抽取式摘要（带句级引证核验） -->
                <ClaimVerifiedAnswer
                  v-if="turn.answerText"
                  :answer-text="turn.answerText"
                  :answer-source="turn.answerSource"
                  :verification="turn.verification"
                  :active-chunk-id="activeChunkId"
                  :streaming="turn.status === 'streaming'"
                  @select-claim="handleClaimSelect(turn, $event)"
                />
                <div v-else-if="turn.synthesisSkipped" class="callout callout-muted">
                  <Info :size="14" />
                  <span>{{ turn.synthesisSkipped.message }}</span>
                </div>

                <!-- 引用角标栏 -->
                <div v-if="turn.citations.length" class="citation-pills">
                  <button
                    v-for="(cit, idx) in turn.citations"
                    :key="`${turn.id}-${cit.chunk_id}`"
                    type="button"
                    class="citation-pill"
                    :class="{ active: cit.chunk_id === activeChunkId }"
                    @click="handleCitationClick(turn, cit)"
                  >
                    <span class="cit-idx mono">[{{ idx + 1 }}]</span>
                    <span class="cit-name">{{ cit.source_name }}</span>
                    <span class="cit-page">{{ formatPages(cit.pages, cit.page) }}</span>
                  </button>
                </div>

                <!-- 命中的证据原文卡片 -->
                <div v-if="turn.results.length" class="evidence-list">
                  <div
                    v-for="(item, index) in turn.results"
                    :key="`${turn.id}-${item.chunk_id}`"
                    class="evidence-card"
                    :class="{ active: item.chunk_id === activeChunkId }"
                    @click="handleResultClick(item)"
                  >
                    <div class="ev-head">
                      <div class="ev-left">
                        <span class="ev-rank mono">#{{ index + 1 }}</span>
                        <span class="ev-source">{{ item.source_name }}</span>
                        <span class="badge badge-accent">{{ formatPages(item.pages, item.page) }}</span>
                      </div>
                      <div class="ev-scores mono">
                        <span
                          v-if="item.dense_score !== null"
                          title="向量语义相似度分（衡量意思相近程度，越高越相关）"
                        >
                          语义 {{ item.dense_score.toFixed(2) }}
                        </span>
                        <span
                          v-if="item.sparse_score !== null"
                          title="BM25 关键词匹配分（衡量字面关键词命中程度，越高越吻合）"
                        >
                          关键词 {{ item.sparse_score.toFixed(1) }}
                        </span>
                        <span
                          v-if="item.rerank_score !== null"
                          class="score-rerank"
                          title="二次精排模型综合复核得分"
                        >
                          精排 {{ item.rerank_score.toFixed(2) }}
                        </span>
                      </div>
                    </div>
                    <p class="ev-text">{{ cleanChunkPreview(item.text) }}</p>
                  </div>
                </div>

                <!-- 单轮快捷操作栏 -->
                <div v-if="turn.status !== 'streaming'" class="turn-actions">
                  <button
                    class="action-link"
                    type="button"
                    @click="copyTurnContent(turn)"
                  >
                    <Check v-if="copiedTurnId === turn.id" :size="12" />
                    <Copy v-else :size="12" />
                    <span>{{ copiedTurnId === turn.id ? '已复制' : '复制内容' }}</span>
                  </button>
                  <button
                    class="action-link"
                    type="button"
                    :disabled="isStreaming"
                    @click="submitQuery(turn.query)"
                  >
                    <RotateCw :size="12" />
                    <span>重新检索</span>
                  </button>
                  <button
                    v-if="turn.traceId"
                    class="action-link"
                    type="button"
                    @click="openInTraceExplorer(turn.traceId)"
                  >
                    <Activity :size="12" />
                    <span>查看追踪明细</span>
                  </button>
                </div>
              </div>
            </article>
          </div>
        </div>

        <button
          v-if="userPinnedUp && chatStore.turns.length"
          type="button"
          class="scroll-bottom-btn"
          @click="scrollToBottom(true)"
        >
          <ArrowDown :size="13" />
          <span>回到底部</span>
        </button>
      </div>

      <!-- 底部输入区 -->
      <div class="qa-composer">
        <div v-if="chatStore.turns.length" class="quick-prompts">
          <button
            v-for="prompt in examplePrompts"
            :key="prompt"
            type="button"
            class="quick-chip"
            :disabled="isStreaming"
            @click="submitQuery(prompt)"
          >
            {{ prompt }}
          </button>
        </div>

        <div class="input-row">
          <textarea
            ref="textareaRef"
            v-model="queryInput"
            class="textarea query-box"
            rows="2"
            placeholder="输入问题，按 Enter 发送，Shift + Enter 换行..."
            @keydown="handleTextareaKeydown"
          />
          <button
            v-if="!isStreaming"
            class="btn btn-primary send-btn"
            type="button"
            :disabled="!queryInput.trim()"
            @click="submitQuery()"
          >
            <Send :size="14" />
            <span>发送</span>
          </button>
          <button v-else class="btn btn-danger send-btn" type="button" @click="sse.abort()">
            <Square :size="13" />
            <span>停止</span>
          </button>
        </div>
        <div class="composer-hints">
          <span><kbd class="kbd">Enter</kbd> 发送</span>
          <span><kbd class="kbd">Shift+Enter</kbd> 换行</span>
          <span><kbd class="kbd">↑</kbd> 回填上句</span>
          <span><kbd class="kbd">/</kbd> 或 <kbd class="kbd">Ctrl+K</kbd> 聚焦</span>
          <span><kbd class="kbd">Esc</kbd> 停止生成</span>
        </div>
      </div>
    </section>

    <!-- 中间可拖拽分割条 -->
    <div
      class="split-handle"
      role="separator"
      tabindex="0"
      aria-orientation="vertical"
      aria-label="左右拖动调整问答区与 PDF 预览区宽度，双击恢复默认比例"
      :aria-valuenow="Math.round(qaRatio)"
      :aria-valuemin="MIN_QA_RATIO"
      :aria-valuemax="MAX_QA_RATIO"
      title="左右拖动调整分栏宽度 · 双击恢复默认比例"
      @pointerdown="startSplitResize"
      @pointermove="moveSplitResize"
      @pointerup="endSplitResize"
      @pointercancel="endSplitResize"
      @dblclick="resetSplitRatio"
      @keydown="handleSplitKeydown"
    >
      <span class="split-grip" />
    </div>

    <!-- 右栏：PDF 原文联动区 -->
    <PdfViewerPanel
      :document-id="activeDocumentId"
      :document-name="activeDocumentName"
      :target-page="activeTargetPage"
      :target-pages="activeTargetPages"
      :active-chunk-id="activeChunkId"
      :highlight-snippet="activeHighlightSnippet"
      :pdf-available="activePdfAvailable"
      @select-chunk="handleDrawerChunkSelect"
    />
  </div>
</template>

<style scoped>
.workspace-grid {
  display: grid;
  grid-template-columns: minmax(340px, var(--qa-split, 46%)) 12px minmax(360px, 1fr);
  gap: 0;
  height: calc(100vh - var(--header-height) - 40px);
  min-height: 580px;
}

.workspace-grid.is-resizing {
  user-select: none;
  cursor: col-resize;
}

.split-handle {
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: col-resize;
  touch-action: none;
  outline: none;
}

.split-grip {
  width: 3px;
  height: 44px;
  border-radius: 999px;
  background: var(--border-strong);
  transition: background-color 0.15s ease, height 0.15s ease, width 0.15s ease;
}

.split-handle:hover .split-grip,
.split-handle:focus-visible .split-grip,
.workspace-grid.is-resizing .split-grip {
  background: var(--accent);
  height: 68px;
  width: 4px;
}

.qa-column {
  display: flex;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
}

.qa-column > .panel-header {
  flex-wrap: wrap;
  row-gap: 8px;
}

.qa-column .panel-title {
  white-space: nowrap;
}

.qa-controls {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.mode-switch {
  display: inline-flex;
  align-items: center;
  padding: 2px;
  border-radius: 7px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  gap: 2px;
}

.mode-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  border-radius: 5px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.12s ease;
  white-space: nowrap;
}

.mode-btn:hover:not(:disabled):not(.active) {
  color: var(--text-primary);
}

.mode-btn.active {
  background: var(--bg-surface);
  color: var(--accent);
  font-weight: 600;
  box-shadow: var(--shadow-sm);
}

.mode-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.control-select {
  width: 140px;
}

.control-topk {
  width: 78px;
}

.qa-scroll-wrap {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.qa-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 14px 16px 18px;
}

.scroll-bottom-btn {
  position: absolute;
  left: 50%;
  bottom: 12px;
  transform: translateX(-50%);
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: var(--bg-surface);
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 500;
  box-shadow: var(--shadow-md);
  cursor: pointer;
}

.welcome-box {
  padding-top: 42px;
}

.welcome-prompts {
  margin-top: 14px;
  display: grid;
  grid-template-columns: 1fr;
  gap: 7px;
  width: 100%;
  max-width: 440px;
}

.prompt-card {
  text-align: left;
  padding: 9px 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-family: inherit;
  font-size: 12.5px;
  cursor: pointer;
  transition: border-color 0.14s ease, color 0.14s ease, background 0.14s ease;
}

.prompt-card:hover:not(:disabled) {
  border-color: var(--border-strong);
  background: var(--bg-surface);
  color: var(--text-primary);
}

.turn-list {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.turn-block {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.user-row {
  display: flex;
  justify-content: flex-end;
}

.user-bubble {
  max-width: 86%;
  padding: 8px 12px;
  border-radius: 10px 10px 3px 10px;
  background: var(--bg-subtle);
  border: 1px solid var(--border-subtle);
  color: var(--text-primary);
  font-size: 13px;
  font-weight: 500;
  white-space: pre-wrap;
}

.assistant-block {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.callout {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  padding: 8px 11px;
  border-radius: var(--radius-sm);
  font-size: 12px;
}

.callout-muted {
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  color: var(--text-secondary);
}

.callout-warn {
  background: var(--warning-soft);
  border: 1px solid var(--warning-border);
  color: var(--warning);
}

.callout-danger {
  background: var(--danger-soft);
  border: 1px solid var(--danger-border);
  color: var(--danger);
}

.no-answer-card {
  border-radius: var(--radius-md);
  border: 1px solid var(--danger-border);
  background: var(--danger-soft);
  padding: 11px 13px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.no-answer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.no-answer-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  color: var(--danger);
  font-size: 13px;
}

.no-answer-desc {
  margin: 0;
  font-size: 12.5px;
  color: var(--text-primary);
}

.threshold-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 7px;
}

.th-cell {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  padding: 6px 9px;
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.th-label {
  font-size: 10.5px;
  color: var(--text-muted);
}

.th-val {
  font-size: 12px;
  font-weight: 600;
}

.answer-card {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 11px 13px;
}

.citation-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.citation-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-primary);
  font-family: inherit;
  font-size: 11.5px;
  cursor: pointer;
  transition: all 0.12s ease;
}

.citation-pill:hover {
  border-color: var(--border-strong);
}

.citation-pill.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #ffffff;
}

.citation-pill.active .cit-idx,
.citation-pill.active .cit-page {
  color: rgba(255, 255, 255, 0.9);
}

.cit-idx {
  font-weight: 700;
  color: var(--accent);
}

.cit-name {
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cit-page {
  font-size: 11px;
  color: var(--text-muted);
}

.evidence-list {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.evidence-card {
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  border-radius: var(--radius-md);
  padding: 9px 11px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 5px;
  transition: border-color 0.12s ease;
}

.evidence-card:hover {
  border-color: var(--border-strong);
}

.evidence-card.active {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--accent-soft);
}

.ev-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.ev-left {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.ev-rank {
  font-size: 11px;
  font-weight: 700;
  color: var(--text-muted);
}

.ev-source {
  font-size: 12px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 190px;
}

.ev-scores {
  display: flex;
  gap: 7px;
  font-size: 11px;
  color: var(--text-muted);
}

.score-rerank {
  color: var(--purple);
  font-weight: 600;
}

.ev-text {
  margin: 0;
  font-size: 12px;
  color: var(--text-secondary);
  white-space: pre-wrap;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.turn-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  padding-top: 2px;
}

.action-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: none;
  background: transparent;
  padding: 2px 0;
  color: var(--text-muted);
  font-family: inherit;
  font-size: 11.5px;
  cursor: pointer;
}

.action-link:hover:not(:disabled) {
  color: var(--text-primary);
}

.qa-composer {
  padding: 10px 14px 12px;
  border-top: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.quick-prompts {
  display: flex;
  gap: 5px;
  overflow-x: auto;
  padding-bottom: 2px;
}

.quick-chip {
  flex-shrink: 0;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-muted);
  border-radius: 999px;
  padding: 2px 9px;
  font-family: inherit;
  font-size: 11px;
  cursor: pointer;
}

.quick-chip:hover:not(:disabled) {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.input-row {
  display: flex;
  gap: 8px;
  align-items: stretch;
}

.query-box {
  flex: 1;
  min-height: 46px;
  max-height: 120px;
  resize: none;
}

.send-btn {
  min-width: 72px;
  height: auto;
}

.composer-hints {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 11px;
  color: var(--text-muted);
}

.kbd {
  display: inline-block;
  padding: 0 4px;
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 1.5;
  color: var(--text-secondary);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: 3px;
}

@media (max-width: 1120px) {
  .workspace-grid {
    grid-template-columns: 1fr;
    gap: 14px;
    height: auto;
  }

  .split-handle {
    display: none;
  }
}
</style>
