<!-- 功能：实现评测基准看板，支持内存级检索参数调参试跑、本地跑分历史留存与两次实验 A/B 差异对比。 -->
<script setup lang="ts">
import {
  BarChart3,
  CheckCircle2,
  Clock,
  Download,
  GitCompareArrows,
  Play,
  RotateCcw,
  ScatterChart,
  SlidersHorizontal,
  Trash2,
  XCircle,
} from 'lucide-vue-next'
import { computed, onMounted, ref, watch } from 'vue'
import { apiClient } from '@/api/client'
import EvalTradeoffChart from '@/components/EvalTradeoffChart.vue'
import UiSelect, { type UiSelectOption } from '@/components/UiSelect.vue'
import { useWorkbenchStore } from '@/stores/workbench'
import type {
  EvaluationCaseResult,
  EvaluationDatasetItem,
  EvaluationRetrievalParams,
  RerankerCapability,
} from '@/types/api'
import {
  clearEvalHistory,
  compareEvalRuns,
  DEFAULT_AGENTIC_MAX_STEPS,
  formatDurationMs,
  formatRunOptionLabel,
  formatRunParamsShort,
  isAgenticMode,
  isRerankerEnabled,
  loadEvalHistory,
  saveEvalHistory,
  type CaseDiffStatus,
  type EvalComparisonReport,
  type EvalRunRecord,
  type MetricDiffItem,
} from '@/utils/evalHistory'
import { buildEvaluationMarkdownReport } from '@/utils/evalReport'

const store = useWorkbenchStore()

const datasets = ref<EvaluationDatasetItem[]>([])
const selectedPath = ref('data/golden/cn_tech_benchmark.jsonl')
const topK = ref(5)
const running = ref(false)

// 临时检索参数（仅内存试跑，不改磁盘配置）
const defaultParams = ref<EvaluationRetrievalParams>({
  dense_weight: 0.7,
  sparse_weight: 0.3,
  min_score: 0.2,
  top_k: 5,
  candidate_multiplier: 3,
  reranker_provider: 'none',
  retrieval_mode: 'standard',
  agentic_max_steps: DEFAULT_AGENTIC_MAX_STEPS,
})
const rerankerCapability = ref<RerankerCapability>({
  available: false,
  model: 'cross-encoder/mmarco-mMiniLMv2-L12-H384-v1',
  cached_locally: false,
  warmed_up: false,
  reason: '正在检测本地精排环境...',
})
const tuningOpen = ref(false)
const densePct = ref(70)
const minScore = ref(0.2)
const candidateMultiplier = ref(3)
const rerankerEnabled = ref(false)
const evalRetrievalMode = ref<'standard' | 'agentic'>('standard')
const evalAgenticMaxSteps = ref(3)

// 本地评测历史与 A/B 对比状态
const history = ref<EvalRunRecord[]>(loadEvalHistory())
const activeRunId = ref<string | null>(null)
const compareMode = ref(false)
const tradeoffOpen = ref(false)
const baselineRunId = ref<string>('')
const candidateRunId = ref<string>('')

const singleFilter = ref<'all' | 'issues'>('all')
const diffFilter = ref<'all' | 'changed' | 'improved' | 'regressed'>('all')

const datasetOptions = computed<UiSelectOption<string>[]>(() => {
  if (!datasets.value.length) {
    return [{ value: 'data/golden/minimal.jsonl', label: 'minimal.jsonl' }]
  }
  return datasets.value.map((ds) => ({
    value: ds.path,
    label: ds.name,
    meta: `${ds.case_count} 例`,
  }))
})

const topKOptions: UiSelectOption<number>[] = [
  { value: 3, label: 'Top 3' },
  { value: 5, label: 'Top 5' },
  { value: 8, label: 'Top 8' },
]

const sparsePct = computed(() => Math.max(0, 100 - densePct.value))

const rerankerShortModel = computed(() => {
  const full = rerankerCapability.value.model || ''
  const parts = full.split('/')
  return parts[parts.length - 1] || full
})

const hasCustomParams = computed(() => {
  const defDensePct = Math.round(defaultParams.value.dense_weight * 100)
  const defMult = defaultParams.value.candidate_multiplier ?? 3
  const defRerank = isRerankerEnabled(defaultParams.value)
  const defAgentic = isAgenticMode(defaultParams.value)
  const defSteps = defaultParams.value.agentic_max_steps ?? DEFAULT_AGENTIC_MAX_STEPS
  return (
    Math.abs(densePct.value - defDensePct) >= 1 ||
    Math.abs(minScore.value - defaultParams.value.min_score) >= 0.005 ||
    candidateMultiplier.value !== defMult ||
    rerankerEnabled.value !== defRerank ||
    (evalRetrievalMode.value === 'agentic') !== defAgentic ||
    (evalRetrievalMode.value === 'agentic' && evalAgenticMaxSteps.value !== defSteps)
  )
})

const datasetRuns = computed(() =>
  history.value.filter((run) => run.datasetPath === selectedPath.value),
)

const activeRun = computed<EvalRunRecord | null>(() => {
  if (!datasetRuns.value.length) return null
  return datasetRuns.value.find((r) => r.id === activeRunId.value) ?? datasetRuns.value[0] ?? null
})

const runSelectOptions = computed<UiSelectOption<string>[]>(() =>
  datasetRuns.value.map((run) => ({
    value: run.id,
    label: formatRunOptionLabel(run),
    meta: `Hit ${Math.round((run.summary.averages.hit ?? 0) * 100)}%`,
  })),
)

const comparison = computed<EvalComparisonReport | null>(() => {
  if (!compareMode.value || datasetRuns.value.length < 2) return null
  const base = datasetRuns.value.find((r) => r.id === baselineRunId.value)
  const cand = datasetRuns.value.find((r) => r.id === candidateRunId.value)
  if (!base || !cand) return null
  return compareEvalRuns(base, cand)
})

const displayedRun = computed<EvalRunRecord | null>(
  () => comparison.value?.candidate ?? activeRun.value,
)

const summary = computed(() => displayedRun.value?.summary ?? null)

interface MetricCardItem {
  key: string
  title: string
  techTag: string
  value: number
  pct: number
  pctText: string
  rawText: string
  summary: string
  hint: string
  tone: 'good' | 'mid' | 'low'
  diff: MetricDiffItem | null
}

function metricTone(val: number): 'good' | 'mid' | 'low' {
  if (val >= 0.8) return 'good'
  if (val >= 0.5) return 'mid'
  return 'low'
}

