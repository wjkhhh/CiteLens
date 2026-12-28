<!-- 功能：以流式时间线卡片展示 Agentic 多跳检索的工具调用轨迹、子查询拆解、相邻扩窗与点击跳页联动。 -->
<script setup lang="ts">
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileText,
  GitBranch,
  Layers,
  Loader2,
  Search,
  ShieldCheck,
  Sparkles,
} from 'lucide-vue-next'
import { computed, ref } from 'vue'
import type { AgentStepHit, SseAgentStepEvent } from '@/types/api'

const props = withDefaults(
  defineProps<{
    steps: SseAgentStepEvent[]
    subQueries?: string[]
    streaming: boolean
    elapsedMs: number | null
    activeChunkId?: string | null
    defaultExpanded?: boolean
  }>(),
  {
    subQueries: () => [],
    activeChunkId: null,
    defaultExpanded: true,
  },
)

const emit = defineEmits<{
  (e: 'selectHit', hit: AgentStepHit): void
}>()

const expanded = ref(props.defaultExpanded)

const isExpanded = computed(() => props.streaming || expanded.value)

const decomposedCount = computed(() => {
  if (props.subQueries.length > 1) return props.subQueries.length
  const planStep = props.steps.find((step) => step.action === 'plan_subqueries')
  const raw = planStep?.output?.sub_queries
  if (Array.isArray(raw) && raw.length > 1) return raw.length
  return 0
})

function toolLabel(tool: string): string {
  switch (tool) {
    case 'query_planner':
      return '查询规划'
    case 'query_knowledge_hub':
      return '混合检索'
    case 'get_chunk_context':
      return '上下文扩窗'
    case 'claim_verifier':
      return '句级核验'
    default:
      return tool
  }
}

function stepSubQueries(step: SseAgentStepEvent): string[] {
  if (step.action !== 'plan_subqueries') return []
  const raw = step.output?.sub_queries
  if (!Array.isArray(raw)) return []
  return raw.filter((item): item is string => typeof item === 'string' && item.trim().length > 0)
}

function formatHitPage(hit: AgentStepHit): string {
  if (hit.pages.length > 1) return `P.${hit.pages[0]}–${hit.pages[hit.pages.length - 1]}`
  if (hit.pages.length === 1) return `P.${hit.pages[0]}`
  if (hit.page !== null && hit.page !== undefined) return `P.${hit.page}`
  return '片段'
}
</script>

<template>
  <div class="agent-timeline-card">
    <button
      type="button"
      class="timeline-head"
      :aria-expanded="isExpanded"
      @click="expanded = !expanded"
    >
      <div class="head-left">
        <Loader2 v-if="streaming" :size="13" class="spin accent" />
        <Sparkles v-else :size="13" class="accent" />
        <span class="head-title">
          {{
            streaming
              ? 'Agentic 多跳检索编排中...'
              : `Agentic 多跳轨迹 · 共 ${steps.length} 步`
          }}
        </span>
        <span v-if="decomposedCount > 1" class="subq-badge">
          拆解 {{ decomposedCount }} 个子问题
        </span>
      </div>
      <div class="head-right">
        <span v-if="elapsedMs !== null" class="mono head-elapsed">
          {{ elapsedMs.toFixed(0) }} ms
        </span>
        <ChevronDown v-if="isExpanded" :size="13" />
        <ChevronRight v-else :size="13" />
      </div>
    </button>

    <ol v-if="isExpanded" class="timeline-list">
      <li
        v-for="step in steps"
        :key="`${step.step_index}-${step.action}`"
        class="timeline-step"
        :class="{ skipped: step.status === 'skipped' }"
      >
        <div class="step-rail">
          <span class="step-node" :class="step.status">
            <GitBranch v-if="step.tool === 'query_planner'" :size="11" />
            <Search v-else-if="step.tool === 'query_knowledge_hub'" :size="11" />
            <Layers v-else-if="step.tool === 'get_chunk_context'" :size="11" />
            <ShieldCheck v-else-if="step.tool === 'claim_verifier'" :size="11" />
            <CheckCircle2 v-else :size="11" />
          </span>
          <span class="step-line" />
        </div>

        <div class="step-body">
          <div class="step-top">
            <div class="step-title-group">
              <span class="step-title">{{ step.title }}</span>
              <span class="tool-tag mono" :title="`调用工具：${step.tool}`">
                {{ toolLabel(step.tool) }} · {{ step.tool }}
              </span>
            </div>
            <span class="mono step-time">{{ step.elapsed_ms.toFixed(1) }} ms</span>
          </div>

          <p v-if="step.summary" class="step-summary">{{ step.summary }}</p>

          <!-- 拆解出的子问题列表 -->
          <div v-if="stepSubQueries(step).length > 1" class="subquery-list">
            <div
              v-for="(sq, idx) in stepSubQueries(step)"
              :key="idx"
              class="subquery-item"
            >
              <span class="subquery-idx mono">Q{{ idx + 1 }}</span>
              <span class="subquery-text">{{ sq }}</span>
            </div>
          </div>

          <!-- 单步命中的可点击证据胶囊（点击直跳右侧 PDF 物理页） -->
          <div v-if="step.hits.length" class="step-hits">
            <button
              v-for="hit in step.hits"
              :key="`${step.step_index}-${hit.chunk_id}`"
              type="button"
              class="hit-pill"
              :class="{ active: activeChunkId === hit.chunk_id }"
              :title="`点击定位到《${hit.source_name}》${formatHitPage(hit)}：${hit.snippet}`"
              @click="emit('selectHit', hit)"
            >
              <FileText :size="11" />
              <span class="hit-source">{{ hit.source_name }}</span>
              <span class="hit-page mono">{{ formatHitPage(hit) }}</span>
            </button>
          </div>
        </div>
      </li>

      <li v-if="streaming && !steps.length" class="timeline-loading">
        <Loader2 :size="12" class="spin accent" />
        <span>正在规划子问题并检索知识库...</span>
      </li>
    </ol>
  </div>
