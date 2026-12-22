<!-- 功能：实现多存储一致性对账与恢复看板，展示四类存储与写前事务日志的状态并支持修复。 -->
<script setup lang="ts">
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  FileCode2,
  HardDrive,
  Lock,
  RefreshCw,
  SearchCheck,
  ShieldCheck,
  Wrench,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { apiClient } from '@/api/client'
import { useWorkbenchStore } from '@/stores/workbench'

const store = useWorkbenchStore()

const runningAction = ref(false)
const lastReport = ref<Record<string, unknown> | null>(null)

const overview = computed(() => store.overview)

const missingVectorEntries = computed(() =>
  Object.entries(overview.value?.reconcile.missing_vector_ids ?? {}),
)
const missingBm25Entries = computed(() =>
  Object.entries(overview.value?.reconcile.missing_bm25_ids ?? {}),
)

const vectorRatio = computed(() => {
  const expected = overview.value?.expected_chunks ?? 0
  if (expected === 0) return 100
  return Math.min(100, Math.round(((overview.value?.present_vector_records ?? 0) / expected) * 100))
})

const bm25Ratio = computed(() => {
  const expected = overview.value?.expected_chunks ?? 0
  if (expected === 0) return 100
  return Math.min(100, Math.round(((overview.value?.present_bm25_records ?? 0) / expected) * 100))
})

async function runReconcile(repair: boolean) {
  if (repair) {
    if (store.demoReadonly) {
      store.notify('warning', '演示模式为只读', '当前只允许执行只读对账，不能修复索引。')
      return
    }
    const ok = window.confirm(
      '确认修复索引吗？\n系统会以文档清单为基准，重建缺失或重复的文档索引。',
    )
    if (!ok) return
  }
  runningAction.value = true
  try {
    const resp = await apiClient.reconcile(repair, repair)
    lastReport.value = resp as unknown as Record<string, unknown>
    store.notify(
      resp.status === 'ok' ? 'success' : 'warning',
      repair ? '索引修复完成' : '对账检查完成',
      resp.message,
    )
    await Promise.all([
      store.refreshOverview({ force: true }),
      store.refreshDocuments(undefined, { force: true }),
    ])
  } catch (err) {
    store.handleActionError(err, repair ? '执行修复失败' : '执行对账失败')
  } finally {
    runningAction.value = false
  }
}

async function runRecoverWal() {
  if (store.demoReadonly) {
    store.notify('warning', '演示模式为只读', '恢复挂起事务会修改数据，当前不可用。')
    return
  }
  const ok = window.confirm(
    '确认恢复挂起的写入事务吗？\n系统会清理中断写入留下的记录，并回滚到写入前的状态。',
  )
  if (!ok) return
  runningAction.value = true
  try {
    const resp = await apiClient.recoverWal(true)
    lastReport.value = resp as unknown as Record<string, unknown>
    store.notify(
      'success',
      '写前事务日志恢复完成',
      `已恢复挂起事务：${resp.payload?.recovered_count ?? 0} 条`,
    )
    await Promise.all([
      store.refreshOverview({ force: true }),
      store.refreshDocuments(undefined, { force: true }),
    ])
  } catch (err) {
    store.handleActionError(err, '执行写前事务日志恢复失败')
  } finally {
    runningAction.value = false
  }
}

onMounted(() => {
  void store.refreshOverview()
})
</script>

