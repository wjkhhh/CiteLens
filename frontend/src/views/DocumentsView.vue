<!-- 功能：实现文档库与摄取中心，支持 PDF 拖拽上传、解析器与物理页映射状态展示、分块检视及摄取 Trace 追踪。 -->
<script setup lang="ts">
import {
  AlertTriangle,
  Eye,
  FileText,
  Lock,
  RefreshCw,
  RotateCcw,
  Trash2,
  UploadCloud,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { apiClient } from '@/api/client'
import StageWaterfall from '@/components/StageWaterfall.vue'
import { useWorkbenchStore } from '@/stores/workbench'
import type { DocumentChunkItem, DocumentSummary, TraceRecord } from '@/types/api'

const store = useWorkbenchStore()

const collectionFilter = ref('')
const uploadCollection = ref('default')
const forceReingest = ref(false)
const dragging = ref(false)
const uploading = ref(false)
const fileInputRef = ref<HTMLInputElement | null>(null)

const selectedDoc = ref<DocumentSummary | null>(null)
const chunks = ref<DocumentChunkItem[]>([])
const loadingChunks = ref(false)

const ingestionTraces = ref<TraceRecord[]>([])
const loadingTraces = ref(false)
const activeTab = ref<'chunks' | 'traces'>('chunks')

const filteredDocuments = computed(() => {
  if (!collectionFilter.value) return store.documents
  return store.documents.filter((doc) => doc.collection === collectionFilter.value)
})

async function loadIngestionTraces() {
  loadingTraces.value = true
  try {
    const resp = await apiClient.listIngestionTraces({ limit: 30 })
    ingestionTraces.value = resp.records
  } catch (err) {
    store.handleActionError(err, '加载摄取 Trace 失败')
  } finally {
    loadingTraces.value = false
  }
}

async function inspectDocument(doc: DocumentSummary) {
  selectedDoc.value = doc
  activeTab.value = 'chunks'
  loadingChunks.value = true
  try {
    const detail = await apiClient.getDocument(doc.document_id)
    chunks.value = detail.payload.chunks
  } catch (err) {
    chunks.value = []
    store.handleActionError(err, '读取文档分块失败')
  } finally {
    loadingChunks.value = false
  }
}

async function handleFiles(files: FileList | null) {
  if (!files || !files.length) return
  if (store.demoReadonly) {
    store.notify('warning', '公网只读演示模式已锁定上传', '当前环境禁止写入或摄取新文档。')
    return
  }
  const file = files[0]
  if (!file) return
  if (!file.name.toLowerCase().endsWith('.pdf')) {
    store.notify('warning', '仅支持 PDF 文件上传', `已拒绝非 PDF 文件：${file.name}`)
    return
  }
  uploading.value = true
  try {
    const result = await apiClient.uploadDocument(
      file,
      uploadCollection.value.trim() || 'default',
      true,
      forceReingest.value,
    )
    const ing = result.payload?.ingestion as Record<string, unknown> | undefined
    const skipped = Boolean((ing?.payload as Record<string, unknown> | undefined)?.skipped)
    store.notify(
      skipped ? 'info' : 'success',
      skipped ? '文件未变化，已通过 SHA256 跳过重复摄取' : 'PDF 上传并摄取完成',
      file.name,
    )
    await Promise.all([store.refreshOverview(), store.refreshDocuments(), loadIngestionTraces()])
  } catch (err) {
    store.handleActionError(err, 'PDF 上传或摄取失败')
  } finally {
    uploading.value = false
    if (fileInputRef.value) fileInputRef.value.value = ''
  }
}

function onDragOver() {
  if (!store.demoReadonly) {
    dragging.value = true
  }
}

function onDrop(event: DragEvent) {
  dragging.value = false
  void handleFiles(event.dataTransfer?.files ?? null)
}

async function handleRebuild(doc: DocumentSummary) {
  if (store.demoReadonly) {
    store.notify('warning', '公网只读演示模式', '索引重建属于写操作，当前已锁定。')
    return
  }
  try {
    const resp = await apiClient.rebuildDocument(doc.source_path, doc.collection)
    store.notify(
      resp.status === 'ok' ? 'success' : 'warning',
      resp.status === 'ok' ? '文档重建完成' : `重建状态：${resp.message}`,
      doc.source_name,
    )
    await Promise.all([store.refreshOverview(), store.refreshDocuments(), loadIngestionTraces()])
  } catch (err) {
    store.handleActionError(err, '重建文档失败')
  }
}

async function handleDelete(doc: DocumentSummary) {
  if (store.demoReadonly) {
    store.notify('warning', '公网只读演示模式', '删除文档操作当前已锁定。')
    return
  }
  const confirmed = window.confirm(
    `确认删除「${doc.source_name}」(${doc.collection}) 吗？\n将同步清除 Vector、BM25、SQLite 历史与 IndexManifest 记录。`,
  )
  if (!confirmed) return
  try {
    const resp = await apiClient.deleteDocument(doc.source_path, doc.collection, true)
    store.notify('success', `删除完成 (${resp.message})`, doc.source_name)
    if (selectedDoc.value?.document_id === doc.document_id) {
      selectedDoc.value = null
      chunks.value = []
    }
    await Promise.all([store.refreshOverview(), store.refreshDocuments()])
  } catch (err) {
    store.handleActionError(err, '删除文档失败')
  }
}

function parserBadge(doc: DocumentSummary): { text: string; cls: string } {
  const parser = doc.parser_meta?.parser
  if (!parser) return { text: 'unknown', cls: '' }
  if (parser === 'hybrid') return { text: 'hybrid', cls: 'badge-purple' }
  if (parser === 'pymupdf') return { text: 'pymupdf', cls: 'badge-accent' }
  return { text: parser, cls: 'badge-success' }
}

onMounted(() => {
  void Promise.all([store.refreshDocuments(), loadIngestionTraces()])
})
</script>

<template>
  <div class="docs-page">
    <div class="page-header">
      <div>
        <h1 class="page-title">文档管理与导入</h1>
        <p class="page-subtitle">
          上传 PDF 自动解析切分并建立索引，查看解析方式、分块原文和每次导入的阶段耗时。
        </p>
      </div>
      <div class="header-actions">
        <select v-model="collectionFilter" class="select col-filter">
          <option value="">全部 Collection</option>
          <option v-for="col in store.collections" :key="col" :value="col">
            {{ col }}
          </option>
        </select>
        <button
          class="btn"
          type="button"
          @click="Promise.all([store.refreshDocuments(), loadIngestionTraces()])"
        >
          <RefreshCw :size="14" />
          <span>刷新</span>
        </button>
      </div>
    </div>

    <!-- 上传与摄取面板 -->
    <section class="panel upload-panel">
      <div class="panel-header">
        <h2 class="panel-title">
          <UploadCloud :size="15" />
          <span>PDF 拖拽上传与自动摄取</span>
        </h2>
        <div class="upload-opts">
          <label class="inline-field">
            <span>目标集合</span>
            <input
              v-model="uploadCollection"
              class="input col-input"
              :disabled="store.demoReadonly"
              placeholder="default"
            />
          </label>
          <label class="checkbox-field">
            <input v-model="forceReingest" type="checkbox" :disabled="store.demoReadonly" />
            <span>强制重摄取（忽略 SHA256 跳过）</span>
          </label>
        </div>
      </div>

      <div class="panel-body">
        <div
          class="dropzone"
          :class="{ dragging, locked: store.demoReadonly }"
          @dragover.prevent="onDragOver"
          @dragleave="dragging = false"
          @drop.prevent="onDrop"
        >
          <template v-if="store.demoReadonly">
            <Lock :size="22" class="warn" />
            <div class="drop-title">公网只读演示模式已锁定 PDF 上传与摄取</div>
            <div class="drop-sub">
              后端开启了 AGENT_MINI_DEMO_READONLY=true，变更性写入接口返回结构化 403；你仍可浏览下方已预置文档的分块、解析状态与 PDF 原文。
            </div>
          </template>
          <template v-else>
            <UploadCloud :size="24" class="accent" />
            <div class="drop-title">
              {{ uploading ? '正在上传并执行 PDF 解析 / 切分 / 双索引入库...' : '拖拽 PDF 文件到此处，或点击选择文件' }}
            </div>
            <div class="drop-sub">
              自动保存至 data_dir/uploads/&lt;collection&gt;，执行 SHA256 去重校验、IndexManifest 登记与 WAL 事务保护。
            </div>
            <input
              ref="fileInputRef"
              type="file"
              accept="application/pdf,.pdf"
              class="sr-only"
              @change="handleFiles(($event.target as HTMLInputElement).files)"
            />
            <button
              class="btn btn-primary btn-sm"
              type="button"
              :disabled="uploading"
              @click="fileInputRef?.click()"
            >
              选择 PDF 文件
            </button>
          </template>
        </div>
      </div>
    </section>

    <!-- 文档清单表格 -->
    <section class="panel">
      <div class="panel-header">
        <h2 class="panel-title">
          <FileText :size="15" />
          <span>已索引文档清单 ({{ filteredDocuments.length }})</span>
        </h2>
      </div>

      <div v-if="!filteredDocuments.length" class="empty-state">
        <FileText :size="26" />
        <div class="empty-state-title">当前集合暂无已摄取文档</div>
        <div class="empty-state-desc">可上传本地 PDF，或运行 scripts/seed_demo_docs.py 一键初始化演示文档库。</div>
      </div>

      <div v-else class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>文档名称</th>
              <th>Collection</th>
              <th>解析器与物理页映射</th>
              <th>分块 / Vector / BM25</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="doc in filteredDocuments" :key="doc.document_id">
              <td>
                <div class="doc-name">{{ doc.source_name }}</div>
                <div class="doc-hash mono">{{ doc.document_id.slice(0, 12) }} · sha256:{{ doc.content_hash.slice(0, 8) }}</div>
              </td>
              <td>
                <span class="badge mono">{{ doc.collection }}</span>
              </td>
              <td>
                <div class="parser-tags">
                  <span class="badge mono" :class="parserBadge(doc).cls">
                    {{ parserBadge(doc).text }}
                  </span>
                  <span v-if="doc.parser_meta?.page_count" class="badge mono">
                    {{ doc.parser_meta.page_count }} 页
                  </span>
                  <span v-if="doc.parser_meta?.fallback_used" class="badge badge-warning">
                    <AlertTriangle :size="11" />fallback
                  </span>
                  <span
                    v-if="doc.parser_meta?.hybrid_mapped_blocks !== undefined"
                    class="badge mono"
                    title="Hybrid 物理页映射统计"
                  >
                    mapped {{ doc.parser_meta.hybrid_mapped_blocks }}
                  </span>
                </div>
              </td>
              <td>
                <span
                  class="badge mono"
                  :class="
                    doc.vector_record_count === doc.chunk_count &&
                    doc.bm25_record_count === doc.chunk_count
                      ? 'badge-success'
                      : 'badge-warning'
                  "
                >
                  {{ doc.chunk_count }} / V:{{ doc.vector_record_count }} / B:{{ doc.bm25_record_count }}
                </span>
              </td>
              <td>
                <div class="row-actions">
                  <button class="btn btn-sm" type="button" @click="inspectDocument(doc)">
                    <Eye :size="13" />
                    <span>分块</span>
                  </button>
                  <button
                    class="btn btn-sm"
                    type="button"
                    :disabled="store.demoReadonly"
                    :title="store.demoReadonly ? '只读演示模式已锁定重建' : '强制重建索引'"
                    @click="handleRebuild(doc)"
                  >
                    <RotateCcw :size="13" />
                  </button>
                  <button
                    class="btn btn-sm btn-danger"
                    type="button"
                    :disabled="store.demoReadonly"
                    :title="store.demoReadonly ? '只读演示模式已锁定删除' : '跨存储级联删除'"
                    @click="handleDelete(doc)"
                  >
                    <Trash2 :size="13" />
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 底部：分块检视器 / 摄取 Trace -->
    <section class="panel">
      <div class="panel-header">
        <div class="tabs">
          <button
            class="tab-btn"
            :class="{ active: activeTab === 'chunks' }"
            type="button"
            @click="activeTab = 'chunks'"
          >
            分块检视器 {{ selectedDoc ? `· ${selectedDoc.source_name}` : '' }}
          </button>
          <button
            class="tab-btn"
            :class="{ active: activeTab === 'traces' }"
            type="button"
            @click="activeTab = 'traces'"
          >
            摄取 Trace 记录 ({{ ingestionTraces.length }})
          </button>
        </div>
      </div>

      <div class="panel-body">
        <template v-if="activeTab === 'chunks'">
          <div v-if="!selectedDoc" class="empty-state" style="padding: 20px">
            <div class="empty-state-desc">点击上方任意文档行的「分块」按钮，检查其切分正文、页码/偏移 metadata 与存储归属。</div>
          </div>
          <div v-else-if="loadingChunks" class="skeleton" style="height: 110px" />
          <div v-else class="chunk-grid">
            <article v-for="chunk in chunks" :key="chunk.chunk_id" class="chunk-card">
              <div class="chunk-card-head">
                <span class="mono chunk-id">{{ chunk.chunk_id }}</span>
                <div class="chunk-badges">
                  <span v-if="chunk.metadata?.page" class="badge badge-accent mono">
                    p.{{ chunk.metadata.page }}
                  </span>
                  <span class="badge mono">{{ chunk.storage }}</span>
                </div>
              </div>
              <p class="chunk-text">{{ chunk.text ?? '(缺失文本)' }}</p>
            </article>
          </div>
        </template>

        <template v-else>
          <div v-if="loadingTraces" class="skeleton" style="height: 110px" />
          <div v-else-if="!ingestionTraces.length" class="empty-state" style="padding: 20px">
            <div class="empty-state-desc">尚未记录 logs/ingestion_trace.jsonl。</div>
          </div>
          <div v-else class="trace-cards">
            <div v-for="trace in ingestionTraces.slice(0, 8)" :key="trace.trace_id" class="ing-trace">
              <div class="ing-trace-head">
                <span class="mono">{{ trace.trace_id }}</span>
                <span class="muted">{{ trace.started_at }}</span>
              </div>
              <StageWaterfall :stages="trace.stages" />
            </div>
          </div>
        </template>
      </div>
    </section>
  </div>
</template>

<style scoped>
.docs-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.header-actions,
.upload-opts {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.col-filter {
  width: 170px;
}

.inline-field {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-secondary);
}

.col-input {
  width: 120px;
  height: 28px;
}

.checkbox-field {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-secondary);
}