</template>

<style scoped>
.agent-timeline-card {
  border: 1px solid var(--accent-border);
  background: var(--bg-elevated);
  border-radius: var(--radius-md);
  overflow: hidden;
}

.timeline-head {
  width: 100%;
  border: none;
  background: var(--accent-soft);
  padding: 8px 11px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  cursor: pointer;
  font-family: inherit;
  font-size: 12px;
  color: var(--text-primary);
}

.timeline-head:hover {
  filter: brightness(0.98);
}

.head-left,
.head-right {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.head-title {
  font-weight: 600;
  white-space: nowrap;
}

.subq-badge {
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10.5px;
  font-weight: 600;
  color: var(--accent);
  background: var(--bg-surface);
  border: 1px solid var(--accent-border);
  white-space: nowrap;
}

.head-elapsed {
  font-size: 11px;
  color: var(--text-muted);
}

.accent {
  color: var(--accent);
}

.timeline-list {
  list-style: none;
  margin: 0;
  padding: 10px 12px 10px 10px;
  display: flex;
  flex-direction: column;
  gap: 0;
}

.timeline-step {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr);
  gap: 8px;
}

.timeline-step:last-child .step-line {
  display: none;
}

.step-rail {
  display: flex;
  flex-direction: column;
  align-items: center;
}

.step-node {
  width: 20px;
  height: 20px;
  border-radius: 999px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--bg-surface);
  border: 1px solid var(--accent-border);
  color: var(--accent);
  flex-shrink: 0;
}

.step-node.skipped {
  border-color: var(--border-strong);
  color: var(--text-muted);
}

.step-line {
  width: 1px;
  flex: 1;
  min-height: 10px;
  margin: 3px 0;
  background: var(--border-subtle);
}

.step-body {
  padding-bottom: 10px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.timeline-step:last-child .step-body {
  padding-bottom: 2px;
}

.step-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.step-title-group {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  min-width: 0;
}

.step-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
}

.timeline-step.skipped .step-title {
  color: var(--text-secondary);
}

.tool-tag {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  color: var(--text-muted);
}

.step-time {
  font-size: 10.5px;
  color: var(--text-muted);
  flex-shrink: 0;
}

.step-summary {
  margin: 0;
  font-size: 11.5px;
  color: var(--text-secondary);
  line-height: 1.45;
}

.subquery-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 2px;
}

.subquery-item {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 4px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  font-size: 11.5px;
  color: var(--text-primary);
}

.subquery-idx {
  font-size: 10.5px;
  font-weight: 700;
  color: var(--accent);
  flex-shrink: 0;
  margin-top: 1px;
}

.subquery-text {
  line-height: 1.4;
}

.step-hits {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 2px;
}

.hit-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 7px;
  border-radius: 5px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-family: inherit;
  font-size: 11px;
  cursor: pointer;
  transition: border-color 0.12s ease, color 0.12s ease, background 0.12s ease;
}

.hit-pill:hover {
  border-color: var(--accent-border);
  color: var(--text-primary);
}

.hit-pill.active {
  border-color: var(--accent);
  background: var(--accent);
  color: #ffffff;
}

.hit-pill.active .hit-page {
  color: rgba(255, 255, 255, 0.9);
}

.hit-source {
  max-width: 140px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hit-page {
  font-size: 10.5px;
  color: var(--text-muted);
}

.timeline-loading {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: var(--text-muted);
  padding: 2px 4px;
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