const metricCards = computed<MetricCardItem[]>(() => {
  const run = displayedRun.value
  const avg = run?.summary.averages
  if (!run || !avg) return []
  const k = run.params.top_k
  const defs: Array<{
    key: string
    title: string
    techTag: string
    summary: string
    hint: string
  }> = [
    {
      key: 'hit',
      title: '找对资料的比例',
      techTag: `Hit@${k}`,
      summary: `前 ${k} 条检索结果里，只要至少有 1 条命中了目标文档或目标分块，这道题就算找对了。`,
      hint: `只看前 ${k} 条里“有没有找到”，不区分它排在第 1 位还是第 ${k} 位。`,
    },
    {
      key: 'mrr',
      title: '正确结果排得有多靠前',
      techTag: 'MRR',
      summary:
        '看第一条正确答案排在第几名：排第 1 名得 100%，第 2 名得 50%，第 3 名得 33%，越靠前分数越高。',
      hint: '比 Hit@K 更严格，用来判断系统有没有把最关键的证据顶到最前面。',
    },
    {
      key: 'source_coverage',
      title: '参考文档找全了吗',
      techTag: '来源覆盖',
      summary:
        '有些问题需要 1 份或多份文档共同作答，这里统计返回结果里实际找齐了多少比例的目标文档。',
      hint: '例如题目需要 2 份文档支撑，只找回 1 份记 50%，全部找齐记 100%。',
    },
    {
      key: 'page_hit',
      title: 'PDF 页码定得准不准',
      techTag: 'Page Hit',
      summary:
        '不仅要找对文档，还要命中答案真正所在的 PDF 物理页码，只有文档和页码同时对上才算命中。',
      hint: '直接决定在“知识问答”点击引用角标时，右侧 PDF 能否一次翻到正确那一页。',
    },
    {
      key: 'no_answer_correct',
      title: '该答就答 / 该拒答就拒答',
      techTag: '拒答判定',
      summary:
        '检查系统会不会胡编乱造：文档里有答案的题应当正常作答，超出文档范围的问题应当主动拒答。',
      hint: '统计所有“可答题 + 超纲题”的判定一致率，越高说明越稳健、越少瞎编。',
    },
    {
      key: 'evidence_text_recall',
      title: '关键证据原文覆盖度',
      techTag: '证据召回',
      summary:
        '对比召回片段的正文与标准答案所需的关键原文词条，衡量找回来的内容是不是真的包含解题依据。',
      hint: '如果文档找对了但这项偏低，通常说明切块位置偏了，或只沾到了标题/目录。',
    },
    {
      key: 'claim_grounded_rate',
      title: '回答句级引证核验率',
      techTag: '句级核验',
      summary:
        '将可答题生成的回答拆成逐条陈述，校验每句话在检索原文中的词项与数值支撑比例，衡量抗幻觉能力。',
      hint: '越接近 100% 说明每句结论都能在右侧 PDF 原文中找到直接出处。',
    },
  ]
  const diffs = comparison.value?.metricDiffs ?? {}
  return defs
    .filter((def) => typeof avg[def.key] === 'number')
    .map((def) => {
      const value = avg[def.key]!
      return {
        ...def,
        value,
        pct: Math.max(0, Math.min(100, Math.round(value * 100))),
        pctText: `${(value * 100).toFixed(1)}%`,
        rawText: value.toFixed(3),
        tone: metricTone(value),
        diff: diffs[def.key] ?? null,
      }
    })
})

function isCaseIssue(item: EvaluationCaseResult): boolean {
  if (item.no_answer_correct < 1) return true
  if (!item.expected_answerable) return false
  if (item.hit < 1) return true
  if (typeof item.page_hit === 'number' && item.page_hit < 1) return true
  return false
}

const caseStats = computed(() => {
  const cases = summary.value?.cases ?? []
  const answerable = cases.filter((c) => c.expected_answerable).length
  const unanswerable = cases.length - answerable
  const issues = cases.filter((c) => isCaseIssue(c)).length
  return { total: cases.length, answerable, unanswerable, issues }
})

const filteredSingleCases = computed(() => {
  const cases = summary.value?.cases ?? []
  const indexed = cases.map((item, idx) => ({ item, index: idx + 1 }))
  if (singleFilter.value === 'issues') {
    return indexed.filter(({ item }) => isCaseIssue(item))
  }
  return indexed
})

const filteredDiffCases = computed(() => {
  const list = comparison.value?.caseDiffs ?? []
  if (diffFilter.value === 'changed') {
    return list.filter((row) => row.status !== 'unchanged')
  }
  if (diffFilter.value === 'improved') {
    return list.filter((row) => row.status === 'improved')
  }
  if (diffFilter.value === 'regressed') {
    return list.filter((row) => row.status === 'regressed')
  }
  return list
})

function diffStatusLabel(status: CaseDiffStatus): string {
  if (status === 'improved') return '变好'
  if (status === 'regressed') return '退化'
  if (status === 'mixed') return '互有涨跌'
  return '无变化'
}

function diffStatusBadge(status: CaseDiffStatus): string {
  if (status === 'improved') return 'badge-success'
  if (status === 'regressed') return 'badge-danger'
  if (status === 'mixed') return 'badge-warning'
  return ''
}

function resetTuningParams() {
  densePct.value = Math.round(defaultParams.value.dense_weight * 100)
  minScore.value = defaultParams.value.min_score
  candidateMultiplier.value = defaultParams.value.candidate_multiplier ?? 3
  rerankerEnabled.value =
    rerankerCapability.value.available && isRerankerEnabled(defaultParams.value)
  evalRetrievalMode.value = isAgenticMode(defaultParams.value) ? 'agentic' : 'standard'
  evalAgenticMaxSteps.value = defaultParams.value.agentic_max_steps ?? DEFAULT_AGENTIC_MAX_STEPS
}

function applyWeightPreset(pct: number) {
  densePct.value = pct
}

function applyThresholdPreset(val: number) {
  minScore.value = val
}

function applyMultiplierPreset(val: number) {
  candidateMultiplier.value = val
}

function setRerankerEnabled(enabled: boolean) {
  if (enabled && !rerankerCapability.value.available) return
  rerankerEnabled.value = enabled
}

function syncCompareSelectionForDataset() {
  const runs = datasetRuns.value
  if (!runs.length) {
    activeRunId.value = null
    compareMode.value = false
    baselineRunId.value = ''
    candidateRunId.value = ''
    return
  }
  if (!runs.some((r) => r.id === activeRunId.value)) {
    activeRunId.value = runs[0]!.id
  }
  if (runs.length < 2) {
    compareMode.value = false
    candidateRunId.value = runs[0]!.id
    baselineRunId.value = runs[0]!.id
    return
  }
  if (!runs.some((r) => r.id === candidateRunId.value)) {
    candidateRunId.value = runs[0]!.id
  }
  if (!runs.some((r) => r.id === baselineRunId.value) || baselineRunId.value === candidateRunId.value) {
    baselineRunId.value = runs[1]!.id
  }
}

