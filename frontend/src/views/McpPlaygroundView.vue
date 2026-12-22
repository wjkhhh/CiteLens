<!-- 功能：实现 MCP JSON-RPC 2.0 协议在线调试沙盒，覆盖 Tools、Resources 与 Prompts 三类原语及结果对比。 -->
<script setup lang="ts">
import { Clock, Play, Terminal } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'
import { apiClient } from '@/api/client'
import MarkdownPreview from '@/components/MarkdownPreview.vue'
import { useWorkbenchStore } from '@/stores/workbench'
import type { McpRpcEnvelope } from '@/types/api'

const store = useWorkbenchStore()

type PresetCategory = 'tools' | 'resources' | 'prompts' | 'protocol'

interface PresetTemplate {
  key: string
  category: PresetCategory
  label: string
  methodTag: string
  desc: string
  expectHint: string
  buildPayload: () => Record<string, unknown>
}

const sampleDoc = computed(() => {
  const algo = store.documents.find((d) => d.source_name.toLowerCase().includes('hello_algo'))
  return algo ?? store.documents[0] ?? null
})

const sampleDocName = computed(() => sampleDoc.value?.source_name ?? 'Hello_Algo_TS.pdf')
const sampleDocId = computed(() => sampleDoc.value?.document_id ?? '<indexed-document-id>')
const sampleChunkId = computed(
  () => sampleDoc.value?.chunk_ids?.[1] ?? sampleDoc.value?.chunk_ids?.[0] ?? '<chunk-id>',
)

const categoryTabs: Array<{ key: PresetCategory; label: string }> = [
  { key: 'tools', label: '只读工具 (Tools)' },
  { key: 'resources', label: '数据资源 (Resources)' },
  { key: 'prompts', label: '提示词模板 (Prompts)' },
  { key: 'protocol', label: '协议握手与边界' },
]

