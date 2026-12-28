<!-- 功能：使用原生 SVG 绘制多轮评测的「准度 vs 耗时」权衡散点图与甜点前沿线，并附带多轮实验速览表。 -->
<script setup lang="ts">
import { computed, ref } from 'vue'
import { formatDurationMs, formatRunParamsShort, type EvalRunRecord } from '@/utils/evalHistory'
import { computeParetoFrontierIds } from '@/utils/evalReport'

type ChartMetricKey =
  | 'hit'
  | 'mrr'
  | 'source_coverage'
  | 'page_hit'
  | 'no_answer_correct'
  | 'evidence_text_recall'
  | 'claim_grounded_rate'

const props = defineProps<{
  runs: EvalRunRecord[]
  activeRunId: string | null
  baselineRunId?: string
  candidateRunId?: string
  compareMode: boolean
}>()

const emit = defineEmits<{
  (e: 'selectRun', runId: string): void
}>()

const metricOptions: Array<{ key: ChartMetricKey; label: string }> = [
  { key: 'hit', label: '找对资料 (Hit@K)' },
  { key: 'mrr', label: '排序靠前 (MRR)' },
  { key: 'source_coverage', label: '来源覆盖' },
  { key: 'page_hit', label: '页码命中' },
  { key: 'no_answer_correct', label: '拒答判定' },
  { key: 'evidence_text_recall', label: '证据覆盖' },
  { key: 'claim_grounded_rate', label: '句级核验' },
]

const selectedMetric = ref<ChartMetricKey>('hit')
const hoveredId = ref<string | null>(null)

const SVG_W = 860
const SVG_H = 232
const PAD = { top: 24, right: 32, bottom: 38, left: 56 }
const PLOT_W = SVG_W - PAD.left - PAD.right
const PLOT_H = SVG_H - PAD.top - PAD.bottom

interface PlottedPoint {
  run: EvalRunRecord
  latencyMs: number
  score: number
  x: number
  y: number
  isPareto: boolean
  role: 'baseline' | 'candidate' | 'active' | 'normal'
  labelDx: number
  labelDy: number
}

const timedRuns = computed(() =>
  props.runs.filter((run) => typeof run.summary.timing?.eval_ms === 'number'),
)

const paretoIds = computed(() =>
  computeParetoFrontierIds(
    timedRuns.value.map((run) => ({
      id: run.id,
      runNumber: run.runNumber,
      latencyMs: run.summary.timing!.eval_ms,
      score: run.summary.averages[selectedMetric.value] ?? 0,
    })),
  ),
)

const axisDomain = computed(() => {
  const latencies = timedRuns.value.map((r) => r.summary.timing!.eval_ms)
  const scores = timedRuns.value.map((r) => r.summary.averages[selectedMetric.value] ?? 0)
  const rawMaxMs = latencies.length ? Math.max(...latencies) : 1000
  const maxMs = Math.max(500, Math.ceil((rawMaxMs * 1.15) / 100) * 100)
  const rawMinScore = scores.length ? Math.min(...scores) : 0
  const minScore = Math.max(0, Math.floor((rawMinScore - 0.08) * 10) / 10)
  const maxScore = 1.0
  return {
    minMs: 0,
    maxMs,
    minScore: minScore >= 0.9 ? 0.5 : minScore,
    maxScore,
  }
})

function scaleX(ms: number): number {
  const { minMs, maxMs } = axisDomain.value
  const ratio = Math.max(0, Math.min(1, (ms - minMs) / Math.max(1, maxMs - minMs)))
  return PAD.left + ratio * PLOT_W
}

function scaleY(score: number): number {
  const { minScore, maxScore } = axisDomain.value
  const ratio = Math.max(0, Math.min(1, (score - minScore) / Math.max(0.05, maxScore - minScore)))
  return PAD.top + (1 - ratio) * PLOT_H
}

