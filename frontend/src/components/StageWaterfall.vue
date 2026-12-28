<!-- 功能：以瀑布图展示单次查询或摄取各阶段耗时，并支持悬停或点击查看中文阶段详情。 -->
<script setup lang="ts">
import { computed, ref } from 'vue'
import type { TraceStageRecord } from '@/types/api'

const props = defineProps<{
  stages: TraceStageRecord[]
}>()

type Tone = 'accent' | 'success' | 'purple' | 'warning' | 'danger'

interface StageFact {
  text: string
  tone?: 'warning' | 'danger'
}

interface StageBar {
  stage: TraceStageRecord
  rawKey: string
  label: string
  ms: number
  leftPct: number
  widthPct: number
  sharePct: number
  tone: Tone
}

const STAGE_LABELS: Record<string, string> = {
  agent_plan: '多跳子问题规划',
  agent_search: '多跳并行检索',
  agent_expand: '上下文相邻扩窗',
  dense_retrieve: '语义检索',
  sparse_retrieve: '关键词检索',
  fusion: '综合排序',
  candidate_selection: '候选筛选',
  rerank: '二次精排',
  no_answer: '可信度门槛',
  answer_synthesis: '组织回答',
  claim_verify: '句级引证核验',
  load: 'PDF 解析',
  split: '文本切分',
  embed: '向量编码',
  vector_upsert: '写入向量库',
  bm25_upsert: '写入词法库',
  manifest: '提交清单',
  caption_enrichment: '图片描述增强',
  skip: '跳过重复摄取',
  compensation: '失败回滚',
  error: '执行异常',
}

const STAGE_DESCRIPTIONS: Record<string, string> = {
  agent_plan: '分析复杂或跨文档问句，将其拆解为多个独立子问题以防单主题挤占。',
  agent_search: '并行执行多轮子检索并按均衡轮询融合，确保多个主题与来源都能进入候选池。',
  agent_expand: '调用相邻分块上下文工具向前后扩窗，补全跨页表格、公式或被截断的段落。',
  dense_retrieve: '在向量库中按语义相似度查找与问题最接近的文本片段。',
  sparse_retrieve: '在关键词索引中按字面匹配查找包含问题关键词的文本片段。',
  fusion: '把语义检索与关键词检索的结果合并去重，并按综合排名重新排序。',
  candidate_selection: '按时间或规则筛选候选片段，缩小进入二次精排的范围。',
  rerank: '用精排模型逐个给候选片段打分，并据此调整最终顺序。',
  no_answer: '检查命中数量与相关度，判断现有资料是否足以回答问题。',
  answer_synthesis: '把命中的片段和引用交给模型，整理成带来源的回答。',
  claim_verify: '将回答拆解为逐条陈述，对照检索原文校验词项与关键数值支撑度。',
  load: '读取 PDF 并提取正文与版面信息。',
  split: '把长文档切分成适合检索和引用的文本片段。',
  embed: '把文本片段转换成可用于语义检索的向量。',
  vector_upsert: '把新的片段向量写入向量索引。',
  bm25_upsert: '把新的片段写入关键词倒排索引。',
  manifest: '登记文档与分块的对应关系，作为各存储层对齐的基准。',
  caption_enrichment: '为文档中的图片补充文字描述，方便后续检索与引用。',
  skip: '文档内容没有变化，本次跳过重复摄取。',
  compensation: '摄取失败后撤销已写入的数据，恢复到处理前的状态。',
  error: '该阶段执行失败，请结合错误信息排查。',
}

const REASON_LABELS: Record<string, string> = {
  warming_up: '精排模型正在后台预热',
  circuit_open: '精排处于熔断冷却期',
  insufficient_sources: '命中的来源数量不足',
  low_score: '最高相关度低于门槛',
  low_rerank_score: '精排分数低于门槛',
  missing_citations: '缺少可引用的来源',
  llm_not_configured: '未配置回答模型',
  llm_error: '回答模型调用失败',
  unchanged: '文档内容未变化',
  no_candidates: '没有可用候选片段',
}