const presets: PresetTemplate[] = [
  {
    key: 'tools_list',
    category: 'tools',
    label: '查看工具清单',
    methodTag: 'tools/list',
    desc: '查询当前知识库 MCP 服务端暴露的 5 项只读工具定义和 JSON Schema 参数说明。',
    expectHint:
      '返回 query_knowledge_hub、list_collections、get_document_summary、get_chunk_context 与 get_document_pages。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 2,
      method: 'tools/list',
      params: {},
    }),
  },
  {
    key: 'list_collections',
    category: 'tools',
    label: '列出文档集合',
    methodTag: 'list_collections',
    desc: '调用只读工具 list_collections，获取所有已入库分组、文档数、分块数与文件名清单。',
    expectHint: '帮助外部 Agent 在搜索前先摸清知识库结构，再按分组或单文档精准提问。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 3,
      method: 'tools/call',
      params: {
        name: 'list_collections',
        arguments: { include_documents: true },
      },
    }),
  },
  {
    key: 'tools_call',
    category: 'tools',
    label: '单文档精准检索',
    methodTag: 'query_knowledge_hub',
    desc: '在指定文档（source 参数）内执行混合检索并带回页码与 chunk_id 引用，避免被其他文档干扰。',
    expectHint: '同时返回 Markdown 检索结果与结构化 citations（可按 source 或 document_id 过滤单文档）。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 4,
      method: 'tools/call',
      params: {
        name: 'query_knowledge_hub',
        arguments: {
          query: '开放寻址哈希表为什么不能直接删除元素？TOMBSTONE 懒删除怎么解决？',
          top_k: 3,
          source: sampleDocName.value,
        },
      },
    }),
  },
  {
    key: 'get_chunk_context',
    category: 'tools',
    label: '分块上下文展开',
    methodTag: 'get_chunk_context',
    desc: '当检索片段在公式、表格或段落中间被截断时，按 chunk_id 向前/向后展开相邻分块补全上下文。',
    expectHint: '按文档顺序返回目标分块（标记 [Target]）及前后 ±window 个相邻分块原文。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 5,
      method: 'tools/call',
      params: {
        name: 'get_chunk_context',
        arguments: {
          chunk_id: sampleChunkId.value,
          window: 1,
        },
      },
    }),
  },
  {
    key: 'get_document_pages',
    category: 'tools',
    label: '按页读取原文',
    methodTag: 'get_document_pages',
    desc: '按文件名或文档 ID 读取指定物理页码范围（单次最多 5 页）的完整索引正文。',
    expectHint: '按页码分组返回该页所有分块原文，便于外部 Agent 核对完整表格或章节。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 6,
      method: 'tools/call',
      params: {
        name: 'get_document_pages',
        arguments: {
          source: sampleDocName.value,
          start_page: 1,
          end_page: 2,
        },
      },
    }),
  },
  {
    key: 'get_document_summary',
    category: 'tools',
    label: '查看文档摘要',
    methodTag: 'get_document_summary',
    desc: '获取单份文档的页数、解析方式、分块总数以及开头摘录，快速判断文档主题。',
    expectHint: '返回文档元信息与前 2 段内容预览。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 7,
      method: 'tools/call',
      params: {
        name: 'get_document_summary',
        arguments: {
          source: sampleDocName.value,
          max_chunks: 2,
        },
      },
    }),
  },
  {
    key: 'resources_list',
    category: 'resources',
    label: '资源目录列表',
    methodTag: 'resources/list',
    desc: '列出服务端暴露的标准 MCP 只读资源 URI（包含集合总览与已入库文档）。',
    expectHint: '返回 citelens://collections 与每份已入库文档的 citelens://documents/{id} 资源条目。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 10,
      method: 'resources/list',
      params: {},
    }),
  },
  {
    key: 'resources_templates',
    category: 'resources',
    label: '资源 URI 模板',
    methodTag: 'resources/templates/list',
    desc: '查询服务端支持的参数化资源 URI 模板，方便外部客户端按文档 ID 和物理页码直接挂载原文。',
    expectHint: '返回 documents/{document_id} 与 documents/{document_id}/page/{page} 两个模板。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 11,
      method: 'resources/templates/list',
      params: {},
    }),
  },
  {
    key: 'resources_read_collections',
    category: 'resources',
    label: '读取集合资源',
    methodTag: 'resources/read',
    desc: '通过标准 URI citelens://collections 读取当前知识库所有分组与文件概览。',
    expectHint: '在右侧“阅读视图”中直接渲染返回的 Markdown 资源正文。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 12,
      method: 'resources/read',
      params: { uri: 'citelens://collections' },
    }),
  },
  {
    key: 'resources_read_page',
    category: 'resources',
    label: '按 URI 读指定页',
    methodTag: 'resources/read',
    desc: '通过 URI citelens://documents/{document_id}/page/1 直接挂载该文档第 1 页原文。',
    expectHint: '自动填入当前已入库文档 ID，返回该物理页的 Markdown 正文；无效 URI 返回标准 -32002 错误码。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 13,
      method: 'resources/read',
      params: { uri: `citelens://documents/${sampleDocId.value}/page/1` },
    }),
  },
  {
    key: 'prompts_list',
    category: 'prompts',
    label: '提示词模板列表',
    methodTag: 'prompts/list',
    desc: '查询服务端预置的 MCP Prompt 模板及参数定义，指导外部 Agent 规范调用工具与标注页码。',
    expectHint: '返回 grounded_qa_with_citations 与 compare_documents 两个工作流模板。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 20,
      method: 'prompts/list',
      params: {},
    }),
  },
  {
    key: 'prompts_get_qa',
    category: 'prompts',
    label: '引用溯源问答模板',
    methodTag: 'prompts/get',
    desc: '获取“严格基于原文与页码引用回答”的 Prompt 消息，引导外部大模型先搜再答、截断就展开上下文。',
    expectHint: '返回标准 MCP messages 数组，在“阅读视图”中可直接预览渲染后的提示词文本。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 21,
      method: 'prompts/get',
      params: {
        name: 'grounded_qa_with_citations',
        arguments: {
          question: '开放寻址哈希表为什么需要懒删除？',
          collection: 'cn-tech-docs',
        },
      },
    }),
  },
  {
    key: 'prompts_get_compare',
    category: 'prompts',
    label: '跨文档对比模板',
    methodTag: 'prompts/get',
    desc: '获取双文档对比 Prompt，引导外部 Agent 分别按 source 过滤检索两份资料并输出带页码的对比表。',
    expectHint: '返回可直接喂给外部 Agent 的多步骤对比工作流提示词。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 22,
      method: 'prompts/get',
      params: {
        name: 'compare_documents',
        arguments: {
          topic: '检索增强或核心架构设计',
          doc_a: sampleDocName.value,
          doc_b: 'REPLUG_2023.pdf',
        },
      },
    }),
  },
  {
    key: 'initialize',
    category: 'protocol',
    label: '协议握手',
    methodTag: 'initialize',
    desc: '客户端首次连接 MCP 服务端时的握手请求，确认协议版本及 tools / resources / prompts 能力声明。',
    expectHint: '返回 capabilities: { tools, resources, prompts } 与服务端版本信息。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 1,
      method: 'initialize',
      params: { protocolVersion: '2025-06-18' },
    }),
  },
  {
    key: 'invalid_method',
    category: 'protocol',
    label: '无效方法边界',
    methodTag: '-32601',
    desc: '故意发送不存在的方法名，验证服务端能否按 JSON-RPC 2.0 规范返回标准错误码而不是崩溃。',
    expectHint: '返回包含 code: -32601 (Method not found) 的标准 error 响应对象。',
    buildPayload: () => ({
      jsonrpc: '2.0',
      id: 99,
      method: 'tools/nonexistent',
      params: {},
    }),
  },
]

