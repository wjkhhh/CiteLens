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
import UiSelect, { type UiSelectOption } from '@/components/UiSelect.vue'
import { useWorkbenchStore } from '@/stores/workbench'
import type { DocumentChunkItem, DocumentSummary, TraceRecord } from '@/types/api'

const store = useWorkbenchStore()

const collectionFilter = ref('')
const collectionFilterOptions = computed<UiSelectOption<string>[]>(() => [
  { value: '', label: '全部文档分组' },
  ...store.collections.map((col) => ({ value: col, label: col })),
])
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
    await Promise.all([
      store.refreshOverview({ force: true }),
      store.refreshDocuments(undefined, { force: true }),
      loadIngestionTraces(),
    ])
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
    await Promise.all([
      store.refreshOverview({ force: true }),
      store.refreshDocuments(undefined, { force: true }),
      loadIngestionTraces(),
    ])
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
    await Promise.all([
      store.refreshOverview({ force: true }),
      store.refreshDocuments(undefined, { force: true }),
    ])
  } catch (err) {
    store.handleActionError(err, '删除文档失败')
  }
}

function parserBadge(doc: DocumentSummary): { text: string; cls: string; tip: string } {
  const parser = doc.parser_meta?.parser
  if (!parser) {
    return { text: '未记录解析方式', cls: '', tip: '该文档导入时未记录解析器元数据' }
  }
  if (parser === 'hybrid') {
    return {
      text: '混合页码映射 (Hybrid)',
      cls: 'badge-purple',
      tip: '结合结构化正文提取与 PDF 物理页码映射，兼顾排版结构与精准跳页',
    }
  }
  if (parser === 'pymupdf') {
    return {
      text: '逐页解析 (PyMuPDF)',
      cls: 'badge-accent',
      tip: '按 PDF 物理页逐页提取文本，支持精确跳页和原文定位',
    }
  }
  if (parser === 'markitdown') {
    return {
      text: '结构解析 (MarkItDown)',
      cls: 'badge-success',
      tip: '优先保留标题层级、列表和表格等 Markdown 结构',
    }
  }
  return { text: parser, cls: 'badge-success', tip: `使用 ${parser} 解析器提取正文` }
}

function storageLabel(storage: string): string {
  if (storage === 'both') return '双索引已存'
  if (storage === 'vector') return '仅向量索引'
  if (storage === 'bm25') return '仅关键词索引'
  if (storage === 'missing') return '索引缺失'
  return storage
}

function cleanChunkPreview(text: string | null): string {
  if (!text) return '（缺失文本）'
  return text.replace(/<!--\s*page:\s*\d+\s*-->\s*/gi, '').trim()
}