<template>
  <div class="consistency-page">
    <div class="page-header">
      <div>
        <h1 class="page-title">存储一致性与恢复</h1>
        <p class="page-subtitle">
          核对摄取历史、文档清单、向量索引和关键词索引是否对齐，并在发现缺失或中断写入时执行修复与恢复。
        </p>
      </div>
      <div class="action-bar">
        <button class="btn" type="button" :disabled="runningAction" @click="runReconcile(false)">
          <SearchCheck :size="14" />
          <span>只读对账</span>
        </button>
        <button
          class="btn btn-warning"
          type="button"
          :disabled="runningAction || store.demoReadonly"
          :title="store.demoReadonly ? '只读演示模式已锁定修复操作' : '按文档清单修复缺失或重复的索引'"
          @click="runReconcile(true)"
        >
          <Lock v-if="store.demoReadonly" :size="13" />
          <Wrench v-else :size="14" />
          <span>修复索引</span>
        </button>
        <button
          class="btn btn-primary"
          type="button"
          :disabled="runningAction || store.demoReadonly"
          :title="store.demoReadonly ? '只读演示模式已锁定恢复操作' : '恢复写前事务日志中未完成的事务'"
          @click="runRecoverWal"
        >
          <Lock v-if="store.demoReadonly" :size="13" />
          <RefreshCw v-else :size="14" />
          <span>恢复挂起事务</span>
        </button>
      </div>
    </div>

    <!-- 全局健康横幅 -->
    <div
      class="health-banner"
      :class="overview?.consistent && (overview?.wal.pending_count ?? 0) === 0 ? 'banner-ok' : 'banner-warn'"
    >
      <CheckCircle2
        v-if="overview?.consistent && (overview?.wal.pending_count ?? 0) === 0"
        :size="20"
      />
      <AlertTriangle v-else :size="20" />
      <div class="banner-copy">
        <div class="banner-title">
          {{
            overview?.consistent && (overview?.wal.pending_count ?? 0) === 0
              ? '四项存储完全一致，没有待恢复的写入事务'
              : '发现索引不一致或存在未完成的写入事务'
          }}
        </div>
        <div class="banner-desc">
          文档清单登记 {{ overview?.expected_chunks ?? 0 }} 个分块；向量索引已有
          {{ overview?.present_vector_records ?? 0 }} 个，关键词索引已有
          {{ overview?.present_bm25_records ?? 0 }} 个；重复文档
          {{ overview?.reconcile.duplicate_source_count ?? 0 }} 份；写前事务日志待恢复
          {{ overview?.wal.pending_count ?? 0 }} 条。
        </div>
      </div>
    </div>

    <!-- 四类存储健康卡片 -->
    <div class="store-grid">
      <article class="store-card panel">
        <div class="store-top">
          <span class="store-name"><Database :size="15" /> 导入历史记录</span>
          <span class="badge mono">SQLite</span>
        </div>
        <div class="store-metric-row">
          <span class="store-metric mono">{{ overview?.sqlite.total ?? 0 }}</span>
          <span class="store-unit">条导入记录</span>
        </div>
        <div class="store-desc">记录每份文档是否成功导入以及文件指纹，用于去重和排查失败任务。</div>
        <div class="store-sub">
          成功 {{ overview?.sqlite.by_status.success ?? 0 }} · 失败
          {{ overview?.sqlite.by_status.failed ?? 0 }} · 处理中
          {{ overview?.sqlite.by_status.processing ?? 0 }}
        </div>
      </article>

      <article class="store-card panel">
        <div class="store-top">
          <span class="store-name"><FileCode2 :size="15" /> 文档清单基准</span>
          <span class="badge mono">Manifest</span>
        </div>
        <div class="store-metric-row">
          <span class="store-metric mono">{{ overview?.expected_chunks ?? 0 }}</span>
          <span class="store-unit">个登记分块</span>
        </div>
        <div class="store-desc">登记每份文档切分出的全部片段编号，是核对另外两类索引是否漏数据的对照基准。</div>
        <div class="store-sub">已登记 {{ overview?.documents ?? 0 }} 份文档</div>
      </article>

      <article class="store-card panel">
        <div class="store-top">
          <span class="store-name"><HardDrive :size="15" /> 语义向量索引</span>
          <span class="badge mono">{{ overview?.providers.vector_store ?? '—' }}</span>
        </div>
        <div class="store-metric-row">
          <span class="store-metric mono">{{ overview?.present_vector_records ?? 0 }}</span>
          <span class="store-unit">条向量记录</span>
        </div>
        <div class="progress-bar">
          <div class="progress-fill" :style="{ width: `${vectorRatio}%` }" />
        </div>
        <div class="store-desc">保存每段文字的语义向量，让系统在提问措辞不同也能按意思找到相近片段。</div>
        <div class="store-sub mono">
          已写入 {{ overview?.present_vector_records ?? 0 }} / 预期
          {{ overview?.expected_chunks ?? 0 }} · 对齐率 {{ vectorRatio }}%
        </div>
      </article>

      <article class="store-card panel">
        <div class="store-top">
          <span class="store-name"><ShieldCheck :size="15" /> 关键词索引</span>
          <span class="badge mono">BM25 · {{ overview?.providers.sparse_store ?? '—' }}</span>
        </div>
        <div class="store-metric-row">
          <span class="store-metric mono">{{ overview?.present_bm25_records ?? 0 }}</span>
          <span class="store-unit">条词法记录</span>
        </div>
        <div class="progress-bar">
          <div class="progress-fill fill-success" :style="{ width: `${bm25Ratio}%` }" />
        </div>
        <div class="store-desc">保存分词后的关键词倒排表，让系统精准命中专有名词、编号和代码符号。</div>
        <div class="store-sub mono">
          已写入 {{ overview?.present_bm25_records ?? 0 }} / 预期
          {{ overview?.expected_chunks ?? 0 }} · 对齐率 {{ bm25Ratio }}%
        </div>
      </article>
    </div>

    <div class="detail-grid">
      <!-- 缺失分块明细 -->
      <section class="panel">
        <div class="panel-header">
          <h2 class="panel-title">缺失分块明细</h2>
        </div>
        <div class="panel-body">
          <div v-if="!missingVectorEntries.length && !missingBm25Entries.length" class="empty-state" style="padding: 20px">
            <CheckCircle2 :size="22" style="color: var(--success)" />
            <div class="empty-state-title">没有缺失记录</div>
            <div class="empty-state-desc">
              文档清单登记的所有分块都已存在于向量索引和关键词索引中。
            </div>
          </div>
          <div v-else class="drift-lists">
            <div v-if="missingVectorEntries.length" class="drift-block">
              <div class="drift-title">向量索引缺失</div>
              <div v-for="[docId, ids] in missingVectorEntries" :key="docId" class="drift-row mono">
                <span>{{ docId }}</span>
                <span class="badge badge-danger">缺失 {{ ids.length }} 个</span>
              </div>
            </div>
            <div v-if="missingBm25Entries.length" class="drift-block">
              <div class="drift-title">关键词索引缺失</div>
              <div v-for="[docId, ids] in missingBm25Entries" :key="docId" class="drift-row mono">
                <span>{{ docId }}</span>
                <span class="badge badge-warning">缺失 {{ ids.length }} 个</span>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- 写前事务日志状态 -->
      <section class="panel">
        <div class="panel-header">
          <h2 class="panel-title">
            写前事务日志 <span class="mono code-hint">WAL</span>
          </h2>
          <span
            class="badge mono"
            :class="(overview?.wal.pending_count ?? 0) === 0 ? 'badge-success' : 'badge-warning'"
          >
            待恢复 {{ overview?.wal.pending_count ?? 0 }} 条
          </span>
        </div>
        <div class="panel-body">
          <p class="panel-desc">
            每次写入索引前会先记录事务快照；如果进程中途退出，可用这里的恢复能力撤销未完成的写入。
          </p>
          <div v-if="overview?.wal.error" class="drift-row">
            <span class="badge badge-danger">读取写前事务日志失败：{{ overview.wal.error }}</span>
          </div>
          <div v-else-if="!overview?.wal.pending.length" class="empty-state" style="padding: 20px">
            <ShieldCheck :size="22" style="color: var(--success)" />
            <div class="empty-state-title">没有未完成的写入事务</div>
            <div class="empty-state-desc">日志中的事务都已提交或已恢复，当前不需要手动处理。</div>
          </div>
          <table v-else class="data-table">
            <thead>
              <tr>
                <th>事务编号</th>
                <th>文档</th>
                <th>集合</th>
                <th>新增分块</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="entry in overview.wal.pending" :key="entry.transaction_id">
                <td class="mono" :title="entry.transaction_id">
                  {{ entry.transaction_id.slice(0, 12) }}
                </td>
                <td>{{ entry.source_name }}</td>
                <td class="mono">{{ entry.collection }}</td>
                <td class="mono">{{ entry.new_ids_count }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>

    <section v-if="lastReport" class="panel">
      <div class="panel-header">
        <h2 class="panel-title">最近一次操作结果</h2>
      </div>
      <div class="panel-body">
        <pre class="code-block">{{ JSON.stringify(lastReport, null, 2) }}</pre>
      </div>
    </section>
  </div>
</template>

<style scoped>
.consistency-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.action-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.health-banner {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 14px 16px;
  border-radius: var(--radius-lg);
}

.banner-ok {
  background: var(--success-soft);
  border: 1px solid var(--success-border);
  color: var(--success);
}

.banner-warn {
  background: var(--warning-soft);
  border: 1px solid var(--warning-border);
  color: var(--warning);
}

.banner-copy {
  min-width: 0;
}

.banner-title {
  font-size: 14px;
  font-weight: 700;
}

.banner-desc {
  margin-top: 4px;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--text-primary);
}