watch(selectedPath, () => {
  singleFilter.value = 'all'
  diffFilter.value = 'all'
  syncCompareSelectionForDataset()
})

async function loadDatasets() {
  try {
    const resp = await apiClient.listEvaluationDatasets()
    datasets.value = resp.datasets
    if (resp.reranker_capability) {
      rerankerCapability.value = resp.reranker_capability
    }
    if (resp.defaults) {
      defaultParams.value = resp.defaults
      densePct.value = Math.round(resp.defaults.dense_weight * 100)
      minScore.value = resp.defaults.min_score
      candidateMultiplier.value = resp.defaults.candidate_multiplier ?? 3
      rerankerEnabled.value =
        rerankerCapability.value.available && isRerankerEnabled(resp.defaults)
    }
    if (resp.datasets.length && !resp.datasets.some((d) => d.path === selectedPath.value)) {
      selectedPath.value = resp.datasets[0]!.path
    }
    syncCompareSelectionForDataset()
  } catch (err) {
    store.handleActionError(err, '加载 Golden 测试集列表失败')
  }
}

async function runEval() {
  if (!selectedPath.value.trim()) return
  running.value = true
  try {
    const denseWeight = Number((densePct.value / 100).toFixed(2))
    const sparseWeight = Number((1 - denseWeight).toFixed(2))
    const desiredReranker: 'none' | 'cross_encoder' =
      rerankerEnabled.value && rerankerCapability.value.available ? 'cross_encoder' : 'none'
    const resp = await apiClient.runEvaluation({
      golden_path: selectedPath.value,
      top_k: topK.value,
      quality_provider: 'none',
      dense_weight: denseWeight,
      sparse_weight: sparseWeight,
      min_score: Number(minScore.value.toFixed(2)),
      candidate_multiplier: candidateMultiplier.value,
      reranker_provider: desiredReranker,
      retrieval_mode: evalRetrievalMode.value,
      agentic_max_steps: evalRetrievalMode.value === 'agentic' ? evalAgenticMaxSteps.value : undefined,
    })
    if (resp.status === 'ok') {
      if (desiredReranker === 'cross_encoder') {
        rerankerCapability.value = { ...rerankerCapability.value, warmed_up: true }
      }
      const matched = datasets.value.find((d) => d.path === selectedPath.value)
      const nextNum =
        history.value.reduce((max, item) => Math.max(max, item.runNumber), 0) + 1
      const effectiveParams: EvaluationRetrievalParams = resp.payload.retrieval_params ?? {
        dense_weight: denseWeight,
        sparse_weight: sparseWeight,
        min_score: Number(minScore.value.toFixed(2)),
        top_k: topK.value,
        candidate_multiplier: candidateMultiplier.value,
        reranker_provider: desiredReranker,
        retrieval_mode: evalRetrievalMode.value,
        agentic_max_steps: evalRetrievalMode.value === 'agentic' ? evalAgenticMaxSteps.value : null,
      }
      const prevSameDataset = datasetRuns.value[0] ?? null
      const record: EvalRunRecord = {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        runNumber: nextNum,
        createdAt: new Date().toISOString(),
        datasetPath: selectedPath.value,
        datasetName: matched?.name || selectedPath.value,
        params: effectiveParams,
        summary: resp.payload,
      }
      history.value = saveEvalHistory([record, ...history.value])
      activeRunId.value = record.id
      singleFilter.value = 'all'
      diffFilter.value = 'all'

      if (prevSameDataset) {
        candidateRunId.value = record.id
        baselineRunId.value = prevSameDataset.id
      }
      const timingNote = resp.payload.timing
        ? ` · 耗时 ${formatDurationMs(resp.payload.timing.eval_ms)}`
        : ''
      store.notify(
        'success',
        `离线评测 #${nextNum} 完成`,
        `共评估 ${resp.payload.case_count} 题 · ${formatRunParamsShort(effectiveParams)}${timingNote}`,
      )
    } else {
      store.notify('warning', `评测未执行 (${resp.message})`)
    }
  } catch (err) {
    store.handleActionError(err, '运行离线评测失败')
  } finally {
    running.value = false
  }
}

function selectHistoryRun(run: EvalRunRecord) {
  activeRunId.value = run.id
  compareMode.value = false
}

function selectRunById(runId: string) {
  const found = datasetRuns.value.find((r) => r.id === runId)
  if (!found) return
  if (compareMode.value) {
    candidateRunId.value = found.id
  } else {
    activeRunId.value = found.id
  }
}

async function exportMarkdownReport() {
  if (!displayedRun.value) return
  const md = buildEvaluationMarkdownReport({
    datasetName: displayedRun.value.datasetName,
    runs: datasetRuns.value,
    activeRun: activeRun.value,
    comparison: compareMode.value ? comparison.value : null,
  })
  const safeName = displayedRun.value.datasetName.replace(/[^a-zA-Z0-9._-]+/g, '_')
  const fileName = compareMode.value
    ? `eval-ab-report-${safeName}.md`
    : `eval-report-${safeName}.md`

  const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = fileName
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)

  let copied = false
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(md)
      copied = true
    }
  } catch {
    copied = false
  }

  store.notify(
    'success',
    copied ? '已下载并复制 Markdown 实验报告' : '已下载 Markdown 实验报告',
    `文件名：${fileName}`,
  )
}

function toggleCompareMode() {
  if (datasetRuns.value.length < 2) return
  if (!compareMode.value) {
    candidateRunId.value = activeRun.value?.id ?? datasetRuns.value[0]!.id
    const other =
      datasetRuns.value.find((r) => r.id !== candidateRunId.value) ?? datasetRuns.value[1]!
    baselineRunId.value = other.id
    diffFilter.value = 'all'
  }
  compareMode.value = !compareMode.value
}

function handleClearHistory() {
  const remaining = history.value.filter((run) => run.datasetPath !== selectedPath.value)
  if (!remaining.length) {
    clearEvalHistory()
    history.value = []
  } else {
    history.value = saveEvalHistory(remaining)
  }
  syncCompareSelectionForDataset()
  store.notify('info', '已清空当前测试集的本地跑分记录')
}

function fmtPct(val: number | undefined): string {
  return typeof val === 'number' ? `${(val * 100).toFixed(1)}%` : '—'
}

onMounted(() => {
  void loadDatasets()
})
</script>