function formatTraceTime(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleString('zh-CN', { hour12: false })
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
        <UiSelect
          v-model="collectionFilter"
          class="col-filter"
          :options="collectionFilterOptions"
          :menu-min-width="200"
          align="right"
          aria-label="按文档分组筛选"
        />
        <button
          class="btn"
          type="button"
          @click="Promise.all([store.refreshDocuments(undefined, { force: true }), loadIngestionTraces()])"
        >
          <RefreshCw :size="14" />
          <span>刷新</span>
        </button>
      </div>
    </div>

    <!-- 上传与导入面板 -->
    <section class="panel upload-panel">
      <div class="panel-header">
        <h2 class="panel-title">
          <UploadCloud :size="15" />
          <span>上传 PDF 并自动建立索引</span>
        </h2>
        <div class="upload-opts">
          <label class="inline-field">
            <span>导入到分组</span>
            <input
              v-model="uploadCollection"
              class="input col-input"
              :disabled="store.demoReadonly"
              placeholder="default"
            />
          </label>
          <label class="checkbox-field" title="勾选后即使文件指纹与之前完全一致，也会强制重新解析切分并覆盖索引">
            <input v-model="forceReingest" type="checkbox" :disabled="store.demoReadonly" />
            <span>强制重新解析（忽略同内容跳过）</span>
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
            <div class="drop-title">公网只读演示模式已锁定 PDF 上传与导入</div>
            <div class="drop-sub">
              当前处于只读保护状态，写入操作已锁定；你仍可浏览下方已预置文档的分块内容、解析方式与 PDF 原文。
            </div>
          </template>
          <template v-else>
            <UploadCloud :size="24" class="accent" />
            <div class="drop-title">
              {{ uploading ? '正在上传并执行 PDF 解析、切分与双索引入库...' : '拖拽 PDF 文件到此处，或点击选择文件' }}
            </div>
            <div class="drop-sub">
              上传后会自动保存、按文件内容去重，并同步写入文档清单、向量索引和关键词索引（带中断回滚保护）。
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
              <th title="逻辑分组名称，问答和评测时可按分组缩小检索范围">所属分组</th>
              <th title="提取 PDF 正文所用的解析器、总页数及页码映射情况">PDF 解析与页码</th>
              <th title="核对切分后的分块是否完整写入语义向量索引和 BM25 关键词索引">索引对齐状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="doc in filteredDocuments" :key="doc.document_id">
              <td>
                <div class="doc-name">{{ doc.source_name }}</div>
                <div class="doc-hash mono">指纹 {{ doc.content_hash.slice(0, 10) }}</div>
              </td>
              <td>
                <span class="badge mono">{{ doc.collection }}</span>
              </td>
              <td>
                <div class="parser-tags">
                  <span class="badge" :class="parserBadge(doc).cls" :title="parserBadge(doc).tip">
                    {{ parserBadge(doc).text }}
                  </span>
                  <span v-if="doc.parser_meta?.page_count" class="badge mono">
                    {{ doc.parser_meta.page_count }} 页
                  </span>
                  <span
                    v-if="doc.parser_meta?.fallback_used"
                    class="badge badge-warning"
                    title="首选解析器提取的文本质量不足，系统已自动切换备用解析器"
                  >
                    <AlertTriangle :size="11" />自动降级解析
                  </span>
                  <span
                    v-if="doc.parser_meta?.hybrid_mapped_blocks !== undefined"
                    class="badge mono"
                    title="混合模式下成功对应回 PDF 物理页码的文本块数量"
                  >
                    已定位 {{ doc.parser_meta.hybrid_mapped_blocks }} 块
                  </span>
                </div>
              </td>
              <td>
                <div class="align-cell">
                  <span
                    class="badge"
                    :class="
                      doc.vector_record_count === doc.chunk_count &&
                      doc.bm25_record_count === doc.chunk_count
                        ? 'badge-success'
                        : 'badge-warning'
                    "
                  >
                    {{
                      doc.vector_record_count === doc.chunk_count &&
                      doc.bm25_record_count === doc.chunk_count
                        ? '双索引已对齐'
                        : '存在索引缺失'
                    }}
                  </span>
                  <div class="align-detail mono">
                    共 {{ doc.chunk_count }} 块 · 向量 {{ doc.vector_record_count }} · 关键词
                    {{ doc.bm25_record_count }}
                  </div>
                </div>
              </td>
              <td>
                <div class="row-actions">
                  <button class="btn btn-sm" type="button" @click="inspectDocument(doc)">
                    <Eye :size="13" />
                    <span>查看分块</span>
                  </button>
                  <button
                    class="btn btn-sm"
                    type="button"
                    :disabled="store.demoReadonly"
                    :title="store.demoReadonly ? '只读演示模式已锁定重建' : '重新解析并重建该文档的双索引'"
                    @click="handleRebuild(doc)"
                  >
                    <RotateCcw :size="13" />
                    <span>重建</span>
                  </button>
                  <button
                    class="btn btn-sm btn-danger"
                    type="button"
                    :disabled="store.demoReadonly"
                    :title="store.demoReadonly ? '只读演示模式已锁定删除' : '从向量、关键词、历史与清单中同步删除'"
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
            分块原文查看 {{ selectedDoc ? `· ${selectedDoc.source_name}` : '' }}
          </button>
          <button
            class="tab-btn"
            :class="{ active: activeTab === 'traces' }"
            type="button"
            @click="activeTab = 'traces'"
          >
            导入耗时记录 ({{ ingestionTraces.length }})
          </button>
        </div>
      </div>

      <div class="panel-body">
        <template v-if="activeTab === 'chunks'">
          <div v-if="!selectedDoc" class="empty-state" style="padding: 20px">
            <div class="empty-state-desc">点击上方任意文档行的「查看分块」按钮，检查切分后的文本段落、物理页码和索引落盘状态。</div>
          </div>
          <div v-else-if="loadingChunks" class="skeleton" style="height: 110px" />
          <div v-else class="chunk-grid">
            <article v-for="(chunk, idx) in chunks" :key="chunk.chunk_id" class="chunk-card">
              <div class="chunk-card-head">
                <span class="mono chunk-id" :title="chunk.chunk_id">分块 #{{ idx + 1 }}</span>
                <div class="chunk-badges">
                  <span v-if="chunk.metadata?.page" class="badge badge-accent mono">
                    第 {{ chunk.metadata.page }} 页
                  </span>
                  <span class="badge">{{ storageLabel(chunk.storage) }}</span>
                </div>
              </div>
              <p class="chunk-text">{{ cleanChunkPreview(chunk.text) }}</p>
            </article>
          </div>
        </template>

        <template v-else>
          <div v-if="loadingTraces" class="skeleton" style="height: 110px" />
          <div v-else-if="!ingestionTraces.length" class="empty-state" style="padding: 20px">
            <div class="empty-state-desc">还没有文档导入记录，上传或重建一份 PDF 后会在这里显示各阶段耗时。</div>
          </div>
          <div v-else class="trace-cards">
            <div v-for="trace in ingestionTraces.slice(0, 8)" :key="trace.trace_id" class="ing-trace">
              <div class="ing-trace-head">
                <span class="mono" :title="trace.trace_id">记录 {{ trace.trace_id.slice(0, 12) }}</span>
                <span class="muted">{{ formatTraceTime(trace.started_at) }}</span>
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
  width: 190px;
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

.align-cell {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
}

.align-detail {
  font-size: 11px;
  color: var(--text-muted);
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