const activeCategory = ref<PresetCategory>('tools')
const activePreset = ref<string>('tools_call')
const visiblePresets = computed(() =>
  presets.filter((preset) => preset.category === activeCategory.value),
)
const activePresetInfo = computed(
  () => presets.find((p) => p.key === activePreset.value) ?? presets[0]!,
)
const requestJson = ref<string>(JSON.stringify(activePresetInfo.value.buildPayload(), null, 2))
const running = ref(false)
const parseError = ref<string | null>(null)
const rpcResult = ref<McpRpcEnvelope | null>(null)
const responseTab = ref<'markdown' | 'structured' | 'raw'>('markdown')

watch(sampleDoc, () => {
  if (!rpcResult.value && requestJson.value.includes('<')) {
    requestJson.value = JSON.stringify(activePresetInfo.value.buildPayload(), null, 2)
  }
})

const markdownContent = computed(() => {
  const result = rpcResult.value?.response?.result as Record<string, unknown> | undefined
  if (!result) return null

  // 1. tools/call -> result.content[]
  const content = result.content as Array<Record<string, unknown>> | undefined
  const firstText = content?.find((item) => item.type === 'text' && typeof item.text === 'string')
  if (typeof firstText?.text === 'string') return firstText.text

  // 2. resources/read -> result.contents[]
  const contents = result.contents as Array<Record<string, unknown>> | undefined
  const firstResource = contents?.find((item) => typeof item.text === 'string')
  if (typeof firstResource?.text === 'string') return firstResource.text

  // 3. prompts/get -> result.messages[]
  const messages = result.messages as Array<Record<string, unknown>> | undefined
  if (Array.isArray(messages) && messages.length > 0) {
    const rendered = messages
      .map((msg) => {
        const role = typeof msg.role === 'string' ? msg.role : 'user'
        const body = msg.content as Record<string, unknown> | undefined
        const text = typeof body?.text === 'string' ? body.text : ''
        return text ? `**Role: \`${role}\`**\n\n${text}` : ''
      })
      .filter(Boolean)
      .join('\n\n---\n\n')
    if (rendered) return rendered
  }

  return null
})

const structuredContent = computed(() => {
  const result = rpcResult.value?.response?.result as Record<string, unknown> | undefined
  if (!result) return null
  if (result.structuredContent !== undefined) return result.structuredContent
  if (result.tools !== undefined) return result.tools
  if (result.resources !== undefined) return result.resources
  if (result.resourceTemplates !== undefined) return result.resourceTemplates
  if (result.prompts !== undefined) return result.prompts
  if (result.messages !== undefined) return result.messages
  return null
})