const plottedPoints = computed<PlottedPoint[]>(() => {
  const raw = timedRuns.value
    .slice()
    .sort((a, b) => a.runNumber - b.runNumber)
    .map((run) => {
      const latencyMs = run.summary.timing!.eval_ms
      const score = run.summary.averages[selectedMetric.value] ?? 0
      let role: PlottedPoint['role'] = 'normal'
      if (props.compareMode) {
        if (run.id === props.candidateRunId) role = 'candidate'
        else if (run.id === props.baselineRunId) role = 'baseline'
      } else if (run.id === props.activeRunId) {
        role = 'active'
      }
      return {
        run,
        latencyMs,
        score,
        x: scaleX(latencyMs),
        y: scaleY(score),
        isPareto: paretoIds.value.has(run.id),
        role,
        labelDx: 9,
        labelDy: -8,
      }
    })

  // 轻微错开位置几乎重叠的标签，避免文字打架
  for (let i = 0; i < raw.length; i += 1) {
    const cur = raw[i]!
    if (cur.x > SVG_W - 70) {
      cur.labelDx = -26
    }
    if (cur.y < PAD.top + 36 && cur.x < PAD.left + 165) {
      cur.labelDx = 11
      cur.labelDy = 15
    } else if (cur.y < PAD.top + 18) {
      cur.labelDy = 15
    }
    for (let j = 0; j < i; j += 1) {
      const prev = raw[j]!
      if (Math.abs(cur.x - prev.x) < 26 && Math.abs(cur.y - prev.y) < 16) {
        cur.labelDy = prev.labelDy < 0 ? 15 : -12
      }
    }
  }
  return raw
})

const frontierPolyline = computed(() => {
  const pts = plottedPoints.value
    .filter((p) => p.isPareto)
    .sort((a, b) => a.latencyMs - b.latencyMs)
  if (pts.length < 2) return ''
  return pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')
})

const yTicks = computed(() => {
  const { minScore, maxScore } = axisDomain.value
  const steps = 4
  const ticks: Array<{ val: number; y: number; label: string }> = []
  for (let i = 0; i <= steps; i += 1) {
    const val = minScore + ((maxScore - minScore) * i) / steps
    ticks.push({
      val,
      y: scaleY(val),
      label: `${Math.round(val * 100)}%`,
    })
  }
  return ticks
})

const xTicks = computed(() => {
  const { maxMs } = axisDomain.value
  const steps = 4
  const ticks: Array<{ val: number; x: number; label: string }> = []
  for (let i = 0; i <= steps; i += 1) {
    const val = (maxMs * i) / steps
    ticks.push({
      val,
      x: scaleX(val),
      label: formatDurationMs(val),
    })
  }
  return ticks
})

const inspectedPoint = computed<PlottedPoint | null>(() => {
  if (hoveredId.value) {
    const matched = plottedPoints.value.find((p) => p.run.id === hoveredId.value)
    if (matched) return matched
  }
  return (
    plottedPoints.value.find((p) => p.role === 'candidate' || p.role === 'active') ??
    plottedPoints.value[plottedPoints.value.length - 1] ??
    null
  )
})

const currentMetricLabel = computed(
  () => metricOptions.find((m) => m.key === selectedMetric.value)?.label ?? selectedMetric.value,
)

function fmtPct(val: number | undefined): string {
  return typeof val === 'number' ? `${(val * 100).toFixed(1)}%` : '—'
}
</script>

