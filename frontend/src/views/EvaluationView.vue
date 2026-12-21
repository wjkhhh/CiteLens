<!-- 功能：实现评测基准看板，支持选择离线测试集运行评估、展示通俗易懂的核心指标卡片与可筛选逐条明细。 -->
<script setup lang="ts">
import { BarChart3, CheckCircle2, Play, XCircle } from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { apiClient } from '@/api/client'
import UiSelect, { type UiSelectOption } from '@/components/UiSelect.vue'
import { useWorkbenchStore } from '@/stores/workbench'
import type { EvaluationCaseMetric, EvaluationDatasetItem, EvaluationSummaryPayload } from '@/types/api'

const store = useWorkbenchStore()

const datasets = ref<EvaluationDatasetItem[]>([])
const selectedPath = ref('data/golden/cn_tech_benchmark.jsonl')
const topK = ref(5)
const running = ref(false)
const summary = ref<EvaluationSummaryPayload | null>(null)
const lastRunTopK = ref(5)
const lastRunDatasetName = ref('')
const caseFilter = ref<'all' | 'issues'>('all')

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
}

function metricTone(val: number): 'good' | 'mid' | 'low' {
  if (val >= 0.8) return 'good'
  if (val >= 0.5) return 'mid'
  return 'low'
}

const metricCards = computed<MetricCardItem[]>(() => {
  const avg = summary.value?.averages
  if (!avg) return []
  const k = lastRunTopK.value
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
  ]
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
      }
    })
})

const caseStats = computed(() => {
  const cases = summary.value?.cases ?? []
  const answerable = cases.filter((c) => c.expected_answerable).length
  const unanswerable = cases.length - answerable
  const issues = cases.filter((c) => isCaseIssue(c)).length
  return { total: cases.length, answerable, unanswerable, issues }
})

function isCaseIssue(item: EvaluationCaseMetric): boolean {
  if (item.no_answer_correct < 1) return true
  if (!item.expected_answerable) return false
  if (item.hit < 1) return true
  if (typeof item.page_hit === 'number' && item.page_hit < 1) return true
  return false
}

const filteredCases = computed(() => {
  const cases = summary.value?.cases ?? []
  const indexed = cases.map((item, idx) => ({ item, index: idx + 1 }))
  if (caseFilter.value === 'issues') {
    return indexed.filter(({ item }) => isCaseIssue(item))
  }
  return indexed
})

async function loadDatasets() {
  try {
    const resp = await apiClient.listEvaluationDatasets()
    datasets.value = resp.datasets
    if (resp.datasets.length && !resp.datasets.some((d) => d.path === selectedPath.value)) {
      selectedPath.value = resp.datasets[0]!.path
    }
  } catch (err) {
    store.handleActionError(err, '加载 Golden 测试集列表失败')
  }
}

async function runEval() {
  if (!selectedPath.value.trim()) return
  running.value = true
  try {
    const resp = await apiClient.runEvaluation({
      golden_path: selectedPath.value,
      top_k: topK.value,
      quality_provider: 'none',
    })
    if (resp.status === 'ok') {
      summary.value = resp.payload
      lastRunTopK.value = topK.value
      const matched = datasets.value.find((d) => d.path === selectedPath.value)
      lastRunDatasetName.value = matched?.name || selectedPath.value
      caseFilter.value = 'all'
      store.notify('success', '离线轻量评测完成', `共评估 ${resp.payload.case_count} 条用例`)
    } else {
      store.notify('warning', `评测未执行 (${resp.message})`)
    }
  } catch (err) {
    store.handleActionError(err, '运行离线评测失败')
  } finally {
    running.value = false
  }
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
          选择本地基准测试集跑一遍离线评测，直观查看系统找得准不准、排得靠不靠前、页码对不对、超纲题会不会瞎编。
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
        <button class="btn btn-primary" type="button" :disabled="running" @click="runEval">
          <Play :size="14" />
          <span>{{ running ? '评测中...' : '运行离线评测' }}</span>
        </button>
      </div>
    </div>

    <div v-if="!summary" class="panel">
      <div class="empty-state">
        <BarChart3 :size="28" />
        <div class="empty-state-title">选择测试集并点击「运行离线评测」</div>
        <div class="empty-state-desc">
          离线轻量评测完全在本地运行，不消耗外部模型额度，会从「资料命中、排序靠前度、文档找全、PDF 页码定位、拒答稳健性、原文证据覆盖」六个维度给出清晰结果。
        </div>
      </div>
    </div>

    <template v-else>
      <div class="run-meta-bar">
        <div class="run-meta-left">
          <span class="run-meta-item">
            <span class="run-meta-key">当前测试集</span>
            <strong class="mono">{{ lastRunDatasetName }}</strong>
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
            <span class="run-meta-key">每题召回条数</span>
            <strong class="mono">Top {{ lastRunTopK }}</strong>
          </span>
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
            <span class="eval-score-raw mono">得分 {{ card.rawText }}</span>
          </div>

          <div class="metric-bar" role="progressbar" :aria-valuenow="card.pct" aria-valuemin="0" aria-valuemax="100">
            <div class="metric-fill" :class="`tone-${card.tone}`" :style="{ width: `${card.pct}%` }" />
          </div>

          <p class="eval-card-summary">{{ card.summary }}</p>
          <p class="eval-card-hint">{{ card.hint }}</p>
        </article>
      </div>

      <section class="panel">
        <div class="panel-header eval-table-header">
          <div>
            <h2 class="panel-title">逐条评测明细 ({{ filteredCases.length }} / {{ summary.case_count }})</h2>
          </div>
          <div class="filter-pills">
            <button
              type="button"
              class="filter-pill"
              :class="{ active: caseFilter === 'all' }"
              @click="caseFilter = 'all'"
            >
              全部题目 ({{ caseStats.total }})
            </button>
            <button
              type="button"
              class="filter-pill"
              :class="{ active: caseFilter === 'issues' }"
              @click="caseFilter = 'issues'"
            >
              仅看未命中 / 偏差 ({{ caseStats.issues }})
            </button>
          </div>
        </div>
        <div class="table-wrap">
          <table class="data-table">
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
              <tr v-for="{ item, index } in filteredCases" :key="index">
                <td class="mono">{{ index }}</td>
                <td class="query-cell">
                  <div>{{ item.query }}</div>
                  <div v-if="item.no_answer_reason" class="reason-sub mono">
                    拒答原因：{{ item.no_answer_reason }}
                  </div>
                </td>
                <td class="mono">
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
              <tr v-if="!filteredCases.length">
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
  gap: 16px;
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
  gap: 10px;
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
  max-width: 400px;
}

.reason-sub {
  margin-top: 2px;
  font-size: 11px;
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
}

@media (max-width: 680px) {
  .eval-metric-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