function selectCategory(category: PresetCategory) {
  activeCategory.value = category
  const first = presets.find((p) => p.category === category)
  if (first) {
    applyPreset(first)
  }
}

function applyPreset(preset: PresetTemplate) {
  activeCategory.value = preset.category
  activePreset.value = preset.key
  parseError.value = null
  requestJson.value = JSON.stringify(preset.buildPayload(), null, 2)
}

async function sendRpc() {
  parseError.value = null
  let parsed: unknown
  try {
    parsed = JSON.parse(requestJson.value)
  } catch (err) {
    parseError.value = `JSON 格式错误：${err instanceof Error ? err.message : String(err)}`
    return
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    parseError.value = 'JSON-RPC 报文顶层必须为 JSON Object。'
    return
  }
  running.value = true
  try {
    rpcResult.value = await apiClient.invokeMcpRpc(parsed as Record<string, unknown>)
    if (markdownContent.value) {
      responseTab.value = 'markdown'
    } else if (structuredContent.value) {
      responseTab.value = 'structured'
    } else {
      responseTab.value = 'raw'
    }
  } catch (err) {
    store.handleActionError(err, 'MCP RPC 调用失败')
  } finally {
    running.value = false
  }
}
</script>

<template>
  <div class="mcp-page">
    <div class="page-header">
      <div>
        <h1 class="page-title">工具协议调试 (MCP)</h1>
        <p class="page-subtitle">
          在线发送标准 JSON-RPC 2.0 报文调试 5 项只读工具、Resources 与 Prompts 三大 MCP 协议能力。
        </p>
      </div>
      <div class="category-tabs" role="tablist" aria-label="MCP 能力分类">
        <button
          v-for="tab in categoryTabs"
          :key="tab.key"
          type="button"
          role="tab"
          class="cat-tab"
          :class="{ active: activeCategory === tab.key }"
          :aria-selected="activeCategory === tab.key"
          @click="selectCategory(tab.key)"
        >
          {{ tab.label }}
        </button>
      </div>
    </div>

    <div class="preset-bar">
      <button
        v-for="preset in visiblePresets"
        :key="preset.key"
        type="button"
        class="btn btn-sm preset-btn"
        :class="{ 'btn-primary': activePreset === preset.key }"
        :title="preset.desc"
        @click="applyPreset(preset)"
      >
        <span>{{ preset.label }}</span>
        <span class="preset-method mono">{{ preset.methodTag }}</span>
      </button>
    </div>

    <div class="preset-guide">
      <div class="preset-guide-main">
        <strong>当前示例 · {{ activePresetInfo.label }}</strong>
        <span>{{ activePresetInfo.desc }}</span>
      </div>
      <div class="preset-guide-expect">预期结果：{{ activePresetInfo.expectHint }}</div>
    </div>

    <div class="rpc-grid">
      <!-- 左侧：请求报文编辑器 -->
      <section class="panel rpc-pane">
        <div class="panel-header">
          <h2 class="panel-title">
            <Terminal :size="15" />
            <span>请求报文 (JSON-RPC 2.0)</span>
          </h2>
          <button class="btn btn-primary btn-sm" type="button" :disabled="running" @click="sendRpc">
            <Play :size="13" />
            <span>{{ running ? '执行中...' : '发送调试请求' }}</span>
          </button>
        </div>

        <div class="panel-body editor-body">
          <textarea
            v-model="requestJson"
            class="textarea mono rpc-editor"
            spellcheck="false"
            rows="18"
          />
          <div v-if="parseError" class="err-box">{{ parseError }}</div>
        </div>
      </section>

      <!-- 右侧：响应解析与 Markdown / Structured 视图 -->
      <section class="panel rpc-pane">
        <div class="panel-header">
          <div class="resp-tabs">
            <button
              class="tab-btn"
              :class="{ active: responseTab === 'markdown' }"
              type="button"
              title="展示工具、资源或提示词返回给大模型直接阅读的 Markdown 正文"
              @click="responseTab = 'markdown'"
            >
              阅读视图 (Markdown)
            </button>
            <button
              class="tab-btn"
              :class="{ active: responseTab === 'structured' }"
              type="button"
              title="展示返回给前端或宿主程序直接消费的结构化 JSON 字段"
              @click="responseTab = 'structured'"
            >
              结构化数据
            </button>
            <button
              class="tab-btn"
              :class="{ active: responseTab === 'raw' }"
              type="button"
              title="展示完整的 JSON-RPC 2.0 原始返回报文"
              @click="responseTab = 'raw'"
            >
              完整响应报文
            </button>
          </div>
          <span v-if="rpcResult" class="badge badge-accent mono" title="服务端处理该次 MCP 请求的耗时">
            <Clock :size="12" />{{ rpcResult.elapsed_ms.toFixed(2) }} ms
          </span>
        </div>

        <div class="panel-body resp-body">
          <div v-if="!rpcResult" class="empty-state">
            <Terminal :size="26" />
            <div class="empty-state-title">点击左侧「发送调试请求」查看响应</div>
            <div class="empty-state-desc">
              可按上方分类切换 Tools、Resources、Prompts 与协议边界示例，验证外部 Agent 的完整调用链路。
            </div>
          </div>

          <template v-else>
            <div v-if="responseTab === 'markdown'">
              <MarkdownPreview v-if="markdownContent" :content="markdownContent" />
              <div v-else class="empty-state" style="padding: 20px">
                <div class="empty-state-desc">
                  这次接口返回不包含文本正文，请切换到「结构化数据」或「完整响应报文」查看结果。
                </div>
              </div>
            </div>

            <pre v-else-if="responseTab === 'structured'" class="code-block">{{
              structuredContent
                ? JSON.stringify(structuredContent, null, 2)
                : '// 当前方法未返回结构化数据，请切换到「完整响应报文」查看'
            }}</pre>

            <pre v-else class="code-block">{{ JSON.stringify(rpcResult.response, null, 2) }}</pre>

            <div v-if="rpcResult.stderr_logs.length" class="stderr-box">
              <div class="stderr-title">服务端诊断日志 (stderr)：</div>
              <pre class="code-block">{{ rpcResult.stderr_logs.join('\n') }}</pre>
            </div>
          </template>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.mcp-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.category-tabs {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 4px;
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
}

