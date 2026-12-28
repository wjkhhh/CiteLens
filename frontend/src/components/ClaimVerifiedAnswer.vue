<!-- 功能：渲染带句级引证核验的回答卡片，支持干净阅读与核验透视切换，点击任意句子联动右侧 PDF 精确标黄原文。 -->
<script setup lang="ts">
import {
  AlertTriangle,
  CheckCircle2,
  Eye,
  EyeOff,
  FileSearch,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-vue-next'
import { computed, ref } from 'vue'
import MarkdownPreview from '@/components/MarkdownPreview.vue'
import type { ClaimStatus, ClaimVerificationReport, VerifiedClaimItem } from '@/types/api'

const props = withDefaults(
  defineProps<{
    answerText: string
    answerSource?: 'llm' | 'extractive' | null
    verification?: ClaimVerificationReport | null
    activeChunkId?: string | null
    streaming?: boolean
  }>(),
  {
    answerSource: null,
    verification: null,
    activeChunkId: null,
    streaming: false,
  },
)

const emit = defineEmits<{
  (e: 'selectClaim', claim: VerifiedClaimItem): void
}>()

// 默认关闭底色透视，保持干净纸面阅读；开启后一览每句核验状态与重合度
const inspectMode = ref(false)
const activeClaimIndex = ref<number | null>(null)

const effectiveSource = computed(() => props.verification?.answer_source ?? props.answerSource)

const sourceBadgeText = computed(() => {
  if (effectiveSource.value === 'llm') return 'LLM 生成回答'
  if (effectiveSource.value === 'extractive') return '离线证据摘要'
  return '检索回答'
})

const summaryTone = computed<'good' | 'warn' | 'danger'>(() => {
  const report = props.verification
  if (!report || report.total_claims === 0) return 'good'
  if (report.unsupported_count > 0) return 'danger'
  if (report.weak_count > 0) return 'warn'
  return 'good'
})

const activeClaim = computed<VerifiedClaimItem | null>(() => {
  if (!props.verification || activeClaimIndex.value === null) return null
  return (
    props.verification.claims.find((claim) => claim.index === activeClaimIndex.value) ?? null
  )
})

function statusLabel(status: ClaimStatus): string {
  if (status === 'supported') return '原文已核验'
  if (status === 'weak') return '部分支撑'
  return '待人工核实'
}

function formatClaimPage(claim: VerifiedClaimItem): string {
  if (claim.matched_pages.length > 1) {
    return `第 ${claim.matched_pages[0]}–${claim.matched_pages[claim.matched_pages.length - 1]} 页`
  }
  if (claim.matched_pages.length === 1) return `第 ${claim.matched_pages[0]} 页`
  if (claim.matched_page !== null && claim.matched_page !== undefined) {
    return `第 ${claim.matched_page} 页`
  }
  return '命中片段'
}

function handleClaimClick(claim: VerifiedClaimItem) {
  activeClaimIndex.value = claim.index
  emit('selectClaim', claim)
}

interface TextSegment {
  text: string
  isCitation: boolean
}

function tokenizeCitations(text: string): TextSegment[] {
  const segments: TextSegment[] = []
  const re = /(\[\d+\])/g
  let lastIndex = 0
  let match: RegExpExecArray | null
  while ((match = re.exec(text)) !== null) {
    if (match.index > lastIndex) {
      segments.push({ text: text.slice(lastIndex, match.index), isCitation: false })
    }
    segments.push({ text: match[1]!, isCitation: true })
    lastIndex = re.lastIndex
  }
  if (lastIndex < text.length) {
    segments.push({ text: text.slice(lastIndex), isCitation: false })
  }
  return segments
}
</script>

<template>
  <div class="verified-answer-card" :class="{ 'inspect-active': inspectMode }">
    <!-- 顶部来源标识与句级核验概览栏 -->
    <div v-if="verification || effectiveSource" class="answer-meta-bar">
      <div class="meta-left">
        <span
          class="source-pill"
          :class="{ extractive: effectiveSource === 'extractive' }"
          :title="
            effectiveSource === 'extractive'
              ? '当前未开启外部 LLM，系统直接从高置信原文片段抽取关键句并标注出处，确保零费用可验证'
              : '由配置的大语言模型结合多路检索证据生成'
          "
        >
          {{ sourceBadgeText }}
        </span>

        <span
          v-if="verification && verification.total_claims > 0"
          class="verify-badge"
          :class="`tone-${summaryTone}`"
          :title="`核验方法：${verification.method} · 耗时 ${verification.elapsed_ms.toFixed(1)} ms`"
        >
          <ShieldCheck v-if="summaryTone === 'good'" :size="12" />
          <AlertTriangle v-else-if="summaryTone === 'warn'" :size="12" />
          <ShieldAlert v-else :size="12" />
          <span>
            {{ verification.supported_count }}/{{ verification.total_claims }} 句已核验
          </span>
          <span v-if="verification.weak_count > 0" class="sub-stat">
            · {{ verification.weak_count }} 句部分支撑
          </span>
          <span v-if="verification.unsupported_count > 0" class="sub-stat">
            · {{ verification.unsupported_count }} 句待核实
          </span>
        </span>
      </div>

      <button
        v-if="verification && verification.claims.length > 0"
        type="button"
        class="inspect-toggle"
        :class="{ active: inspectMode }"
        :aria-pressed="inspectMode"
        title="开启或关闭全句核验底色透视；点击任意句子均可联动右侧 PDF 精确标黄"
        @click="inspectMode = !inspectMode"
      >
        <EyeOff v-if="inspectMode" :size="12" />
        <Eye v-else :size="12" />
        <span>{{ inspectMode ? '收起透视' : '核验透视' }}</span>
      </button>
    </div>

    <!-- 流式未完成或无核验数据时：干净 Markdown 预览 -->
    <div v-if="!verification || !verification.claims.length || streaming" class="plain-body">
      <MarkdownPreview :content="answerText" />
    </div>

    <!-- 核验完成：支持点击任意句子联动右侧 PDF 原文精确标黄 -->
    <div v-else class="claims-body">
      <div class="claims-list">
        <button
          v-for="claim in verification.claims"
          :key="claim.index"
          type="button"
          class="claim-row"
          :class="[
            `status-${claim.status}`,
            {
              selected:
                activeClaimIndex === claim.index ||
                (activeClaimIndex === null && claim.matched_chunk_id === activeChunkId),
            },
          ]"
          :title="`${statusLabel(claim.status)}（匹配度 ${Math.round(claim.support_score * 100)}%）· 点击定位右侧 PDF 原文`"
          @click="handleClaimClick(claim)"
        >
          <span class="claim-dot" :class="`dot-${claim.status}`" aria-hidden="true" />
          <span class="claim-text">
            <template v-for="(seg, sIdx) in tokenizeCitations(claim.text)" :key="sIdx">
              <span v-if="seg.isCitation" class="inline-cit mono">{{ seg.text }}</span>
              <template v-else>{{ seg.text }}</template>
            </template>
          </span>
          <span
            v-if="inspectMode || claim.status !== 'supported'"
            class="claim-tag mono"
            :class="`tag-${claim.status}`"
          >
            {{ Math.round(claim.support_score * 100) }}%
          </span>
        </button>
      </div>

      <!-- 选中句子的溯源明细条 -->
      <div v-if="activeClaim" class="claim-detail-strip" :class="`strip-${activeClaim.status}`">
        <div class="detail-head">
          <span class="detail-status">
            <CheckCircle2 v-if="activeClaim.status === 'supported'" :size="12" />
            <AlertTriangle v-else-if="activeClaim.status === 'weak'" :size="12" />
            <ShieldAlert v-else :size="12" />
            <span>句 #{{ activeClaim.index }} · {{ statusLabel(activeClaim.status) }}</span>
          </span>
          <span v-if="activeClaim.matched_source_name" class="detail-loc mono">
            <FileSearch :size="11" />
            <span>{{ activeClaim.matched_source_name }} · {{ formatClaimPage(activeClaim) }}</span>
          </span>
        </div>
        <p class="detail-reason">{{ activeClaim.reason }}</p>
      </div>

      <div v-else class="claims-hint">
        点击任意一句回答，右侧 PDF 将自动翻页并精确标黄该句对应的原文证据。
      </div>
    </div>
  </div>