<template>
  <div class="eval-page">
    <div class="page-header">
      <div>
        <h1 class="page-title">效果评测</h1>
        <p class="page-subtitle">
          选择本地基准测试集跑一遍离线评测，支持临时调整检索权重与拒答门槛试跑，并与历史跑分做 A/B 差异对比。
        </p>
      </div>
      <div class="eval-controls">
        <UiSelect
          v-model="selectedPath"
          class="dataset-select"
          :options="datasetOptions"
          :menu-min-width="340"
          aria-label="选择测试集"
        />
        <UiSelect
          v-model="topK"
          class="topk-select"
          :options="topKOptions"
          :menu-min-width="110"
          aria-label="每题返回条数"
        />
        <button
          class="btn"
          :class="{ 'btn-tuned': tuningOpen || hasCustomParams }"
          type="button"
          title="展开或收起临时检索参数滑块（仅本次内存生效，不修改本地配置）"
          @click="tuningOpen = !tuningOpen"
        >
          <SlidersHorizontal :size="14" />
          <span>参数试跑</span>
          <span v-if="hasCustomParams" class="tuned-dot" aria-label="已调整临时参数" />
        </button>
        <button class="btn btn-primary" type="button" :disabled="running" @click="runEval">
          <Play :size="14" />
          <span>
            {{ running ? (rerankerEnabled ? '精排评测中...' : '评测中...') : '运行离线评测' }}
          </span>
        </button>
      </div>
    </div>

    <!-- 可折叠：临时检索参数试跑区 -->
    <section v-if="tuningOpen" class="panel tuning-panel">
      <div class="panel-header tuning-head">
        <div class="tuning-title-wrap">
          <h2 class="panel-title">
            <SlidersHorizontal :size="14" />
            <span>临时检索参数试跑</span>
          </h2>
          <span class="badge">仅本次内存生效 · 不改磁盘配置</span>
        </div>
        <button
          class="btn btn-sm btn-ghost"
          type="button"
          :disabled="!hasCustomParams"
          @click="resetTuningParams"
        >
          <RotateCcw :size="13" />
          <span>恢复默认</span>
        </button>
      </div>

      <div class="tuning-grid">
        <div class="tuning-field">
          <div class="tuning-label-row">
            <span class="tuning-label">语义 / 关键词融合权重</span>
            <span class="tuning-value mono">语义 {{ densePct }}% · 关键词 {{ sparsePct }}%</span>
          </div>
          <input
            v-model.number="densePct"
            type="range"
            min="0"
            max="100"
            step="5"
            class="range-slider"
            aria-label="语义检索权重百分比"
          />
          <div class="preset-chips">
            <button
              type="button"
              class="preset-chip"
              :class="{ active: densePct === 0 }"
              @click="applyWeightPreset(0)"
            >
              纯关键词 0/100
            </button>
            <button
              type="button"
              class="preset-chip"
              :class="{ active: densePct === 50 }"
              @click="applyWeightPreset(50)"
            >
              均衡 50/50
            </button>
            <button
              type="button"
              class="preset-chip"
              :class="{ active: densePct === 70 }"
              @click="applyWeightPreset(70)"
            >
              默认 70/30
            </button>
            <button
              type="button"
              class="preset-chip"
              :class="{ active: densePct === 90 }"
              @click="applyWeightPreset(90)"
            >
              偏语义 90/10
            </button>
          </div>
          <p class="tuning-hint">
            语义权重高更擅长意思相近但措辞不同的提问；关键词权重高更擅长专有名词、函数名和精确数字。
          </p>
        </div>

        <div class="tuning-field">
          <div class="tuning-label-row">
            <span class="tuning-label">拒答最低相关度门槛</span>
            <span class="tuning-value mono">min_score = {{ minScore.toFixed(2) }}</span>
          </div>
          <input
            v-model.number="minScore"
            type="range"
            min="0"
            max="0.8"
            step="0.02"
            class="range-slider"
            aria-label="拒答最低相关度门槛"
          />
          <div class="preset-chips">
            <button
              type="button"
              class="preset-chip"
              :class="{ active: Math.abs(minScore - 0.1) < 0.005 }"
              @click="applyThresholdPreset(0.1)"
            >
              宽松 0.10
            </button>
            <button
              type="button"
              class="preset-chip"
              :class="{ active: Math.abs(minScore - 0.2) < 0.005 }"
              @click="applyThresholdPreset(0.2)"
            >
              默认 0.20
            </button>
            <button
              type="button"
              class="preset-chip"
              :class="{ active: Math.abs(minScore - 0.36) < 0.005 }"
              @click="applyThresholdPreset(0.36)"
            >
              较严 0.36
            </button>
            <button
              type="button"
              class="preset-chip"
              :class="{ active: Math.abs(minScore - 0.5) < 0.005 }"
              @click="applyThresholdPreset(0.5)"
            >
              严格 0.50
            </button>
          </div>
          <p class="tuning-hint">
            门槛越高越保守，超纲题越容易被正确拒答；但设得过高可能误杀语料里表述较隐晦的正例，适合用 A/B 对比观察权衡。
          </p>
        </div>

        <div class="tuning-field">
          <div class="tuning-label-row">
            <span class="tuning-label">初筛放大倍数</span>
            <span class="tuning-value mono">
              {{ candidateMultiplier }}×（每路先捞 {{ topK * candidateMultiplier }} 条）
            </span>
          </div>
          <input
            v-model.number="candidateMultiplier"
            type="range"
            min="1"
            max="8"
            step="1"
            class="range-slider"
            aria-label="初筛放大倍数"
          />
          <div class="preset-chips">
            <button
              type="button"
              class="preset-chip"
              :class="{ active: candidateMultiplier === 1 }"
              @click="applyMultiplierPreset(1)"
            >
              1× 紧贴
            </button>
            <button
              type="button"
              class="preset-chip"
              :class="{ active: candidateMultiplier === 3 }"
              @click="applyMultiplierPreset(3)"
            >
              3× 默认
            </button>
            <button
              type="button"
              class="preset-chip"
              :class="{ active: candidateMultiplier === 5 }"
              @click="applyMultiplierPreset(5)"
            >
              5× 放宽
            </button>
            <button
              type="button"
              class="preset-chip"
              :class="{ active: candidateMultiplier === 8 }"
              @click="applyMultiplierPreset(8)"
            >
              8× 大池
            </button>
          </div>
          <p class="tuning-hint">
            决定语义与关键词两路初筛各多捞几倍候选再合并；平时保持默认 3× 即可，怀疑某题“差一点没进候选池”时可调大排查。
          </p>
        </div>

        <div class="tuning-field" :class="{ 'tuning-field-disabled': !rerankerCapability.available }">
          <div class="tuning-label-row">
            <span class="tuning-label">本地精排模型（Cross-Encoder）</span>
            <span
              class="tuning-value mono"
              :class="{ 'tuning-value-muted': !rerankerCapability.available }"
            >
              {{
                !rerankerCapability.available
                  ? '环境不可用'
                  : rerankerEnabled
                    ? rerankerCapability.warmed_up
                      ? '开启 · 内存已就绪'
                      : '开启 · 首次将预热'
                    : '关闭（默认）'
              }}
            </span>
          </div>

          <div
            class="rerank-toggle-group"
            role="radiogroup"
            aria-label="是否开启本地精排模型"
            :title="!rerankerCapability.available ? (rerankerCapability.reason || '当前环境缺少精排依赖，无法开启') : ''"
          >
            <button
              type="button"
              role="radio"
              class="rerank-option"
              :aria-checked="!rerankerEnabled"
              :class="{ active: !rerankerEnabled }"
              @click="setRerankerEnabled(false)"
            >
              关闭（秒跑初筛）
            </button>
            <button
              type="button"
              role="radio"
              class="rerank-option"
              :aria-checked="rerankerEnabled"
              :class="{ active: rerankerEnabled, disabled: !rerankerCapability.available }"
              :disabled="!rerankerCapability.available"
              :title="!rerankerCapability.available ? (rerankerCapability.reason || '当前环境缺少精排依赖，无法开启') : `使用本机 ${rerankerCapability.model} 对候选片段重新打分排序`"
              @click="setRerankerEnabled(true)"
            >
              开启本地精排
            </button>
          </div>

          <div class="rerank-meta-row">
            <span v-if="!rerankerCapability.available" class="rerank-unavail-note">
              {{ rerankerCapability.reason || '当前环境未安装本地精排依赖，无法开启' }}
            </span>
            <template v-else>
              <span class="badge mono">{{ rerankerShortModel }}</span>
              <span v-if="rerankerCapability.warmed_up" class="badge badge-success">
                内存已驻留 · 免重复加载
              </span>
              <span v-else-if="rerankerCapability.cached_locally" class="badge">
                已离线缓存 · 首次预热约 1~3 秒
              </span>
            </template>
          </div>

          <p class="tuning-hint">
            开启后会把初筛靠前的候选片段逐条送入本地交叉编码模型细读重排，通常能把正确答案顶得更靠前，但纯 CPU 耗时也会明显增加，适合 A/B 对比“准度 vs 延迟”。
          </p>
        </div>

        <div class="tuning-field tuning-field-wide">
          <div class="tuning-label-row">
            <span class="tuning-label">检索编排模式（单跳 vs Agentic 多跳）</span>
            <span class="tuning-value mono">
              {{
                evalRetrievalMode === 'agentic'
                  ? `Agentic 多跳 · 最多 ${evalAgenticMaxSteps} 步`
                  : '标准单跳（默认）'
              }}
            </span>
          </div>

          <div class="agentic-control-row">
            <div
              class="rerank-toggle-group"
              role="radiogroup"
              aria-label="选择检索编排模式"
            >
              <button
                type="button"
                role="radio"
                class="rerank-option"
                :aria-checked="evalRetrievalMode === 'standard'"
                :class="{ active: evalRetrievalMode === 'standard' }"
                @click="evalRetrievalMode = 'standard'"
              >
                标准单跳（极速基线）
              </button>
              <button
                type="button"
                role="radio"
                class="rerank-option"
                :aria-checked="evalRetrievalMode === 'agentic'"
                :class="{ active: evalRetrievalMode === 'agentic' }"
                @click="evalRetrievalMode = 'agentic'"
              >
                Agentic 多跳（子查询拆解 + 扩窗）
              </button>
            </div>

            <div v-if="evalRetrievalMode === 'agentic'" class="preset-chips">
              <button
                v-for="stepCap in [2, 3, 4]"
                :key="stepCap"
                type="button"
                class="preset-chip"
                :class="{ active: evalAgenticMaxSteps === stepCap }"
                @click="evalAgenticMaxSteps = stepCap"
              >
                {{ stepCap }} 步{{ stepCap === 3 ? '（推荐）' : '' }}
              </button>
            </div>
          </div>

          <p class="tuning-hint">
            针对跨文档对比与长跨页复合问题（如 cn_multihop_benchmark.jsonl），Agentic 多跳会拆分子查询并行检索并自动扩充相邻分块上下文，可在多轮权衡图中直观对比「来源覆盖 / 证据召回 vs 耗时」甜点前沿。
          </p>
        </div>
      </div>
    </section>

    <!-- 历史跑分与 A/B 对比栏 -->
    <section v-if="datasetRuns.length" class="panel history-panel">
      <div class="history-top">
        <div class="history-runs">
          <span class="history-caption">近期跑分 ({{ datasetRuns.length }})</span>
          <button
            v-for="run in datasetRuns.slice(0, 6)"
            :key="run.id"
            type="button"
            class="run-chip"
            :class="{ active: !compareMode && activeRun?.id === run.id }"
            @click="selectHistoryRun(run)"
          >
            <span class="mono run-chip-num">#{{ run.runNumber }}</span>
            <span>{{ formatRunParamsShort(run.params) }}</span>
            <span v-if="run.summary.timing" class="mono run-chip-time">
              {{ formatDurationMs(run.summary.timing.eval_ms) }}
            </span>
          </button>
        </div>
        <div class="history-actions">
          <button
            class="btn btn-sm"
            :class="{ 'btn-tuned': tradeoffOpen }"
            type="button"
            :disabled="datasetRuns.length < 2"
            :title="datasetRuns.length < 2 ? '同一测试集至少跑 2 次后可查看多轮效果/耗时权衡图' : '展开多轮实验「准度 vs 耗时」散点图与速览表'"
            @click="tradeoffOpen = !tradeoffOpen"
          >
            <ScatterChart :size="13" />
            <span>{{ tradeoffOpen ? '收起权衡图' : '多轮权衡图' }}</span>
          </button>
          <button
            class="btn btn-sm"
            :class="{ 'btn-primary': compareMode }"
            type="button"
            :disabled="datasetRuns.length < 2"
            :title="datasetRuns.length < 2 ? '同一测试集至少跑 2 次后可开启 A/B 对比' : '对比任意两次跑分的指标涨跌与逐题变化'"
            @click="toggleCompareMode"
          >
            <GitCompareArrows :size="13" />
            <span>{{ compareMode ? '退出 A/B 对比' : 'A/B 跑分对比' }}</span>
          </button>
          <button
            class="btn btn-sm"
            type="button"
            :disabled="!displayedRun"
            title="导出当前评测或 A/B 对比的 Markdown 报告（同时尝试复制到剪贴板）"
            @click="exportMarkdownReport"
          >
            <Download :size="13" />
            <span>导出报告</span>
          </button>
          <button
            class="btn btn-sm btn-ghost"
            type="button"
            title="清空当前测试集的本地跑分历史"
            @click="handleClearHistory"
          >
            <Trash2 :size="13" />
          </button>
        </div>
      </div>

      <div v-if="compareMode && comparison" class="compare-bar">
        <div class="compare-selectors">
          <div class="compare-pick">
            <span class="compare-tag tag-base">基线 A</span>
            <UiSelect
              v-model="baselineRunId"
              class="compare-select"
              size="sm"
              :options="runSelectOptions"
              :menu-min-width="320"
              aria-label="选择基线跑分 A"
            />
          </div>
          <span class="compare-vs mono">vs</span>
          <div class="compare-pick">
            <span class="compare-tag tag-cand">对比 B</span>
            <UiSelect
              v-model="candidateRunId"
              class="compare-select"
              size="sm"
              :options="runSelectOptions"
              :menu-min-width="320"
              aria-label="选择对比跑分 B"
            />
          </div>
        </div>

        <div class="compare-summary">
          <span v-for="pDiff in comparison.paramDiffs" :key="pDiff" class="badge mono">
            {{ pDiff }}
          </span>
          <span v-if="!comparison.paramDiffs.length" class="badge">两次参数一致</span>
          <span
            v-if="comparison.timingDiff"
            class="badge mono"
            :class="
              comparison.timingDiff.direction === 'faster'
                ? 'badge-success'
                : comparison.timingDiff.direction === 'slower'
                  ? 'badge-warning'
                  : ''
            "
          >
            <Clock :size="11" />
            <span>{{ comparison.timingDiff.summaryText }}</span>
          </span>
          <span class="badge badge-success">变好 {{ comparison.improvedCount }} 题</span>
          <span class="badge badge-danger">退化 {{ comparison.regressedCount }} 题</span>
          <span v-if="comparison.mixedCount" class="badge badge-warning">
            互有涨跌 {{ comparison.mixedCount }} 题
          </span>
          <span class="badge">无变化 {{ comparison.unchangedCount }} 题</span>
        </div>
      </div>
    </section>

    <!-- 多轮实验「准度 vs 纯耗时」轻量 SVG 权衡视图 -->
    <EvalTradeoffChart
      v-if="tradeoffOpen && datasetRuns.length >= 2"
      :runs="datasetRuns"
      :active-run-id="activeRun?.id ?? null"
      :baseline-run-id="baselineRunId"
      :candidate-run-id="candidateRunId"
      :compare-mode="compareMode"
      @select-run="selectRunById"
    />

    <div v-if="!summary || !displayedRun" class="panel">
      <div class="empty-state">
        <BarChart3 :size="28" />
        <div class="empty-state-title">选择测试集并点击「运行离线评测」</div>
        <div class="empty-state-desc">
          离线轻量评测完全在本地运行，不消耗外部模型额度。可先按默认参数跑一次作为基线，再打开「参数试跑」调滑块跑第二次，即可一键开启 A/B 对比。
        </div>
      </div>
    </div>

    <template v-else>
      <div class="run-meta-bar">
        <div class="run-meta-left">
          <span class="run-meta-item">
            <span class="run-meta-key">{{ compareMode ? '当前展示（对比 B）' : '当前跑分' }}</span>
            <strong class="mono">#{{ displayedRun.runNumber }} · {{ displayedRun.datasetName }}</strong>
          </span>
          <span class="run-meta-sep" />
          <span class="run-meta-item">
            <span class="run-meta-key">题量构成</span>
            <span>
              共 <strong>{{ caseStats.total }}</strong> 题（可答题 {{ caseStats.answerable }} / 超纲拒答题
              {{ caseStats.unanswerable }}）
            </span>
          </span>
          <span class="run-meta-sep" />
          <span class="run-meta-item">
            <span class="run-meta-key">生效参数</span>
            <strong class="mono">{{ formatRunParamsShort(displayedRun.params) }}</strong>
          </span>
          <template v-if="displayedRun.summary.timing">
            <span class="run-meta-sep" />
            <span class="run-meta-item">
              <span class="run-meta-key">评测耗时</span>
              <strong class="mono">{{ formatDurationMs(displayedRun.summary.timing.eval_ms) }}</strong>
              <span
                v-if="displayedRun.summary.timing.warmup_ms > 5"
                class="timing-sub mono"
              >
                （另含首次预热 {{ formatDurationMs(displayedRun.summary.timing.warmup_ms) }}）
              </span>
              <span
                v-else-if="displayedRun.summary.timing.reranker_cache_hit"
                class="timing-sub"
              >
                （精排模型复用内存缓存）
              </span>
            </span>
          </template>
        </div>
        <span class="run-meta-note">所有指标均为 0% ~ 100%，数值越高表示效果越好</span>
      </div>

      <div class="eval-metric-grid">
        <article v-for="card in metricCards" :key="card.key" class="eval-metric-card">
          <div class="eval-card-head">
            <h2 class="eval-card-title">{{ card.title }}</h2>
            <span class="eval-tech-tag mono">{{ card.techTag }}</span>
          </div>

          <div class="eval-score-row">
            <span class="eval-score-main mono">{{ card.pctText }}</span>
            <span
              v-if="card.diff"
              class="diff-pill mono"
              :class="`diff-${card.diff.direction}`"
              :title="`基线 A: ${(card.diff.baseline * 100).toFixed(1)}% → 对比 B: ${(card.diff.candidate * 100).toFixed(1)}%`"
            >
              {{ card.diff.deltaPctText }}
            </span>
            <span v-else class="eval-score-raw mono">得分 {{ card.rawText }}</span>
          </div>

          <div v-if="card.diff" class="eval-diff-sub mono">
            基线 A {{ (card.diff.baseline * 100).toFixed(1) }}% → 对比 B
            {{ (card.diff.candidate * 100).toFixed(1) }}%
          </div>

          <div class="metric-bar" role="progressbar" :aria-valuenow="card.pct" aria-valuemin="0" aria-valuemax="100">
            <div class="metric-fill" :class="`tone-${card.tone}`" :style="{ width: `${card.pct}%` }" />
          </div>

          <p class="eval-card-summary">{{ card.summary }}</p>
          <p class="eval-card-hint">{{ card.hint }}</p>
        </article>
      </div>

      <!-- 明细表：单次查看 or A/B 差异查看 -->
      <section class="panel">
        <div class="panel-header eval-table-header">
          <div>
            <h2 class="panel-title">
              {{
                compareMode && comparison
                  ? `逐条 A/B 差异明细 (${filteredDiffCases.length} / ${summary.case_count})`
                  : `逐条评测明细 (${filteredSingleCases.length} / ${summary.case_count})`
              }}
            </h2>
          </div>

          <div v-if="compareMode && comparison" class="filter-pills">
            <button
              type="button"
              class="filter-pill"
              :class="{ active: diffFilter === 'all' }"
              @click="diffFilter = 'all'"
            >
              全部 ({{ summary.case_count }})
            </button>
            <button
              type="button"
              class="filter-pill"
              :class="{ active: diffFilter === 'changed' }"
              @click="diffFilter = 'changed'"
            >
              仅看有变化 ({{ comparison.improvedCount + comparison.regressedCount + comparison.mixedCount }})
            </button>
            <button
              type="button"
              class="filter-pill"
              :class="{ active: diffFilter === 'improved' }"
              @click="diffFilter = 'improved'"
            >
              变好 ({{ comparison.improvedCount }})
            </button>
            <button
              type="button"
              class="filter-pill"
              :class="{ active: diffFilter === 'regressed' }"
              @click="diffFilter = 'regressed'"
            >
              退化 ({{ comparison.regressedCount }})
            </button>
          </div>

          <div v-else class="filter-pills">
            <button
              type="button"
              class="filter-pill"
              :class="{ active: singleFilter === 'all' }"
              @click="singleFilter = 'all'"
            >
              全部题目 ({{ caseStats.total }})
            </button>
            <button
              type="button"
              class="filter-pill"
              :class="{ active: singleFilter === 'issues' }"
              @click="singleFilter = 'issues'"
            >
              仅看未命中 / 偏差 ({{ caseStats.issues }})
            </button>
          </div>
        </div>

        <div class="table-wrap">
          <table v-if="compareMode && comparison" class="data-table">
            <thead>
              <tr>
                <th>#</th>
                <th>测试问题</th>
                <th class="nowrap-cell">对比结论</th>
                <th>具体变化（A → B）</th>
                <th class="nowrap-cell">B 期望 / 实际</th>
                <th class="nowrap-cell">B 页码命中</th>
                <th class="nowrap-cell">B 拒答一致</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in filteredDiffCases" :key="row.index">
                <td class="mono">{{ row.index }}</td>
                <td class="query-cell">
                  <div>{{ row.query }}</div>
                  <div v-if="row.candidate.no_answer_reason" class="reason-sub mono">
                    B 拒答原因：{{ row.candidate.no_answer_reason }}
                  </div>
                </td>
                <td>
                  <span class="badge" :class="diffStatusBadge(row.status)">
                    {{ diffStatusLabel(row.status) }}
                  </span>
                </td>
                <td>
                  <div v-if="row.changes.length" class="change-tags">
                    <span v-for="chg in row.changes" :key="chg" class="change-chip">
                      {{ chg }}
                    </span>
                  </div>
                  <span v-else class="muted-dash">—</span>
                </td>
                <td class="mono nowrap-cell">
                  {{ row.candidate.expected_answerable ? '可答' : '拒答' }} /
                  {{ (row.candidate.answered ?? row.candidate.actual_answerable) ? '可答' : '拒答' }}
                </td>
                <td class="mono nowrap-cell">{{ fmtPct(row.candidate.page_hit) }}</td>
                <td class="nowrap-cell">
                  <span
                    class="badge"
                    :class="row.candidate.no_answer_correct >= 1 ? 'badge-success' : 'badge-danger'"
                  >
                    <CheckCircle2 v-if="row.candidate.no_answer_correct >= 1" :size="12" />
                    <XCircle v-else :size="12" />
                    <span>{{ row.candidate.no_answer_correct >= 1 ? '一致' : '偏差' }}</span>
                  </span>
                </td>
              </tr>
              <tr v-if="!filteredDiffCases.length">
                <td colspan="7" class="empty-row">当前筛选条件下没有对应的差异题目。</td>
              </tr>
            </tbody>
          </table>

          <table v-else class="data-table">
            <thead>
              <tr>
                <th>#</th>
                <th>测试问题</th>
                <th title="标准答案应作答还是应拒答，以及系统实际作答还是拒答">期望 / 实际</th>
                <th title="前 K 条里是否至少命中 1 条目标来源或分块">资料命中 (Hit)</th>
                <th title="首条正确结果的排名倒数：第 1 名为 1.000，第 2 名为 0.500">排序分 (MRR)</th>
                <th title="本题所需目标参考文档找齐的比例">文档找全</th>
                <th title="是否命中答案所在的 PDF 物理页码">页码命中</th>
                <th title="可答 / 拒答的最终判断与标准答案是否一致">拒答一致</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="{ item, index } in filteredSingleCases" :key="index">
                <td class="mono">{{ index }}</td>
                <td class="query-cell">
                  <div>{{ item.query }}</div>
                  <div v-if="item.no_answer_reason" class="reason-sub mono">
                    拒答原因：{{ item.no_answer_reason }}
                  </div>
                </td>
                <td class="mono nowrap-cell">
                  {{ item.expected_answerable ? '可答' : '拒答' }} /
                  {{ (item.answered ?? item.actual_answerable) ? '可答' : '拒答' }}
                </td>
                <td class="mono">{{ fmtPct(item.hit) }}</td>
                <td class="mono">{{ item.mrr.toFixed(3) }}</td>
                <td class="mono">{{ fmtPct(item.source_coverage) }}</td>
                <td class="mono">{{ fmtPct(item.page_hit) }}</td>
                <td>
                  <span
                    class="badge"
                    :class="item.no_answer_correct >= 1 ? 'badge-success' : 'badge-danger'"
                  >
                    <CheckCircle2 v-if="item.no_answer_correct >= 1" :size="12" />
                    <XCircle v-else :size="12" />
                    <span>{{ item.no_answer_correct >= 1 ? '一致' : '偏差' }}</span>
                  </span>
                </td>
              </tr>
              <tr v-if="!filteredSingleCases.length">
                <td colspan="8" class="empty-row">当前筛选条件下没有未命中或偏差的题目。</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.eval-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.eval-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.dataset-select {
  width: 320px;
}

