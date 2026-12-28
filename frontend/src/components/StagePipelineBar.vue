<!-- 功能：以克制可折叠方式展示单次问答的检索执行步骤、总耗时与精排回退状态。 -->
<script setup lang="ts">
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Loader2,
  ShieldAlert,
} from 'lucide-vue-next'
import { computed, ref } from 'vue'
import type { SseStageEvent } from '@/types/api'

const props = withDefaults(
  defineProps<{
    stages: SseStageEvent[]
    streaming: boolean
    elapsedMs: number | null
    defaultExpanded?: boolean
  }>(),
  {
    defaultExpanded: false,
  },
)

const expanded = ref(props.defaultExpanded)

const PLAIN_LABELS: Record<string, string> = {
  started: '准备检索',
  agent_plan: '多跳规划',
  agent_search: '多跳并行检索',
  agent_expand: '上下文扩窗',
  dense_retrieve: '语义检索',
  sparse_retrieve: '关键词检索',
  fusion: '综合排序',
  candidate_selection: '候选筛选',
  rerank: '二次精排',
  no_answer: '可信度检查',
  answer_synthesis: '组织回答',
  claim_verify: '句级核验',
  error: '执行异常',
}

const isExpanded = computed(() => props.streaming || expanded.value)

function stageTitle(stage: SseStageEvent): string {
  return PLAIN_LABELS[stage.stage] ?? stage.label
}

function stageHint(stage: SseStageEvent): string {
  const details = stage.details || {}
  if (stage.stage === 'dense_retrieve' || stage.stage === 'sparse_retrieve') {
    const count = typeof details.count === 'number' ? details.count : null
    return count !== null ? `召回 ${count} 段` : stage.method
  }
  if (stage.stage === 'fusion') {
    const count = typeof details.count === 'number' ? details.count : null
    return count !== null ? `合并 ${count} 段` : '综合排序'
  }
  if (stage.stage === 'rerank') {
    if (details.fallback) {
      return details.reason === 'warming_up' ? '模型预热中·已降级' : '已自动降级'
    }
    return stage.method === 'NoneReranker' ? '保持原排序' : '精排完成'
  }
  if (stage.stage === 'no_answer') {
    return details.answerable ? '通过' : '触发拒答'
  }
  return stage.status === 'done' ? '完成' : '执行中'
}

function isFallback(stage: SseStageEvent): boolean {
  return Boolean(stage.details && stage.details.fallback)
}
</script>

<template>
  <div class="stage-box">
    <button
      type="button"
      class="stage-summary"
      @click="expanded = !expanded"
    >
      <div class="summary-left">
        <Loader2 v-if="streaming" :size="13" class="spin accent" />
        <CheckCircle2 v-else :size="13" class="ok" />
        <span>
          {{ streaming ? '正在检索并校验文档依据...' : `检索完成 · 共 ${stages.length} 个步骤` }}
        </span>
      </div>
      <div class="summary-right">
        <span v-if="elapsedMs !== null" class="mono elapsed">{{ elapsedMs.toFixed(1) }} ms</span>
        <ChevronDown v-if="isExpanded" :size="13" />
        <ChevronRight v-else :size="13" />
      </div>
    </button>

    <div v-if="isExpanded" class="stage-track">
      <div
        v-for="stage in stages"
        :key="stage.stage"
        class="stage-pill"
        :class="{
          running: stage.status === 'running',
          error: stage.status === 'error',
          fallback: isFallback(stage),
          blocked: stage.stage === 'no_answer' && stage.details?.answerable === false,
        }"
      >
        <div class="pill-head">
          <Loader2 v-if="stage.status === 'running'" :size="11" class="spin" />
          <AlertTriangle v-else-if="isFallback(stage) || stage.status === 'error'" :size="11" />
          <ShieldAlert
            v-else-if="stage.stage === 'no_answer' && stage.details?.answerable === false"
            :size="11"
          />
          <CheckCircle2 v-else :size="11" />
          <span>{{ stageTitle(stage) }}</span>
        </div>
        <div class="pill-sub">
          <span>{{ stageHint(stage) }}</span>
          <span v-if="stage.elapsed_ms > 0" class="mono">{{ stage.elapsed_ms.toFixed(1) }}ms</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stage-box {
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  border-radius: var(--radius-md);
  overflow: hidden;
}

.stage-summary {
  width: 100%;
  border: none;
  background: transparent;
  padding: 7px 10px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  cursor: pointer;
  font-family: inherit;
  font-size: 12px;
  color: var(--text-secondary);
}

.stage-summary:hover {
  background: var(--bg-subtle);
}

.summary-left,
.summary-right {
  display: flex;
  align-items: center;
  gap: 6px;
}

.accent {
  color: var(--accent);
}
.ok {
  color: var(--success);
}

.elapsed {
  font-size: 11px;
  color: var(--text-muted);
}

.stage-track {
  padding: 0 10px 9px;
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.stage-pill {
  flex: 1 1 118px;
  min-width: 110px;
  padding: 5px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.stage-pill.running {
  border-color: var(--accent-border);
  background: var(--accent-soft);
}

.stage-pill.fallback,
.stage-pill.blocked {
  border-color: var(--warning-border);
  background: var(--warning-soft);
}

.stage-pill.error {
  border-color: var(--danger-border);
  background: var(--danger-soft);
}

.pill-head {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.pill-sub {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  font-size: 10.5px;
  color: var(--text-muted);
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