const hoverIndex = ref<number | null>(null)
const selectedIndex = ref<number | null>(null)

const totalMs = computed(() =>
  Math.max(
    0.01,
    props.stages.reduce((sum, item) => sum + Math.max(0, item.elapsed_ms || 0), 0),
  ),
)

function numDetail(details: Record<string, unknown>, key: string): number | null {
  const value = details[key]
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function strDetail(details: Record<string, unknown>, key: string): string | null {
  const value = details[key]
  return typeof value === 'string' && value.length > 0 ? value : null
}

function boolDetail(details: Record<string, unknown>, key: string): boolean | null {
  const value = details[key]
  return typeof value === 'boolean' ? value : null
}

function formatReason(reason: string | null): string {
  if (!reason) return '未说明原因'
  return REASON_LABELS[reason] ?? reason
}

function toneFor(stage: TraceStageRecord): Tone {
  if (stage.error || stage.stage === 'error') return 'danger'
  if (stage.details?.fallback) return 'warning'
  if (stage.stage === 'no_answer' && stage.details?.answerable === false) return 'warning'
  if (stage.stage === 'rerank' || stage.stage === 'answer_synthesis') return 'purple'
  if (stage.stage === 'fusion' || stage.stage === 'candidate_selection') return 'success'
  return 'accent'
}

const bars = computed<StageBar[]>(() => {
  let offset = 0
  return props.stages.map((stage) => {
    const ms = Math.max(0, stage.elapsed_ms || 0)
    const leftPct = Math.min((offset / totalMs.value) * 100, 98)
    const widthPct = Math.min(Math.max(2, (ms / totalMs.value) * 100), 100 - leftPct)
    offset += ms
    return {
      stage,
      rawKey: stage.stage,
      label: STAGE_LABELS[stage.stage] ?? stage.stage,
      ms,
      leftPct,
      widthPct,
      sharePct: (ms / totalMs.value) * 100,
      tone: toneFor(stage),
    }
  })
})

const activeIndex = computed<number | null>(() => {
  if (hoverIndex.value !== null) return hoverIndex.value
  if (selectedIndex.value !== null) return selectedIndex.value
  return bars.value.length ? 0 : null
})

const activeBar = computed<StageBar | null>(() => {
  const index = activeIndex.value
  if (index === null) return null
  return bars.value[index] ?? null
})

const activeDetail = computed(() => {
  const bar = activeBar.value
  if (!bar) return null
  const stage = bar.stage
  const details = stage.details ?? {}
  const facts: StageFact[] = []

  const push = (text: string, tone?: 'warning' | 'danger') => {
    if (!text) return
    facts.push(tone ? { text, tone } : { text })
  }

  const count = numDetail(details, 'count')
  switch (stage.stage) {
    case 'dense_retrieve':
    case 'sparse_retrieve':
    case 'fusion':
      if (count !== null) push(`返回 ${count} 个候选片段`)
      break
    case 'split':
      if (count !== null) push(`切分出 ${count} 个文本片段`)
      break
    case 'embed':
      if (count !== null) push(`编码 ${count} 条向量`)
      break
    case 'vector_upsert':
      if (count !== null) push(`写入 ${count} 条向量记录`)
      break
    case 'bm25_upsert':
      if (count !== null) push(`写入 ${count} 条关键词记录`)
      break
    case 'load': {
      const parser = strDetail(details, 'parser')
      const textLength = numDetail(details, 'text_length')
      if (parser) push(`解析器：${parser}`)
      if (textLength !== null) push(`提取正文 ${textLength} 字`)
      if (boolDetail(details, 'fallback_used') === true) {
        push('主解析器不可用，已启用备用解析方式', 'warning')
      }
      break
    }
    case 'candidate_selection': {
      const inputCount = numDetail(details, 'input_count')
      const matchedCount = numDetail(details, 'matched_count')
      if (inputCount !== null && matchedCount !== null) {
        push(`保留 ${matchedCount} / ${inputCount} 个候选片段`)
      } else if (inputCount !== null) {
        push(`输入 ${inputCount} 个候选片段`)
      }
      const applied = boolDetail(details, 'applied')
      const reason = strDetail(details, 'reason')
      if (applied === false && reason) push(`未额外筛选：${formatReason(reason)}`)
      break
    }
    case 'rerank': {
      const inputCount = numDetail(details, 'input_count')
      if (inputCount !== null) push(`输入 ${inputCount} 个候选片段进行精排`)
      const warmupState = strDetail(details, 'warmup_state')
      if (warmupState) push(`模型状态：${warmupState}`)
      break
    }
    case 'no_answer': {
      const answerable = boolDetail(details, 'answerable')
      if (answerable === true) push('判定为可回答')
      if (answerable === false) {
        const reason = strDetail(details, 'reason')
        push(`判定为拒答：${formatReason(reason)}`, 'warning')
      }
      break
    }
    case 'answer_synthesis': {
      const generated = boolDetail(details, 'generated')
      const reason = strDetail(details, 'reason')
      if (generated === false && reason) {
        push(`本次未生成回答：${formatReason(reason)}`, 'warning')
      } else if (generated === true) {
        const contextChunks = numDetail(details, 'context_chunks')
        const citationCount = numDetail(details, 'citation_count')
        if (contextChunks !== null) push(`使用 ${contextChunks} 个上下文片段`)
        if (citationCount !== null) push(`附上 ${citationCount} 条引用`)
      }
      break
    }
    case 'caption_enrichment': {
      const captionCount = numDetail(details, 'caption_count')
      if (captionCount !== null) push(`图片描述 ${captionCount} 条`)
      break
    }
    case 'skip': {
      const reason = strDetail(details, 'reason')
      push(`跳过原因：${formatReason(reason)}`)
      break
    }
    default:
      break
  }

  if (boolDetail(details, 'fallback') === true) {
    const reason = strDetail(details, 'reason')
    const reasonText = formatReason(reason)
    const fallbackMethod = strDetail(details, 'fallback_method')
    const suffix = fallbackMethod === 'fusion' ? '，沿用综合排序结果' : ''
    push(`已降级：${reasonText}${suffix}`, 'warning')
  }

  if (stage.error) {
    push(`错误：${stage.error}`, 'danger')
  }

  return {
    label: bar.label,
    rawKey: bar.rawKey,
    method: stage.method,
    ms: bar.ms,
    sharePct: bar.sharePct,
    tone: bar.tone,
    description: STAGE_DESCRIPTIONS[stage.stage] ?? '该阶段没有额外的中文说明。',
    facts,
  }
})
</script>

<template>
  <div class="waterfall">
    <div class="wf-header">
      <div class="wf-heading">
        <span class="wf-title">阶段耗时</span>
        <span class="wf-hint">悬停或点击阶段行查看详情</span>
      </div>
      <span class="mono wf-total">合计 {{ totalMs.toFixed(2) }} ms</span>
    </div>

    <div class="wf-rows">
      <button
        v-for="(item, idx) in bars"
        :key="`${item.stage.stage}-${idx}`"
        type="button"
        class="wf-row"
        :class="{ active: activeIndex === idx }"
        :aria-pressed="selectedIndex === idx"
        @mouseenter="hoverIndex = idx"
        @mouseleave="hoverIndex = null"
        @focus="hoverIndex = idx"
        @blur="hoverIndex = null"
        @click="selectedIndex = idx"
      >
        <div class="wf-meta">
          <div class="wf-label-line">
            <span class="wf-label">{{ item.label }}</span>
            <span class="wf-code mono">{{ item.stage.stage }}</span>
          </div>
          <div class="wf-method mono">{{ item.stage.method }}</div>
        </div>
        <div class="wf-track">
          <div
            class="wf-bar"
            :class="`bar-${item.tone}`"
            :style="{
              left: `${item.leftPct}%`,
              width: `${item.widthPct}%`,
            }"
          />
        </div>
        <div class="wf-time mono">
          <span>{{ item.ms.toFixed(2) }} ms</span>
          <span class="wf-pct">{{ item.sharePct.toFixed(0) }}%</span>
        </div>
      </button>
    </div>

    <div v-if="activeDetail" class="wf-detail" aria-live="polite">
      <div class="wf-detail-head">
        <span class="detail-dot" :class="`dot-${activeDetail.tone}`" />
        <span class="detail-title">{{ activeDetail.label }}</span>
        <span class="detail-code mono">{{ activeDetail.rawKey }}</span>
        <span class="detail-metrics mono">
          {{ activeDetail.ms.toFixed(2) }} ms · 占 {{ activeDetail.sharePct.toFixed(1) }}%
        </span>
      </div>
      <div class="detail-desc">{{ activeDetail.description }}</div>
      <div class="wf-detail-facts">
        <span class="fact mono">方法 {{ activeDetail.method }}</span>
        <span
          v-for="(fact, idx) in activeDetail.facts"
          :key="idx"
          class="fact"
          :class="fact.tone ? `fact-${fact.tone}` : ''"
        >
          {{ fact.text }}
        </span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.waterfall {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.wf-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: 12.5px;
  font-weight: 600;
}