.topk-select {
  width: 96px;
}

.btn-tuned {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent);
}

.tuned-dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: var(--accent);
}

/* 参数试跑抽屉 */
.tuning-panel {
  overflow: hidden;
}

.tuning-head {
  padding: 10px 16px;
}

.tuning-title-wrap {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.tuning-grid {
  padding: 14px 16px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px 22px;
}

.tuning-field {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tuning-field-wide {
  grid-column: 1 / -1;
  padding-top: 12px;
  border-top: 1px dashed var(--border-subtle);
}

.agentic-control-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.agentic-control-row .rerank-toggle-group {
  flex: 1 1 340px;
}

.tuning-field-disabled {
  opacity: 0.78;
}

.tuning-value-muted {
  color: var(--text-muted);
}

.rerank-toggle-group {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  padding: 3px;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  border: 1px solid var(--border-subtle);
}

.rerank-option {
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
  border-radius: calc(var(--radius-sm) - 2px);
  padding: 5px 10px;
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 0.14s ease, color 0.14s ease, border-color 0.14s ease;
}

.rerank-option:hover:not(:disabled) {
  color: var(--text-primary);
}

.rerank-option.active {
  background: var(--bg-surface);
  color: var(--text-primary);
  border-color: var(--border-strong);
  font-weight: 600;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.05);
}

.rerank-option:disabled,
.rerank-option.disabled {
  opacity: 0.48;
  cursor: not-allowed;
  color: var(--text-muted);
  background: transparent;
}

.rerank-meta-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  min-height: 22px;
}

