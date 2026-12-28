<!-- 功能：对比展示候选分块在语义、关键词、综合排序与二次精排中的名次变化及预热回退状态。 -->
<script setup lang="ts">
import { AlertTriangle, ArrowDownRight, ArrowUpRight, Clock, Minus } from 'lucide-vue-next'
import { computed } from 'vue'
import type { TraceStageRecord } from '@/types/api'

interface CandidateRow {
  chunkId: string
  denseRank: number | null
  sparseRank: number | null
  fusionRank: number | null
  selectedRank: number | null
  rerankRank: number | null
  finalRank: number | null
  rerankScore: number | null
  yearMatch: boolean | null
  deltaFromFusion: number | null
}

const props = defineProps<{
  stages: TraceStageRecord[]
}>()

const REASON_LABELS: Record<string, string> = {
  warming_up: '模型预热中',
  circuit_open: '精排熔断冷却',
  no_candidates: '没有可用候选',
}

const WARMUP_LABELS: Record<string, string> = {
  idle: '未启动',
  warming: '预热中',
  ready: '已就绪',
  failed: '预热失败',
}

const fusionStage = computed(
  () =>
    props.stages.find((s) => s.stage === 'fusion') ??
    props.stages.find((s) => s.stage === 'agent_search'),
)
const selectionStage = computed(() => props.stages.find((s) => s.stage === 'candidate_selection'))
const rerankStage = computed(() => props.stages.find((s) => s.stage === 'rerank'))

const rerankMeta = computed(() => {
  const details = rerankStage.value?.details ?? {}
  return {
    method: rerankStage.value?.method ?? 'NoneReranker',
    fallback: Boolean(details.fallback),
    reason: typeof details.reason === 'string' ? details.reason : null,
    warmupState: typeof details.warmup_state === 'string' ? details.warmup_state : null,
    orderingMethod: typeof details.ordering_method === 'string' ? details.ordering_method : null,
    fusionWeight:
      typeof details.fusion_rank_weight === 'number' ? details.fusion_rank_weight : null,
  }
})

const rows = computed<CandidateRow[]>(() => {
  const map = new Map<string, CandidateRow>()
  const ensure = (chunkId: string): CandidateRow => {
    let row = map.get(chunkId)
    if (!row) {
      row = {
        chunkId,
        denseRank: null,
        sparseRank: null,
        fusionRank: null,
        selectedRank: null,
        rerankRank: null,
        finalRank: null,
        rerankScore: null,
        yearMatch: null,
        deltaFromFusion: null,
      }
      map.set(chunkId, row)
    }
    return row
  }

  const fusionDetails = fusionStage.value?.details ?? {}
  const fusionCandidates = (fusionDetails.candidate_rankings ??
    fusionDetails.rankings ??
    []) as Array<Record<string, unknown>>
  for (const item of fusionCandidates) {
    if (typeof item.chunk_id !== 'string') continue
    const row = ensure(item.chunk_id)
    row.denseRank = asInt(item.dense_rank)
    row.sparseRank = asInt(item.sparse_rank)
    row.fusionRank = asInt(item.fusion_rank)
  }

  const selectionRankings = (selectionStage.value?.details?.rankings ?? []) as Array<
    Record<string, unknown>
  >
  for (const item of selectionRankings) {
    if (typeof item.chunk_id !== 'string') continue
    const row = ensure(item.chunk_id)
    row.selectedRank = asInt(item.selected_rank)
    if (typeof item.year_match === 'boolean') row.yearMatch = item.year_match
  }

  const rerankRankings = (rerankStage.value?.details?.rankings ?? []) as Array<
    Record<string, unknown>
  >
  for (const item of rerankRankings) {
    if (typeof item.chunk_id !== 'string') continue
    const row = ensure(item.chunk_id)
    row.rerankRank = asInt(item.rerank_rank)
    row.finalRank = asInt(item.final_rank)
    row.rerankScore = typeof item.rerank_score === 'number' ? item.rerank_score : null
  }

  const list = Array.from(map.values()).map((row) => {
    const baseline = row.fusionRank
    const effectiveFinal = row.finalRank ?? row.selectedRank ?? row.fusionRank
    return {
      ...row,
      finalRank: effectiveFinal,
      deltaFromFusion:
        baseline !== null && effectiveFinal !== null ? baseline - effectiveFinal : null,
    }
  })

  list.sort((a, b) => (a.finalRank ?? 9999) - (b.finalRank ?? 9999))
  return list
})

function asInt(val: unknown): number | null {
  return typeof val === 'number' && Number.isFinite(val) ? val : null
}

function fmtRank(rank: number | null): string {
  return rank === null ? '—' : `#${rank}`
}

function formatReason(reason: string | null): string {
  if (!reason) return '未说明原因'
  return REASON_LABELS[reason] ?? reason
}

function formatWarmupState(state: string): string {
  return WARMUP_LABELS[state] ?? state
}

function shortChunkId(chunkId: string): string {
  const colon = chunkId.lastIndexOf(':')
  if (colon < 0) {
    if (chunkId.length <= 14) return chunkId
    return `${chunkId.slice(0, 7)}…${chunkId.slice(-4)}`
  }
  const hashPart = chunkId.slice(0, colon)
  const suffix = chunkId.slice(colon)
  if (hashPart.length <= 10) return `${hashPart}${suffix}`
  return `${hashPart.slice(0, 8)}…${suffix}`
}
</script>

