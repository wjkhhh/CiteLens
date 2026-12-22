<!-- 功能：提供克制极简的侧边导航栏、顶部运行态指示、主题切换与全局消息提示。 -->
<script setup lang="ts">
import {
  Activity,
  BarChart3,
  BookOpen,
  FileText,
  Lock,
  Moon,
  RefreshCw,
  ShieldCheck,
  Sun,
  Terminal,
  X,
} from 'lucide-vue-next'
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { prefetchRoute } from '@/router'
import { useWorkbenchStore } from '@/stores/workbench'

const store = useWorkbenchStore()
const route = useRoute()

const navItems = [
  {
    to: '/',
    label: '知识问答',
    desc: '流式对话与原文跳页',
    icon: BookOpen,
  },
  {
    to: '/traces',
    label: '检索追踪',
    desc: '耗时瀑布与排序变化',
    icon: Activity,
  },
  {
    to: '/documents',
    label: '文档管理',
    desc: '文件解析与分块浏览',
    icon: FileText,
  },
  {
    to: '/consistency',
    label: '数据对账',
    desc: '索引核对与异常恢复',
    icon: ShieldCheck,
  },
  {
    to: '/mcp',
    label: '工具调试',
    desc: 'MCP 接口在线联调',
    icon: Terminal,
  },
  {
    to: '/evaluation',
    label: '效果评测',
    desc: '基准集离线跑分',
    icon: BarChart3,
  },
]

const modeSummary = computed(() => {
  const ov = store.overview
  if (!ov) return '连接服务中...'
  const embedLabel = ov.providers.embedding === 'hash' ? '本地离线向量' : ov.providers.embedding
  const storeLabel = ov.providers.vector_store === 'local_chroma' ? '本地索引' : ov.providers.vector_store
  const rerankLabel = ov.providers.reranker === 'none' ? '未开启精排' : ov.providers.reranker
  return `${embedLabel} · ${storeLabel} · ${rerankLabel}`
})

async function handleGlobalRefresh() {
  await Promise.all([
    store.refreshOverview({ force: true }),
    store.refreshDocuments(undefined, { force: true }),
  ])
  store.notify('info', '已同步最新索引与运行状态')
}
</script>

<template>
  <div class="shell">
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-mark mono">CL</div>
        <div class="brand-text">
          <div class="brand-name">CiteLens</div>
          <div class="brand-sub">文档检索与调试台</div>
        </div>
      </div>

      <nav class="nav-list" aria-label="主导航">
        <router-link
          v-for="item in navItems"
          :key="item.to"
          :to="item.to"
          class="nav-item"
          :class="{ active: route.path === item.to }"
          @mouseenter="prefetchRoute(item.to)"
          @focus="prefetchRoute(item.to)"
        >
          <component :is="item.icon" :size="15" class="nav-icon" />
          <div class="nav-copy">
            <span class="nav-label">{{ item.label }}</span>
            <span class="nav-desc">{{ item.desc }}</span>
          </div>
        </router-link>
      </nav>

      <div class="sidebar-footer">
        <div class="health-box">
          <div class="health-row">
            <span class="health-label">服务连接</span>
            <span class="status-dot" :class="store.apiReachable ? 'ok' : 'down'">
              {{ store.apiReachable ? '正常' : '已断开' }}
            </span>
          </div>
          <div class="health-row">
            <span class="health-label">索引状态</span>
            <span
              class="health-val"
              :class="store.overview?.consistent ? 'text-ok' : 'text-warn'"
            >
              {{ store.overview ? (store.overview.consistent ? '已对齐' : '存在偏差') : '—' }}
            </span>
          </div>
          <div class="health-row">
            <span class="health-label">文档 / 分块</span>
            <span class="mono health-val">
              {{ store.overview?.documents ?? 0 }} / {{ store.overview?.expected_chunks ?? 0 }}
            </span>
          </div>
        </div>
      </div>
    </aside>

    <div class="main-column">
      <header class="topbar">
        <div class="topbar-left">
          <span class="route-title">{{ route.meta.title ?? '工作台' }}</span>
          <span class="mode-divider" aria-hidden="true">/</span>
          <span class="mode-pill" :title="modeSummary">{{ modeSummary }}</span>
        </div>

        <div class="topbar-right">
          <div
            v-if="store.demoReadonly"
            class="readonly-badge"
            title="只读演示模式已开启：查询、PDF 预览、追踪与调试开放，写入与修复接口已锁定"
          >
            <Lock :size="12" />
            <span>只读演示模式</span>
          </div>

          <button
            class="btn btn-sm btn-ghost"
            type="button"
            :disabled="store.loadingOverview"
            title="刷新运行状态"
            @click="handleGlobalRefresh"
          >
            <RefreshCw :size="13" :class="{ spin: store.loadingOverview }" />
            <span>刷新</span>
          </button>

          <button
            class="btn btn-sm btn-ghost"
            type="button"
            :title="store.theme === 'dark' ? '切换浅色外观' : '切换深色外观'"
            @click="store.toggleTheme()"
          >
            <Sun v-if="store.theme === 'dark'" :size="14" />
            <Moon v-else :size="14" />
          </button>
        </div>
      </header>

      <main class="content">
        <slot />
      </main>
    </div>

    <div class="toast-stack" aria-live="polite">
      <div v-for="toast in store.toasts" :key="toast.id" class="toast" :class="`toast-${toast.kind}`">
        <div class="toast-content">
          <div class="toast-title">{{ toast.title }}</div>
          <div v-if="toast.detail" class="toast-detail">{{ toast.detail }}</div>
        </div>
        <button class="toast-close" type="button" @click="store.dismissToast(toast.id)">
          <X :size="14" />
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.shell {
  display: flex;
  height: 100vh;
  overflow: hidden;
  background: var(--bg-canvas);
}