.rerank-unavail-note {
  font-size: 11.5px;
  color: var(--text-muted);
}

.run-chip-time {
  color: var(--text-muted);
  font-size: 11px;
  padding-left: 4px;
  border-left: 1px solid var(--border-subtle);
}

.timing-sub {
  font-size: 11.5px;
  color: var(--text-muted);
}

.tuning-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 13px;
}

.tuning-label {
  font-weight: 600;
  color: var(--text-primary);
}

.tuning-value {
  font-size: 12px;
  color: var(--accent);
  font-weight: 600;
}

.range-slider {
  width: 100%;
  accent-color: var(--accent);
  cursor: pointer;
}

.preset-chips {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.preset-chip {
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  border-radius: 999px;
  padding: 2px 9px;
  font-family: inherit;
  font-size: 11.5px;
  cursor: pointer;
  transition: border-color 0.14s ease, color 0.14s ease, background-color 0.14s ease;
}

.preset-chip:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.preset-chip.active {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.tuning-hint {
  margin: 0;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--text-muted);
}

/* 历史跑分与 A/B 对比栏 */
.history-panel {
  padding: 11px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.history-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.history-runs {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  min-width: 0;
}

.history-caption {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-muted);
  margin-right: 2px;
}

.run-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  border-radius: 999px;
  padding: 3px 10px;
  font-family: inherit;
  font-size: 11.5px;
  cursor: pointer;
  transition: border-color 0.14s ease, background-color 0.14s ease, color 0.14s ease;
}