</template>

<style scoped>
.verified-answer-card {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  overflow: hidden;
}

.answer-meta-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding: 7px 11px;
  border-bottom: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
}

.meta-left {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.source-pill {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 5px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  color: var(--text-secondary);
}

.source-pill.extractive {
  color: var(--accent);
  border-color: var(--accent-border);
  background: var(--accent-soft);
}

.verify-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
}

.verify-badge.tone-good {
  color: var(--success);
  background: var(--success-soft);
  border: 1px solid var(--success-border);
}

.verify-badge.tone-warn {
  color: var(--warning);
  background: var(--warning-soft);
  border: 1px solid var(--warning-border);
}

.verify-badge.tone-danger {
  color: var(--danger);
  background: var(--danger-soft);
  border: 1px solid var(--danger-border);
}

.sub-stat {
  font-weight: 500;
  opacity: 0.9;
}

.inspect-toggle {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-family: inherit;
  font-size: 11px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.12s ease;
}

.inspect-toggle:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.inspect-toggle.active {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent);
}

.plain-body {
  padding: 11px 13px;
}

.claims-body {
  padding: 9px 11px 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.claims-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.claim-row {
  width: 100%;
  text-align: left;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-primary);
  font-family: inherit;
  font-size: 13px;
  line-height: 1.62;
  cursor: pointer;
  transition: background-color 0.12s ease, border-color 0.12s ease;
}