.store-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.store-card {
  padding: 15px 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}

.store-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.store-name {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
  min-width: 0;
}

.store-metric-row {
  display: flex;
  align-items: baseline;
  gap: 5px;
}

.store-metric {
  font-size: 28px;
  font-weight: 700;
  line-height: 1.1;
}

.store-unit {
  font-size: 11.5px;
  color: var(--text-muted);
}

.store-desc {
  font-size: 12px;
  line-height: 1.55;
  color: var(--text-secondary);
}

.store-sub {
  margin-top: auto;
  padding-top: 8px;
  border-top: 1px dashed var(--border-subtle);
  font-size: 11.5px;
  color: var(--text-muted);
}

@media (max-width: 1120px) {
  .store-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .store-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.progress-bar {
  height: 6px;
  border-radius: 999px;
  background: var(--bg-subtle);
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  background: var(--accent);
  border-radius: 999px;
}

.fill-success {
  background: var(--success);
}

.detail-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
  gap: 16px;
}

.panel-desc {
  margin: 0 0 10px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-muted);
}

.code-hint {
  font-size: 10.5px;
  font-weight: 500;
  color: var(--text-muted);
}

.drift-lists {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.drift-title {
  font-size: 12.5px;
  font-weight: 600;
  margin-bottom: 6px;
}

.drift-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  margin-bottom: 5px;
  font-size: 12px;
}
</style>
