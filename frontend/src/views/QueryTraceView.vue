<!-- 功能：实现检索过程追踪页面，提供记录筛选、阶段耗时瀑布详情与候选排名变化视图。 -->
<script setup lang="ts">
import { Activity, AlertTriangle, RefreshCw, Search } from 'lucide-vue-next'
import { computed, onActivated, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { apiClient } from '@/api/client'
import RankFlowMatrix from '@/components/RankFlowMatrix.vue'
import StageWaterfall from '@/components/StageWaterfall.vue'
import UiSelect, { type UiSelectOption } from '@/components/UiSelect.vue'
import { useWorkbenchStore } from '@/stores/workbench'
import type { TraceRecord } from '@/types/api'

interface TraceStatusInfo {
  label: string
  badge: string
  detail: string
}

const store = useWorkbenchStore()
const route = useRoute()

const records = ref<TraceRecord[]>([])
const total = ref(0)
const invalidLines = ref<number[]>([])
const missingFile = ref(false)
const loading = ref(false)

const searchQuery = ref('')
const statusFilter = ref<'all' | 'answerable' | 'no_answer' | 'fallback' | 'error'>('all')
const statusOptions: UiSelectOption<'all' | 'answerable' | 'no_answer' | 'fallback' | 'error'>[] = [
  { value: 'all', label: '全部状态' },
  { value: 'answerable', label: '正常返回' },
  { value: 'no_answer', label: '触发拒答' },
  { value: 'fallback', label: '精排降级' },
  { value: 'error', label: '异常' },
]
const selectedTraceId = ref<string | null>(null)
const showRawJson = ref(false)

const NO_ANSWER_REASONS: Record<string, string> = {
  insufficient_sources: '命中的来源数量不足',
  low_score: '最高相关度低于门槛',
  low_rerank_score: '精排分数低于门槛',
  missing_citations: '缺少可引用的来源',
  retrieval_failed: '检索执行失败',
  unknown: '未达到回答条件',
}

const RERANK_REASONS: Record<string, string> = {
  warming_up: '精排模型正在后台预热',
  circuit_open: '精排处于熔断冷却期',
  no_candidates: '没有可用候选片段',
}

const selectedTrace = computed(
  () => records.value.find((item) => item.trace_id === selectedTraceId.value) ?? records.value[0] ?? null,
)

function traceTotalMs(trace: TraceRecord): number {
  return trace.stages.reduce((acc, s) => acc + Math.max(0, s.elapsed_ms || 0), 0)
}

function reasonLabel(reason: unknown, labels: Record<string, string>): string {
  if (typeof reason !== 'string' || !reason) return '未说明原因'
  return labels[reason] ?? reason
}

function traceStatus(trace: TraceRecord): TraceStatusInfo {
  const errorStage = trace.stages.find((s) => s.error || s.stage === 'error')
  if (errorStage) {
    return {
      label: '异常',
      badge: 'badge-danger',
      detail: errorStage.error ? `执行异常：${errorStage.error}` : '某个阶段执行失败',
    }
  }
  const noAns = trace.stages.find((s) => s.stage === 'no_answer')
  if (noAns && noAns.details?.answerable === false) {
    return {
      label: '触发拒答',
      badge: 'badge-warning',
      detail: `触发拒答：${reasonLabel(noAns.details?.reason, NO_ANSWER_REASONS)}`,
    }
  }
  const rerank = trace.stages.find((s) => s.stage === 'rerank')
  if (rerank?.details?.fallback) {
    return {
      label: '精排降级',
      badge: 'badge-purple',
      detail: `精排降级：${reasonLabel(rerank.details?.reason, RERANK_REASONS)}，已沿用综合排序`,
    }
  }
  return { label: '正常返回', badge: 'badge-success', detail: '检索与回答流程正常完成' }
}

function formatTime(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleString('zh-CN', { hour12: false })
}

const TRACE_FRESHNESS_MS = 8_000
let lastFetchedAt = 0

async function fetchTraces() {
  loading.value = true
  try {
    const resp = await apiClient.listQueryTraces({
      limit: 80,
      q: searchQuery.value.trim(),
      status: statusFilter.value,
    })
    records.value = resp.records
    total.value = resp.total
    invalidLines.value = resp.invalid_lines
    missingFile.value = resp.missing
    lastFetchedAt = Date.now()

    const queryTraceId = typeof route.query.traceId === 'string' ? route.query.traceId : null
    if (queryTraceId && resp.records.some((r) => r.trace_id === queryTraceId)) {
      selectedTraceId.value = queryTraceId
    } else if (!selectedTraceId.value || !resp.records.some((r) => r.trace_id === selectedTraceId.value)) {
      selectedTraceId.value = resp.records[0]?.trace_id ?? null
    }
  } catch (err) {
    store.handleActionError(err, '加载检索记录失败')
  } finally {
    loading.value = false
  }
}

watch(statusFilter, () => {
  void fetchTraces()
})

watch(
  () => route.query.traceId,
  (nextTraceId) => {
    if (typeof nextTraceId !== 'string' || !nextTraceId) return
    if (records.value.some((r) => r.trace_id === nextTraceId)) {
      selectedTraceId.value = nextTraceId
    } else {
      void fetchTraces()
    }
  },
)

onMounted(() => {
  void fetchTraces()
})

onActivated(() => {
  const queryTraceId = typeof route.query.traceId === 'string' ? route.query.traceId : null
  if (queryTraceId) {
    if (records.value.some((r) => r.trace_id === queryTraceId)) {
      selectedTraceId.value = queryTraceId
      return
    }
    void fetchTraces()
    return
  }
  if (Date.now() - lastFetchedAt > TRACE_FRESHNESS_MS) {
    void fetchTraces()
  }
})
</script>

<template>
  <div class="trace-page">
    <div class="page-header">
      <div>
        <h1 class="page-title">检索过程追踪</h1>
        <p class="page-subtitle">
          点击左侧记录查看各阶段耗时；悬停或点击阶段行可看详情，下方表格对比片段在语义、关键词、综合排序与精排中的名次变化。
        </p>
      </div>
      <div class="filter-bar">
        <div class="search-wrap">
          <Search :size="14" class="search-icon" />
          <input
            v-model="searchQuery"
            class="input search-input"
            placeholder="按记录编号 / 片段编号 / 错误关键词筛选…"
            @keyup.enter="fetchTraces"
          />
        </div>
        <UiSelect
          v-model="statusFilter"
          class="status-select"
          :options="statusOptions"
          :menu-min-width="150"
          aria-label="按查询状态筛选"
        />
        <button class="btn" type="button" :disabled="loading" @click="fetchTraces">
          <RefreshCw :size="14" />
          <span>刷新</span>
        </button>
      </div>
    </div>

    <div v-if="invalidLines.length" class="corrupt-banner">
      <AlertTriangle :size="15" />
      <span>
        已自动跳过 {{ invalidLines.length }} 条损坏的记录行（行号：{{ invalidLines.join(', ') }}），其余记录正常显示。
      </span>
    </div>

    <div class="trace-layout">
      <aside class="panel trace-list-panel">
        <div class="panel-header">
          <span class="panel-title">
            <Activity :size="15" />
            <span>查询记录 ({{ total }})</span>
          </span>
        </div>

        <div v-if="loading" class="panel-body">
          <div v-for="n in 6" :key="n" class="skeleton" style="height: 58px; margin-bottom: 8px" />
        </div>

        <div v-else-if="!records.length" class="empty-state">
          <Activity :size="24" />
          <div class="empty-state-title">{{ missingFile ? '还没有生成检索记录' : '没有符合条件的记录' }}</div>
          <div class="empty-state-desc">到「溯源问答工作台」发起一次查询后，这里会显示每个阶段的耗时与排名变化。</div>
        </div>

        <div v-else class="trace-items">
          <button
            v-for="item in records"
            :key="item.trace_id"
            type="button"
            class="trace-row"
            :class="{ active: selectedTrace?.trace_id === item.trace_id }"
            @click="selectedTraceId = item.trace_id"
          >
            <div class="trace-row-top">
              <span class="mono trace-id">{{ item.trace_id.slice(0, 12) }}</span>
              <span
                class="badge status-pill"
                :class="traceStatus(item).badge"
                :title="traceStatus(item).detail"
              >
                {{ traceStatus(item).label }}
              </span>
            </div>
            <div class="trace-row-bottom">
              <span>{{ formatTime(item.started_at) }}</span>
              <span class="mono">{{ traceTotalMs(item).toFixed(1) }} ms · {{ item.stages.length }} 个阶段</span>
            </div>
          </button>
        </div>
      </aside>

      <section class="panel trace-detail-panel">
        <div v-if="!selectedTrace" class="empty-state">
          <div class="empty-state-title">从左侧选择一条记录查看详情</div>
        </div>

        <template v-else>
          <div class="panel-header">
            <div class="detail-ident">
              <div class="detail-id mono" :title="selectedTrace.trace_id">{{ selectedTrace.trace_id }}</div>
              <div class="detail-time">{{ formatTime(selectedTrace.started_at) }}</div>
            </div>
            <div class="detail-actions">
              <span
                class="badge status-pill"
                :class="traceStatus(selectedTrace).badge"
                :title="traceStatus(selectedTrace).detail"
              >
                {{ traceStatus(selectedTrace).label }}
              </span>
              <button class="btn btn-sm" type="button" @click="showRawJson = !showRawJson">
                {{ showRawJson ? '隐藏原始数据' : '查看原始数据' }}
              </button>
            </div>
          </div>

          <div class="detail-body">
            <StageWaterfall :stages="selectedTrace.stages" />

            <hr class="divider" />

            <RankFlowMatrix :stages="selectedTrace.stages" />

            <template v-if="showRawJson">
              <hr class="divider" />
              <pre class="code-block">{{ JSON.stringify(selectedTrace, null, 2) }}</pre>
            </template>
          </div>
        </template>
      </section>
    </div>
  </div>
</template>

<style scoped>
.trace-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.filter-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.search-wrap {
  position: relative;
}

.search-icon {
  position: absolute;
  left: 10px;
  top: 50%;
  transform: translateY(-50%);
  color: var(--text-muted);
}

.search-input {
  width: 260px;
  padding-left: 30px;
}

.status-select {
  width: 138px;
}

.corrupt-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  background: var(--warning-soft);
  border: 1px solid var(--warning-border);
  font-size: 12.5px;
}