<template>
  <section class="panel tradeoff-panel">
    <div class="panel-header tradeoff-head">
      <div class="tradeoff-title-wrap">
        <h2 class="panel-title">多轮实验权衡视图（准度 vs 纯耗时）</h2>
        <span class="badge">越靠左上角越“又快又准”</span>
      </div>
      <div class="metric-tabs" role="tablist" aria-label="切换纵轴指标">
        <button
          v-for="opt in metricOptions"
          :key="opt.key"
          type="button"
          role="tab"
          class="metric-tab"
          :aria-selected="selectedMetric === opt.key"
          :class="{ active: selectedMetric === opt.key }"
          @click="selectedMetric = opt.key"
        >
          {{ opt.label }}
        </button>
      </div>
    </div>

    <div class="tradeoff-body">
      <div v-if="plottedPoints.length >= 2" class="chart-stage">
        <svg
          class="tradeoff-svg"
          :viewBox="`0 0 ${SVG_W} ${SVG_H}`"
          role="img"
          :aria-label="`多轮评测${currentMetricLabel}与耗时权衡散点图`"
        >
          <!-- 甜点方向浅色提示 -->
          <rect
            :x="PAD.left"
            :y="PAD.top"
            :width="PLOT_W * 0.35"
            :height="PLOT_H * 0.35"
            class="sweet-zone"
            rx="4"
          />
          <text :x="PAD.left + 8" :y="PAD.top + 14" class="sweet-label">
            ↖ 甜点区（又快又准）
          </text>

          <!-- 网格线与坐标轴 -->
          <g v-for="tick in yTicks" :key="`y-${tick.label}`">
            <line
              :x1="PAD.left"
              :y1="tick.y"
              :x2="SVG_W - PAD.right"
              :y2="tick.y"
              class="grid-line"
            />
            <text :x="PAD.left - 8" :y="tick.y + 4" text-anchor="end" class="axis-tick mono">
              {{ tick.label }}
            </text>
          </g>

          <g v-for="tick in xTicks" :key="`x-${tick.label}`">
            <line
              :x1="tick.x"
              :y1="PAD.top"
              :x2="tick.x"
              :y2="SVG_H - PAD.bottom"
              class="grid-line grid-line-v"
            />
            <text :x="tick.x" :y="SVG_H - PAD.bottom + 15" text-anchor="middle" class="axis-tick mono">
              {{ tick.label }}
            </text>
          </g>

          <line
            :x1="PAD.left"
            :y1="SVG_H - PAD.bottom"
            :x2="SVG_W - PAD.right"
            :y2="SVG_H - PAD.bottom"
            class="axis-line"
          />
          <line
            :x1="PAD.left"
            :y1="PAD.top"
            :x2="PAD.left"
            :y2="SVG_H - PAD.bottom"
            class="axis-line"
          />

          <text :x="PAD.left + PLOT_W / 2" :y="SVG_H - 6" text-anchor="middle" class="axis-caption">
            纯评测耗时（越左越快）
          </text>

          <!-- 帕累托甜点前沿折线 -->
          <polyline
            v-if="frontierPolyline"
            :points="frontierPolyline"
            fill="none"
            class="frontier-line"
          />

          <!-- 数据点 -->
          <g
            v-for="pt in plottedPoints"
            :key="pt.run.id"
            class="scatter-node"
            tabindex="0"
            role="button"
            :aria-label="`第 ${pt.run.runNumber} 轮，${currentMetricLabel} ${fmtPct(pt.score)}，耗时 ${formatDurationMs(pt.latencyMs)}`"
            @mouseenter="hoveredId = pt.run.id"
            @mouseleave="hoveredId = null"
            @focus="hoveredId = pt.run.id"
            @blur="hoveredId = null"
            @click="emit('selectRun', pt.run.id)"
            @keydown.enter.prevent="emit('selectRun', pt.run.id)"
          >
            <circle
              v-if="pt.isPareto"
              :cx="pt.x"
              :cy="pt.y"
              r="10"
              class="dot-halo"
            />
            <circle
              :cx="pt.x"
              :cy="pt.y"
              :r="pt.role === 'candidate' || pt.role === 'active' ? 6.5 : 5.5"
              class="scatter-dot"
              :class="`dot-${pt.role}`"
            />
            <text
              :x="pt.x + pt.labelDx"
              :y="pt.y + pt.labelDy"
              class="dot-label mono"
              :class="{ 'dot-label-active': pt.role === 'candidate' || pt.role === 'active' }"
            >
              #{{ pt.run.runNumber }}
            </text>
          </g>
        </svg>

        <div v-if="inspectedPoint" class="inspect-strip">
          <div class="inspect-main">
            <strong class="mono">#{{ inspectedPoint.run.runNumber }}</strong>
            <span class="mono">{{ formatRunParamsShort(inspectedPoint.run.params) }}</span>
            <span v-if="inspectedPoint.isPareto" class="badge badge-success">甜点前沿</span>
            <span v-else class="badge">可被更优方案替代</span>
          </div>
          <div class="inspect-metrics mono">
            <span>{{ currentMetricLabel }}：<strong>{{ fmtPct(inspectedPoint.score) }}</strong></span>
            <span>纯耗时：<strong>{{ formatDurationMs(inspectedPoint.latencyMs) }}</strong></span>
          </div>
        </div>
      </div>

      <div v-else class="tradeoff-note">
        当前包含耗时记录的实验不足 2 轮（较早保存的历史无耗时字段），再跑 1 次即可生成完整的「准度 vs 耗时」散点图。
      </div>

      <!-- 紧凑多轮速览矩阵 -->
      <div class="matrix-wrap">
        <table class="data-table matrix-table">
          <thead>
            <tr>
              <th>轮次</th>
              <th>生效参数</th>
              <th class="nowrap-cell">Hit@K</th>
              <th class="nowrap-cell">MRR</th>
              <th class="nowrap-cell">来源覆盖</th>
              <th class="nowrap-cell">页码命中</th>
              <th class="nowrap-cell">拒答判定</th>
              <th class="nowrap-cell">证据覆盖</th>
              <th class="nowrap-cell">句级核验</th>
              <th class="nowrap-cell">纯耗时</th>
              <th class="nowrap-cell">定位</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="run in runs"
              :key="run.id"
              class="matrix-row"
              :class="{ 'matrix-row-active': run.id === activeRunId || (compareMode && (run.id === baselineRunId || run.id === candidateRunId)) }"
              @click="emit('selectRun', run.id)"
            >
              <td class="mono nowrap-cell">
                <strong>#{{ run.runNumber }}</strong>
                <span v-if="compareMode && run.id === baselineRunId" class="mini-tag">A</span>
                <span v-if="compareMode && run.id === candidateRunId" class="mini-tag mini-tag-b">B</span>
              </td>
              <td class="mono">{{ formatRunParamsShort(run.params) }}</td>
              <td class="mono nowrap-cell">{{ fmtPct(run.summary.averages.hit) }}</td>
              <td class="mono nowrap-cell">{{ fmtPct(run.summary.averages.mrr) }}</td>
              <td class="mono nowrap-cell">{{ fmtPct(run.summary.averages.source_coverage) }}</td>
              <td class="mono nowrap-cell">{{ fmtPct(run.summary.averages.page_hit) }}</td>
              <td class="mono nowrap-cell">{{ fmtPct(run.summary.averages.no_answer_correct) }}</td>
              <td class="mono nowrap-cell">{{ fmtPct(run.summary.averages.evidence_text_recall) }}</td>
              <td class="mono nowrap-cell">{{ fmtPct(run.summary.averages.claim_grounded_rate) }}</td>
              <td class="mono nowrap-cell">{{ formatDurationMs(run.summary.timing?.eval_ms) }}</td>
              <td class="nowrap-cell">
                <span v-if="paretoIds.has(run.id)" class="badge badge-success">甜点前沿</span>
                <span v-else-if="run.summary.timing" class="muted-cell">普通</span>
                <span v-else class="muted-cell">—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>

