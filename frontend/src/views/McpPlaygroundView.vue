<!-- 功能：实现 MCP JSON-RPC 2.0 协议在线调试沙盒，支持预设模板、Markdown 预览与结构化结果对比。 -->
<script setup lang="ts">
import { Clock, Play, Terminal } from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { apiClient } from '@/api/client'
import MarkdownPreview from '@/components/MarkdownPreview.vue'
import { useWorkbenchStore } from '@/stores/workbench'
import type { McpRpcEnvelope } from '@/types/api'

const store = useWorkbenchStore()

interface PresetTemplate {
  key: string
  label: string
  methodTag: string
  desc: string
  expectHint: string
  payload: Record<string, unknown>
}

const presets: PresetTemplate[] = [
  {
    key: 'initialize',
    label: '1. 协议握手',
    methodTag: 'initialize',
    desc: '客户端首次连接 MCP 服务端时的握手请求，用来确认协议版本与服务端开放的能力清单。',
    expectHint: '返回服务端名称、协议版本以及是否支持 tools 能力（请在“完整响应报文”查看）。',
    payload: {
      jsonrpc: '2.0',
      id: 1,
      method: 'initialize',
      params: { protocolVersion: '2025-06-18' },
    },
  },
  {
    key: 'tools_list',
    label: '2. 查看可用工具',
    methodTag: 'tools/list',
    desc: '查询当前知识库服务向外暴露了哪些工具、每个工具的功能说明和参数格式（JSON Schema）。',
    expectHint: '返回 query_knowledge_hub、list_collections 与 get_document_summary 三项只读工具定义。',
    payload: {
      jsonrpc: '2.0',
      id: 2,
      method: 'tools/list',
      params: {},
    },
  },
  {
    key: 'list_collections',
    label: '3. 列出文档集合',
    methodTag: 'list_collections',
    desc: '调用只读工具 list_collections，获取当前已入库的全部文档分组、文档数、分块数与文件名清单。',
    expectHint: '帮助 AI 客户端在检索前先摸清有哪些 collection，再按分组精准提问。',
    payload: {
      jsonrpc: '2.0',
      id: 3,
      method: 'tools/call',
      params: {
        name: 'list_collections',
        arguments: {
          include_documents: true,
        },
      },
    },
  },
  {
    key: 'get_document_summary',
    label: '4. 查看文档摘要',
    methodTag: 'get_document_summary',
    desc: '按文件名或文档 ID 调用 get_document_summary，返回文档页数、解析器、分块数与开头片段摘录。',
    expectHint: '返回文档元信息与前 2 段内容预览，适合快速确认一份资料的主题与目录结构。',
    payload: {
      jsonrpc: '2.0',
      id: 4,
      method: 'tools/call',
      params: {
        name: 'get_document_summary',
        arguments: {
          source: 'Hello_Algo_TS.pdf',
          max_chunks: 2,
        },
      },
    },
  },
  {
    key: 'tools_call',
    label: '5. 调用知识库检索',
    methodTag: 'query_knowledge_hub',
    desc: '模拟大模型客户端真正调用 query_knowledge_hub 工具，从指定文档分组检索相关片段并带回引用来源。',
    expectHint: '同时返回给大模型读的 Markdown 文本（阅读视图）与给程序解析的结构化字段（结构化数据）。',
    payload: {
      jsonrpc: '2.0',
      id: 5,
      method: 'tools/call',
      params: {
        name: 'query_knowledge_hub',
        arguments: {
          query: '开放寻址哈希表为什么不能直接删除元素？TOMBSTONE 懒删除怎么解决？',
          top_k: 3,
          collection: 'cn-tech-docs',
        },
      },
    },
  },
  {
    key: 'invalid_method',
    label: '6. 测试无效方法',
    methodTag: '-32601',
    desc: '故意发送一个不存在的方法名，验证服务端能否按 JSON-RPC 2.0 规范返回标准错误码而不是崩溃。',
    expectHint: '返回包含 code: -32601 (Method not found) 的标准 error 响应对象。',
    payload: {
      jsonrpc: '2.0',
      id: 6,
      method: 'tools/nonexistent',
      params: {},
    },
  },
]

const activePreset = ref<string>('tools_call')
const activePresetInfo = computed(
  () => presets.find((p) => p.key === activePreset.value) ?? presets[4]!,
)
const requestJson = ref<string>(JSON.stringify(presets[4]!.payload, null, 2))
const running = ref(false)
const parseError = ref<string | null>(null)
const rpcResult = ref<McpRpcEnvelope | null>(null)
const responseTab = ref<'markdown' | 'structured' | 'raw'>('markdown')

const markdownContent = computed(() => {
  const result = rpcResult.value?.response?.result as Record<string, unknown> | undefined
  const content = result?.content as Array<Record<string, unknown>> | undefined
  const firstText = content?.find((item) => item.type === 'text' && typeof item.text === 'string')
  return typeof firstText?.text === 'string' ? firstText.text : null
})

const structuredContent = computed(() => {
  const result = rpcResult.value?.response?.result as Record<string, unknown> | undefined
  return result?.structuredContent ?? null
})

function applyPreset(preset: PresetTemplate) {
  activePreset.value = preset.key
  parseError.value = null
  requestJson.value = JSON.stringify(preset.payload, null, 2)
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
          在线发送标准 JSON-RPC 2.0 报文调试知识库工具，实时对比渲染结果、结构化返回与接口耗时。
        </p>
      </div>
      <div class="preset-bar">
        <button
          v-for="preset in presets"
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
              title="展示工具返回给大模型直接阅读的 Markdown 正文"
              @click="responseTab = 'markdown'"
            >
              阅读视图 (Markdown)
            </button>
            <button
              class="tab-btn"
              :class="{ active: responseTab === 'structured' }"
              type="button"
              title="展示工具返回给前端或宿主程序直接消费的结构化 JSON 字段"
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
            <div class="empty-state-title">点击左上角「发送调试请求」查看响应</div>
            <div class="empty-state-desc">可切换上方 4 个示例模板，逐一验证协议握手、工具清单、知识库检索与错误码边界。</div>
          </div>

          <template v-else>
            <div v-if="responseTab === 'markdown'">
              <MarkdownPreview v-if="markdownContent" :content="markdownContent" />
              <div v-else class="empty-state" style="padding: 20px">
                <div class="empty-state-desc">这次接口返回不包含 Markdown 文本（只有调用工具时会附带），请切换到「完整响应报文」查看结果。</div>
              </div>
            </div>

            <pre v-else-if="responseTab === 'structured'" class="code-block">{{
              structuredContent
                ? JSON.stringify(structuredContent, null, 2)
                : '// 当前方法未返回结构化数据（structuredContent），请切换到「完整响应报文」查看'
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
  gap: 16px;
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
