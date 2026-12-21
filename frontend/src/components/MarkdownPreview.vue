<!-- 功能：安全渲染后端生成的 Markdown 文本与 MCP 内容预览，避免未转义 HTML 注入。 -->
<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  content: string
}>()

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function renderInline(line: string): string {
  return escapeHtml(line)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
}

const renderedHtml = computed(() => {
  const lines = props.content.replace(/\r\n/g, '\n').split('\n')
  const html: string[] = []
  let inList = false

  const closeList = () => {
    if (inList) {
      html.push('</ul>')
      inList = false
    }
  }

  for (const rawLine of lines) {
    const line = rawLine.trimEnd()
    if (!line.trim()) {
      closeList()
      continue
    }
    const pageMatch = line.trim().match(/^<!--\s*page:\s*(\d+)\s*-->$/i)
    if (pageMatch) {
      closeList()
      html.push(`<div class="page-marker mono">Page ${pageMatch[1]}</div>`)
      continue
    }
    const cleanedLine = line.replace(/<!--\s*page:\s*(\d+)\s*-->/gi, '').trim()
    if (!cleanedLine) {
      continue
    }
    if (cleanedLine.startsWith('### ')) {
      closeList()
      html.push(`<h4>${renderInline(cleanedLine.slice(4))}</h4>`)
    } else if (cleanedLine.startsWith('## ')) {
      closeList()
      html.push(`<h3>${renderInline(cleanedLine.slice(3))}</h3>`)
    } else if (cleanedLine.startsWith('# ')) {
      closeList()
      html.push(`<h2>${renderInline(cleanedLine.slice(2))}</h2>`)
    } else if (/^[-*]\s+/.test(cleanedLine) || /^\d+\.\s+/.test(cleanedLine)) {
      if (!inList) {
        html.push('<ul>')
        inList = true
      }
      const cleaned = cleanedLine.replace(/^([-*]|\d+\.)\s+/, '')
      html.push(`<li>${renderInline(cleaned)}</li>`)
    } else {
      closeList()
      html.push(`<p>${renderInline(cleanedLine)}</p>`)
    }
  }
  closeList()
  return html.join('\n')
})
</script>

<template>
  <!-- eslint-disable-next-line vue/no-v-html -->
  <div class="md-preview" v-html="renderedHtml" />
</template>

<style scoped>
.md-preview {
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--text-primary);
}

.md-preview :deep(h2),
.md-preview :deep(h3),
.md-preview :deep(h4) {
  margin: 12px 0 6px;
  font-weight: 700;
  color: var(--text-primary);
}

.md-preview :deep(h2) {
  font-size: 16px;
}
.md-preview :deep(h3) {
  font-size: 14.5px;
}
.md-preview :deep(h4) {
  font-size: 13.5px;
}

.md-preview :deep(p) {
  margin: 0 0 8px;
}

.md-preview :deep(ul) {
  margin: 4px 0 10px;
  padding-left: 18px;
}

.md-preview :deep(li) {
  margin-bottom: 4px;
}

.md-preview :deep(code) {
  font-family: var(--font-mono);
  font-size: 12px;
  background: var(--bg-code);
  border: 1px solid var(--border-subtle);
  padding: 1px 5px;
  border-radius: 4px;
}

.md-preview :deep(.page-marker) {
  display: inline-flex;
  align-items: center;
  margin: 8px 0 4px;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  color: var(--accent);
  background: var(--accent-soft);
  border: 1px solid var(--accent-border);
}
</style>
