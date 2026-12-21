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
  desc: string
  payload: Record<string, unknown>
}

const presets: PresetTemplate[] = [
  {
    key: 'initialize',
    label: 'initialize',
    desc: '协议握手与能力协商',
    payload: {
      jsonrpc: '2.0',
      id: 1,
      method: 'initialize',
      params: { protocolVersion: '2025-06-18' },
    },
  },
  {
    key: 'tools_list',
    label: 'tools/list',
    desc: '查询暴露的 MCP Tools Schema',
    payload: {
      jsonrpc: '2.0',
      id: 2,
      method: 'tools/list',
      params: {},
    },
  },
  {
    key: 'tools_call',
    label: 'tools/call (query_knowledge_hub)',
    desc: '调用知识库检索工具',
    payload: {
      jsonrpc: '2.0',
      id: 3,
      method: 'tools/call',
      params: {
        name: 'query_knowledge_hub',
        arguments: {
          query: '混合检索 RRF 融合与精排机制是什么？',
          top_k: 3,
          collection: 'default',
        },
      },
    },
  },
  {
    key: 'invalid_method',
    label: '错误边界 (-32601)',
    desc: '验证标准 JSON-RPC 错误码',
    payload: {
      jsonrpc: '2.0',
      id: 4,
      method: 'tools/nonexistent',
      params: {},
    },
  },
]

const activePreset = ref<string>('tools_call')
const requestJson = ref<string>(JSON.stringify(presets[2]!.payload, null, 2))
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
          class="btn btn-sm"
          :class="{ 'btn-primary': activePreset === preset.key }"
          :title="preset.desc"
          @click="applyPreset(preset)"
        >
          {{ preset.label }}
        </button>
      </div>
    </div>

    <div class="rpc-grid">
      <!-- 左侧：请求报文编辑器 -->
      <section class="panel rpc-pane">
        <div class="panel-header">
          <h2 class="panel-title">
            <Terminal :size="15" />
            <span>JSON-RPC 2.0 Request</span>
          </h2>
          <button class="btn btn-primary btn-sm" type="button" :disabled="running" @click="sendRpc">
            <Play :size="13" />
            <span>{{ running ? '执行中...' : '发送 RPC' }}</span>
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
              @click="responseTab = 'markdown'"
            >
              Markdown 预览
            </button>
            <button
              class="tab-btn"
              :class="{ active: responseTab === 'structured' }"
              type="button"
              @click="responseTab = 'structured'"
            >
              structuredContent
            </button>
            <button
              class="tab-btn"
              :class="{ active: responseTab === 'raw' }"
              type="button"
              @click="responseTab = 'raw'"
            >
              完整 JSON-RPC 响应
            </button>
          </div>
          <span v-if="rpcResult" class="badge badge-accent mono">
            <Clock :size="12" />{{ rpcResult.elapsed_ms.toFixed(2) }} ms
          </span>
        </div>

        <div class="panel-body resp-body">
          <div v-if="!rpcResult" class="empty-state">
            <Terminal :size="26" />
            <div class="empty-state-title">点击「发送 RPC」调试 MCP 协议</div>
            <div class="empty-state-desc">支持检查标准 JSON-RPC 响应、Markdown 渲染输出与错误码边界（如 -32601 / -32602）。</div>
          </div>

          <template v-else>
            <div v-if="responseTab === 'markdown'">
              <MarkdownPreview v-if="markdownContent" :content="markdownContent" />
              <div v-else class="empty-state" style="padding: 20px">
                <div class="empty-state-desc">当前响应不包含 `content[].text` Markdown 字段，请切换至「完整 JSON-RPC 响应」查看。</div>
              </div>
            </div>

            <pre v-else-if="responseTab === 'structured'" class="code-block">{{
              structuredContent
                ? JSON.stringify(structuredContent, null, 2)
                : '// 当前方法未返回 structuredContent'
            }}</pre>

            <pre v-else class="code-block">{{ JSON.stringify(rpcResult.response, null, 2) }}</pre>

            <div v-if="rpcResult.stderr_logs.length" class="stderr-box">
              <div class="stderr-title">Captured stderr diagnostics:</div>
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