.claim-row:hover {
  background: var(--bg-elevated);
  border-color: var(--border-subtle);
}

.claim-row.selected {
  background: var(--accent-soft);
  border-color: var(--accent-border);
}

/* 核验透视开启时展示克制的纸面色带 */
.inspect-active .claim-row.status-supported {
  background: var(--success-soft);
  border-color: var(--success-border);
}

.inspect-active .claim-row.status-weak {
  background: var(--warning-soft);
  border-color: var(--warning-border);
}

.inspect-active .claim-row.status-unsupported {
  background: var(--danger-soft);
  border-color: var(--danger-border);
}

.inspect-active .claim-row.selected {
  box-shadow: 0 0 0 1.5px var(--accent);
}

.claim-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  margin-top: 7px;
  flex-shrink: 0;
}

.dot-supported {
  background: var(--success);
}

.dot-weak {
  background: var(--warning);
}

.dot-unsupported {
  background: var(--danger);
}

.claim-text {
  flex: 1;
  min-width: 0;
  word-break: break-word;
}

.inline-cit {
  display: inline-block;
  margin: 0 2px;
  padding: 0 4px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 700;
  color: var(--accent);
  background: var(--accent-soft);
}

.claim-tag {
  flex-shrink: 0;
  font-size: 10.5px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 999px;
  margin-top: 2px;
}

.tag-supported {
  color: var(--success);
  background: var(--success-soft);
}

.tag-weak {
  color: var(--warning);
  background: var(--warning-soft);
}

.tag-unsupported {
  color: var(--danger);
  background: var(--danger-soft);
}

.claim-detail-strip {
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.strip-supported {
  border-color: var(--success-border);
  background: var(--success-soft);
}

.strip-weak {
  border-color: var(--warning-border);
  background: var(--warning-soft);
}

.strip-unsupported {
  border-color: var(--danger-border);
  background: var(--danger-soft);
}

.detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 11px;
  font-weight: 600;
}

.detail-status,
.detail-loc {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.strip-supported .detail-status {
  color: var(--success);
}

.strip-weak .detail-status {
  color: var(--warning);
}

.strip-unsupported .detail-status {
  color: var(--danger);
}

.detail-loc {
  color: var(--text-secondary);
  font-weight: 500;
}

.detail-reason {
  margin: 0;
  font-size: 11.5px;
  color: var(--text-primary);
  line-height: 1.45;
}

.claims-hint {
  font-size: 11px;
  color: var(--text-muted);
  padding: 0 4px;
}
</style>