.sidebar {
  width: var(--sidebar-width);
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg-surface);
  border-right: 1px solid var(--border-subtle);
}

.brand {
  height: var(--header-height);
  padding: 0 15px;
  display: flex;
  align-items: center;
  gap: 10px;
  border-bottom: 1px solid var(--border-subtle);
}

.brand-mark {
  width: 28px;
  height: 28px;
  border-radius: 7px;
  background: var(--ink-action);
  color: var(--bg-surface);
  font-weight: 700;
  font-size: 12px;
  letter-spacing: -0.04em;
  display: grid;
  place-items: center;
}

.brand-name {
  font-size: 13.5px;
  font-weight: 650;
  letter-spacing: -0.02em;
  line-height: 1.2;
}

.brand-sub {
  font-size: 11px;
  color: var(--text-muted);
}

.nav-list {
  flex: 1;
  padding: 10px 8px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  overflow-y: auto;
}

.nav-item {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  color: var(--text-secondary);
  transition: background 0.12s ease, color 0.12s ease;
}

.nav-item:hover {
  background: var(--bg-subtle);
  color: var(--text-primary);
}

.nav-item.active {
  background: var(--bg-subtle);
  color: var(--text-primary);
}

.nav-item.active::before {
  content: '';
  position: absolute;
  left: 0;
  top: 7px;
  bottom: 7px;
  width: 2.5px;
  border-radius: 99px;
  background: var(--accent);
}

.nav-item.active .nav-icon {
  color: var(--accent);
}

.nav-icon {
  margin-top: 2px;
  flex-shrink: 0;
  color: var(--text-muted);
}

.nav-copy {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.nav-label {
  font-size: 13px;
  font-weight: 600;
  line-height: 1.3;
}

.nav-desc {
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.sidebar-footer {
  padding: 10px;
  border-top: 1px solid var(--border-subtle);
}

.health-box {
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 9px 11px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 12px;
}

.health-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.health-label {
  color: var(--text-muted);
}

.health-val {
  font-size: 11.5px;
  font-weight: 600;
}

.text-ok {
  color: var(--success);
}
.text-warn {
  color: var(--warning);
}

.status-dot {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-weight: 600;
  font-size: 11.5px;
}

.status-dot::before {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.status-dot.ok {
  color: var(--success);
}
.status-dot.ok::before {
  background: var(--success);
}

.status-dot.down {
  color: var(--danger);
}
.status-dot.down::before {
  background: var(--danger);
}

.main-column {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.topbar {
  height: var(--header-height);
  flex-shrink: 0;
  padding: 0 18px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  background: var(--bg-surface);
  border-bottom: 1px solid var(--border-subtle);
}

.topbar-left,
.topbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.route-title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
}

.mode-divider {
  color: var(--border-strong);
  font-size: 13px;
}

.mode-pill {
  font-size: 12px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 380px;
}

.readonly-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
  background: var(--warning-soft);
  border: 1px solid var(--warning-border);
  color: var(--warning);
}

.content {
  flex: 1;
  overflow-y: auto;
  padding: 16px 18px 24px;
}

.spin {
  animation: spin 0.9s linear infinite;
}

@keyframes spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

.toast-stack {
  position: fixed;
  right: 16px;
  bottom: 16px;
  z-index: 60;
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-width: 350px;
}

.toast {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  border: 1px solid var(--border-strong);
  box-shadow: var(--shadow-lg);
}

.toast-success {
  border-left: 3px solid var(--success);
}
.toast-warning {
  border-left: 3px solid var(--warning);
}
.toast-error {
  border-left: 3px solid var(--danger);
}
.toast-info {
  border-left: 3px solid var(--accent);
}

.toast-content {
  flex: 1;
  min-width: 0;
}

.toast-title {
  font-size: 12.5px;
  font-weight: 600;
}

.toast-detail {
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--text-muted);
  word-break: break-word;
}

.toast-close {
  border: none;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  padding: 2px;
}

@media (max-width: 960px) {
  .sidebar {
    width: 60px;
  }
  .brand-text,
  .nav-copy,
  .sidebar-footer,
  .mode-divider,
  .mode-pill {
    display: none;
  }
  .nav-item {
    justify-content: center;
  }
}
</style>