<template>
  <div class="rank-flow">
    <div class="rank-head">
      <div class="rank-heading">
        <div class="rank-title">候选片段排名变化</div>
        <div class="rank-subtitle">对比每个片段经过语义、关键词、综合与精排后的名次变化</div>
      </div>
      <div class="rank-badges">
        <span class="badge mono" title="精排方法">{{ rerankMeta.method }}</span>
        <span
          v-if="rerankMeta.warmupState"
          class="badge badge-purple"
          :title="`warmup: ${rerankMeta.warmupState}`"
        >
          预热：{{ formatWarmupState(rerankMeta.warmupState) }}
        </span>
        <span v-if="rerankMeta.fallback" class="badge badge-warning">
          <AlertTriangle :size="12" />
          <span>
            精排已跳过{{ rerankMeta.reason ? ` · ${formatReason(rerankMeta.reason)}` : '' }}
          </span>
        </span>
      </div>
    </div>

    <div v-if="rerankMeta.reason === 'warming_up'" class="warmup-banner">
      <Clock :size="15" class="warmup-icon" />
      <span>精排模型正在后台预热，本次查询直接沿用综合排序返回，未阻塞请求。</span>
    </div>

    <div v-if="!rows.length" class="empty-state" style="padding: 20px">
      <div class="empty-state-desc">该条记录没有候选排名明细，可能是没有命中片段，或数据来自较早版本。</div>
    </div>

    <div v-else class="table-wrap">
      <table class="data-table rank-table">
        <colgroup>
          <col class="col-final" />
          <col class="col-chunk" />
          <col class="col-rank" />
          <col class="col-rank" />
          <col class="col-rank" />
          <col class="col-rank" />
          <col class="col-delta" />
          <col class="col-score" />
        </colgroup>
        <thead>
          <tr>
            <th class="num-col" title="最终名次">最终</th>
            <th title="文本分块编号">分块</th>
            <th class="num-col" title="语义检索名次">语义</th>
            <th class="num-col" title="关键词检索名次">词法</th>
            <th class="num-col" title="综合排序名次">综合</th>
            <th class="num-col" title="二次精排名次">精排</th>
            <th class="num-col" title="相比综合排序的位次变化">变化</th>
            <th class="num-col" title="精排模型打分">精排分</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.chunkId">
            <td class="num-col">
              <span class="rank-pill final mono">{{ fmtRank(row.finalRank) }}</span>
            </td>
            <td class="mono chunk-cell" :title="row.chunkId">{{ shortChunkId(row.chunkId) }}</td>
            <td class="num-col mono">{{ fmtRank(row.denseRank) }}</td>
            <td class="num-col mono">{{ fmtRank(row.sparseRank) }}</td>
            <td class="num-col mono">{{ fmtRank(row.fusionRank) }}</td>
            <td class="num-col mono">{{ fmtRank(row.rerankRank) }}</td>
            <td class="num-col">
              <span
                v-if="row.deltaFromFusion !== null && row.deltaFromFusion > 0"
                class="delta delta-up mono"
                :title="`比综合排序上升 ${row.deltaFromFusion} 位`"
              >
                <ArrowUpRight :size="13" />+{{ row.deltaFromFusion }}
              </span>
              <span
                v-else-if="row.deltaFromFusion !== null && row.deltaFromFusion < 0"
                class="delta delta-down mono"
                :title="`比综合排序下降 ${Math.abs(row.deltaFromFusion)} 位`"
              >
                <ArrowDownRight :size="13" />{{ row.deltaFromFusion }}
              </span>
              <span v-else class="delta delta-flat mono" title="与综合排序名次相同">
                <Minus :size="12" />0
              </span>
            </td>
            <td class="num-col mono">
              {{ row.rerankScore !== null ? row.rerankScore.toFixed(4) : '—' }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.rank-flow {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}

.rank-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.rank-heading {
  min-width: 0;
}

.rank-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.rank-subtitle {
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--text-muted);
}

.rank-badges {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.warmup-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 12px;
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  color: var(--text-secondary);
  font-size: 12.5px;
  line-height: 1.6;
}

.warmup-icon {
  color: var(--warning);
  flex-shrink: 0;
}

.table-wrap {
  overflow-x: hidden;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}

.rank-table {
  width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
}

.rank-table th,
.rank-table td {
  padding: 8px 8px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rank-table th {
  font-size: 11.5px;
}

.rank-table .num-col {
  text-align: center;
}

.rank-table .col-final {
  width: 9%;
}

.rank-table .col-chunk {
  width: 25%;
}

.rank-table .col-rank {
  width: 9%;
}

.rank-table .col-delta {
  width: 14%;
}

.rank-table .col-score {
  width: 16%;
}

.chunk-cell {
  font-size: 11.5px;
  color: var(--text-secondary);
}

.rank-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 34px;
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 700;
}

.rank-pill.final {
  background: var(--accent-soft);
  color: var(--accent);
}

.delta {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 2px;
  font-size: 12px;
  font-weight: 600;
}

.delta-up {
  color: var(--success);
}
.delta-down {
  color: var(--danger);
}
.delta-flat {
  color: var(--text-muted);
}
</style>