.wf-heading {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}

.wf-title {
  color: var(--text-primary);
}

.wf-hint {
  font-size: 11px;
  font-weight: 400;
  color: var(--text-muted);
}

.wf-total {
  font-size: 12px;
  color: var(--text-muted);
  white-space: nowrap;
}

.wf-rows {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.wf-row {
  display: grid;
  grid-template-columns: 210px minmax(0, 1fr) 116px;
  align-items: center;
  gap: 12px;
  width: 100%;
  padding: 5px 6px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 0.14s ease, border-color 0.14s ease;
}

.wf-row:hover,
.wf-row:focus-visible {
  background: var(--bg-elevated);
  border-color: var(--border-subtle);
  outline: none;
}

.wf-row.active {
  background: var(--bg-elevated);
  border-color: var(--border-subtle);
}

.wf-meta {
  min-width: 0;
}

.wf-label-line {
  display: flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
}

.wf-label {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
  flex-shrink: 0;
}

.wf-code {
  font-size: 10.5px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}

.wf-method {
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.wf-track {
  position: relative;
  height: 18px;
  border-radius: 4px;
  background: var(--bg-subtle);
  overflow: hidden;
}

.wf-bar {
  position: absolute;
  top: 2px;
  bottom: 2px;
  border-radius: 3px;
  transition: width 0.25s ease;
}

.bar-accent {
  background: var(--accent);
}
.bar-success {
  background: var(--success);
}
.bar-purple {
  background: var(--purple);
}
.bar-warning {
  background: var(--warning);
}
.bar-danger {
  background: var(--danger);
}

.wf-time {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
  font-size: 11.5px;
  color: var(--text-secondary);
}

.wf-pct {
  color: var(--text-muted);
  min-width: 30px;
  text-align: right;
}

.wf-detail {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  background: var(--bg-elevated);
}

.wf-detail-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.detail-dot {
  width: 8px;
  height: 8px;
  border-radius: 999px;
  background: var(--accent);
  flex-shrink: 0;
}

.dot-accent {
  background: var(--accent);
}
.dot-success {
  background: var(--success);
}
.dot-purple {
  background: var(--purple);
}
.dot-warning {
  background: var(--warning);
}
.dot-danger {
  background: var(--danger);
}

.detail-title {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.detail-code {
  font-size: 10.5px;
  color: var(--text-muted);
}

.detail-metrics {
  margin-left: auto;
  font-size: 11.5px;
  color: var(--text-secondary);
}

.detail-desc {
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-secondary);
}

.wf-detail-facts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.fact {
  display: inline-flex;
  align-items: center;
  padding: 2px 7px;
  border-radius: 5px;
  background: var(--bg-subtle);
  color: var(--text-secondary);
  font-size: 11px;
  line-height: 1.5;
}

.fact-warning {
  color: var(--warning);
}

.fact-danger {
  color: var(--danger);
}

@media (max-width: 720px) {
  .wf-row {
    grid-template-columns: 1fr;
    gap: 4px;
  }

  .wf-time {
    justify-content: flex-start;
  }

  .detail-metrics {
    margin-left: 0;
  }
}
</style>