<style scoped>
.tradeoff-panel {
  overflow: hidden;
}

.tradeoff-head {
  padding: 10px 16px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.tradeoff-title-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.metric-tabs {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}

.metric-tab {
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  border-radius: 999px;
  padding: 3px 10px;
  font-family: inherit;
  font-size: 11.5px;
  cursor: pointer;
  transition: border-color 0.14s ease, color 0.14s ease, background-color 0.14s ease;
}

.metric-tab:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.metric-tab.active {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.tradeoff-body {
  padding: 12px 16px 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.chart-stage {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tradeoff-svg {
  width: 100%;
  height: auto;
  max-height: 256px;
  display: block;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
}

.sweet-zone {
  fill: var(--success-soft);
  opacity: 0.45;
}

.sweet-label {
  font-size: 10.5px;
  fill: var(--success);
  font-weight: 600;
}

.grid-line {
  stroke: var(--border-subtle);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}

.grid-line-v {
  opacity: 0.65;
}

.axis-line {
  stroke: var(--border-strong);
  stroke-width: 1.1;
}

.axis-tick {
  font-size: 10.5px;
  fill: var(--text-muted);
}

.axis-caption {
  font-size: 10.5px;
  fill: var(--text-muted);
}

.frontier-line {
  stroke: var(--success);
  stroke-width: 1.6;
  stroke-dasharray: 5 4;
  opacity: 0.78;
}

.scatter-node {
  cursor: pointer;
  outline: none;
}

.dot-halo {
  fill: var(--success-soft);
  stroke: var(--success-border);
  stroke-width: 1;
}

.scatter-dot {
  stroke: var(--bg-surface);
  stroke-width: 1.8;
  transition: r 0.14s ease;
}

.dot-active,
.dot-candidate {
  fill: var(--accent);
}

.dot-baseline {
  fill: var(--text-secondary);
}

.dot-normal {
  fill: var(--text-muted);
}

.scatter-node:hover .scatter-dot,
.scatter-node:focus .scatter-dot {
  stroke: var(--accent);
  stroke-width: 2.2;
}

.dot-label {
  font-size: 11px;
  fill: var(--text-secondary);
  font-weight: 600;
  pointer-events: none;
}

.dot-label-active {
  fill: var(--accent);
}

.inspect-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 7px 12px;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  border: 1px solid var(--border-subtle);
  font-size: 12px;
  color: var(--text-secondary);
}

.inspect-main,
.inspect-metrics {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.inspect-metrics strong {
  color: var(--text-primary);
}

.tradeoff-note {
  font-size: 12.5px;
  color: var(--text-muted);
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
}

.matrix-wrap {
  overflow-x: auto;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
}

.matrix-table {
  font-size: 12px;
}

.matrix-row {
  cursor: pointer;
}

.matrix-row:hover td {
  background: var(--bg-elevated);
}

.matrix-row-active td {
  background: var(--accent-soft);
}

.nowrap-cell {
  white-space: nowrap;
}

.mini-tag {
  margin-left: 5px;
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bg-subtle);
  color: var(--text-secondary);
  border: 1px solid var(--border-strong);
}

.mini-tag-b {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent-border);
}

.muted-cell {
  color: var(--text-muted);
}
</style>