.run-chip:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.run-chip.active {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.run-chip-num {
  font-weight: 700;
}

.history-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.compare-bar {
  padding-top: 10px;
  border-top: 1px dashed var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.compare-selectors {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.compare-pick {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}

.compare-tag {
  font-size: 11.5px;
  font-weight: 650;
  padding: 2px 7px;
  border-radius: 5px;
  white-space: nowrap;
}

.tag-base {
  background: var(--bg-subtle);
  color: var(--text-secondary);
  border: 1px solid var(--border-strong);
}

.tag-cand {
  background: var(--accent-soft);
  color: var(--accent);
  border: 1px solid var(--accent-border);
}

.compare-select {
  width: 332px;
}

.compare-vs {
  font-size: 12px;
  color: var(--text-muted);
  font-weight: 600;
}

.compare-summary {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

/* 本次跑分元信息栏 */
.run-meta-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  font-size: 12.5px;
  color: var(--text-secondary);
}

.run-meta-left {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.run-meta-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.run-meta-key {
  color: var(--text-muted);
}

.run-meta-sep {
  width: 1px;
  height: 12px;
  background: var(--border-subtle);
}

.run-meta-note {
  font-size: 12px;
  color: var(--text-muted);
}

/* 6 宫格核心指标卡片 */
.eval-metric-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.eval-metric-card {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  gap: 9px;
  min-width: 0;
  transition: border-color 0.15s ease;
}

.eval-metric-card:hover {
  border-color: var(--border-strong);
}

.eval-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.eval-card-title {
  margin: 0;
  font-size: 14px;
  font-weight: 650;
  color: var(--text-primary);
  line-height: 1.3;
}

.eval-tech-tag {
  flex-shrink: 0;
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 999px;
  background: var(--bg-subtle);
  color: var(--text-muted);
  border: 1px solid var(--border-subtle);
}

.eval-score-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.eval-score-main {
  font-size: 26px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--text-primary);
  line-height: 1.1;
}

.eval-score-raw {
  font-size: 12px;
  color: var(--text-muted);
}

.diff-pill {
  font-size: 12px;
  font-weight: 650;
  padding: 2px 8px;
  border-radius: 999px;
}

.diff-up {
  background: var(--success-soft);
  color: var(--success);
  border: 1px solid var(--success-border);
}

.diff-down {
  background: var(--danger-soft);
  color: var(--danger);
  border: 1px solid var(--danger-border);
}

.diff-flat {
  background: var(--bg-subtle);
  color: var(--text-muted);
  border: 1px solid var(--border-subtle);
}

.eval-diff-sub {
  font-size: 11.5px;
  color: var(--text-muted);
  margin-top: -4px;
}

.metric-bar {
  height: 6px;
  border-radius: 999px;
  background: var(--bg-subtle);
  overflow: hidden;
}

.metric-fill {
  height: 100%;
  border-radius: 999px;
  transition: width 0.25s ease;
}

.metric-fill.tone-good {
  background: var(--success);
}

.metric-fill.tone-mid {
  background: var(--accent);
}

.metric-fill.tone-low {
  background: var(--warning);
}

.eval-card-summary {
  margin: 2px 0 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--text-secondary);
}

.eval-card-hint {
  margin: auto 0 0;
  padding-top: 8px;
  border-top: 1px dashed var(--border-subtle);
  font-size: 11.5px;
  line-height: 1.55;
  color: var(--text-muted);
}

.eval-table-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.filter-pills {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.filter-pill {
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  border-radius: 999px;
  padding: 4px 11px;
  font-size: 12px;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease, border-color 0.15s ease;
}

.filter-pill:hover {
  background: var(--bg-elevated);
  color: var(--text-primary);
}

.filter-pill.active {
  background: var(--accent-soft);
  border-color: var(--accent);
  color: var(--accent);
  font-weight: 600;
}

.table-wrap {
  overflow-x: auto;
}

.query-cell {
  max-width: 360px;
}

.nowrap-cell {
  white-space: nowrap;
}

.reason-sub {
  margin-top: 2px;
  font-size: 11px;
  color: var(--text-muted);
}

.change-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.change-chip {
  font-size: 11.5px;
  padding: 2px 7px;
  border-radius: 5px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  color: var(--text-primary);
  white-space: nowrap;
}

.muted-dash {
  color: var(--text-muted);
}

.empty-row {
  text-align: center;
  color: var(--text-muted);
  padding: 20px 12px;
}

@media (max-width: 1120px) {
  .eval-metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .tuning-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 680px) {
  .eval-metric-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .compare-select {
    width: 100%;
  }
}
</style>