.trace-layout {
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.trace-list-panel {
  max-height: calc(100vh - 205px);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.trace-items {
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.trace-row {
  text-align: left;
  width: 100%;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  border-radius: var(--radius-md);
  padding: 9px 11px;
  cursor: pointer;
  color: inherit;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.trace-row:hover {
  border-color: var(--border-strong);
}

.trace-row.active {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.trace-row-top,
.trace-row-bottom {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.trace-id {
  font-size: 12px;
  font-weight: 600;
}

.status-pill {
  border-radius: 999px;
}

.trace-row-bottom {
  font-size: 11px;
  color: var(--text-muted);
}

.trace-detail-panel {
  min-height: 460px;
  min-width: 0;
  overflow: hidden;
}

.trace-detail-panel .panel-header {
  flex-wrap: wrap;
}

.detail-ident {
  min-width: 0;
}

.detail-id {
  font-size: 13px;
  font-weight: 700;
  overflow-wrap: anywhere;
}

.detail-time {
  font-size: 11.5px;
  color: var(--text-muted);
}

.detail-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.detail-body {
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}

.divider {
  border: none;
  border-top: 1px solid var(--border-subtle);
  margin: 0;
}

@media (max-width: 1024px) {
  .trace-layout {
    grid-template-columns: 1fr;
  }
}
</style>