.dropzone {
  border: 1.5px dashed var(--border-strong);
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  padding: 22px 18px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 7px;
  transition: border-color 0.16s ease, background 0.16s ease;
}

.dropzone.dragging {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.dropzone.locked {
  border-color: var(--warning-border);
  background: var(--warning-soft);
}

.accent {
  color: var(--accent);
}
.warn {
  color: var(--warning);
}

.drop-title {
  font-size: 13.5px;
  font-weight: 600;
}

.drop-sub {
  font-size: 12px;
  color: var(--text-muted);
  max-width: 560px;
}

.sr-only {
  display: none;
}

.table-wrap {
  overflow-x: auto;
}

.doc-name {
  font-weight: 600;
  font-size: 13px;
}

.doc-hash {
  font-size: 11px;
  color: var(--text-muted);
}

.parser-tags,
.row-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.tabs {
  display: flex;
  gap: 8px;
}

.tab-btn {
  border: none;
  background: transparent;
  padding: 5px 10px;
  border-radius: var(--radius-sm);
  font-size: 13px;
  font-weight: 600;
  color: var(--text-muted);
  cursor: pointer;
}

.tab-btn.active {
  background: var(--accent-soft);
  color: var(--accent);
}

.chunk-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(310px, 1fr));
  gap: 10px;
}

.chunk-card {
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  border-radius: var(--radius-md);
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.chunk-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.chunk-id {
  font-size: 11px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
}

.chunk-badges {
  display: flex;
  gap: 5px;
}

.chunk-text {
  margin: 0;
  font-size: 12.5px;
  color: var(--text-secondary);
  white-space: pre-wrap;
  max-height: 150px;
  overflow-y: auto;
}

.trace-cards {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.ing-trace {
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 12px 14px;
  background: var(--bg-elevated);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.ing-trace-head {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
}

.muted {
  color: var(--text-muted);
}
</style>