.cat-tab {
  border: none;
  background: transparent;
  padding: 5px 11px;
  border-radius: var(--radius-sm);
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-secondary);
  cursor: pointer;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.cat-tab:hover {
  color: var(--text-primary);
}

.cat-tab.active {
  background: var(--accent-soft);
  color: var(--accent);
}

.preset-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.preset-btn {
  gap: 6px;
}

.preset-method {
  font-size: 11px;
  opacity: 0.72;
}

.preset-guide {
  padding: 11px 14px;
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.preset-guide-main {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12.5px;
  color: var(--text-primary);
}

.preset-guide-main span {
  color: var(--text-secondary);
}

.preset-guide-expect {
  font-size: 12px;
  color: var(--text-muted);
}

.rpc-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 16px;
  align-items: stretch;
}

.rpc-pane {
  display: flex;
  flex-direction: column;
  min-height: 490px;
  min-width: 0;
  overflow: hidden;
}

.editor-body,
.resp-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.rpc-editor {
  flex: 1;
  min-height: 390px;
  font-size: 12.5px;
  background: var(--bg-code);
}

.err-box {
  padding: 8px 11px;
  border-radius: var(--radius-sm);
  background: var(--danger-soft);
  border: 1px solid var(--danger-border);
  color: var(--danger);
  font-size: 12px;
}

.resp-tabs {
  display: flex;
  gap: 6px;
}

.tab-btn {
  border: none;
  background: transparent;
  padding: 5px 9px;
  border-radius: var(--radius-sm);
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-muted);
  cursor: pointer;
}

.tab-btn.active {
  background: var(--accent-soft);
  color: var(--accent);
}

.stderr-box {
  margin-top: 8px;
}

.stderr-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--warning);
  margin-bottom: 5px;
}

@media (max-width: 1024px) {
  .rpc-grid {
    grid-template-columns: 1fr;
  }
}
</style>
