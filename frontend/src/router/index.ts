// 功能：配置前端六大工作台模块路由，并导出侧边栏悬停预加载方法以消除切页 chunk 等待。
import { createRouter, createWebHistory } from 'vue-router'

const routeLoaders = {
  '/': () => import('@/views/WorkspaceView.vue'),
  '/traces': () => import('@/views/QueryTraceView.vue'),
  '/documents': () => import('@/views/DocumentsView.vue'),
  '/consistency': () => import('@/views/ConsistencyView.vue'),
  '/mcp': () => import('@/views/McpPlaygroundView.vue'),
  '/evaluation': () => import('@/views/EvaluationView.vue'),
} as const

const prefetchedPaths = new Set<string>()

export function prefetchRoute(path: string): void {
  if (prefetchedPaths.has(path)) return
  const loader = routeLoaders[path as keyof typeof routeLoaders]
  if (!loader) return
  prefetchedPaths.add(path)
  void loader().catch(() => {
    prefetchedPaths.delete(path)
  })
}

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'workspace',
      component: routeLoaders['/'],
      meta: { title: '知识问答' },
    },
    {
      path: '/traces',
      name: 'traces',
      component: routeLoaders['/traces'],
      meta: { title: '检索追踪' },
    },
    {
      path: '/documents',
      name: 'documents',
      component: routeLoaders['/documents'],
      meta: { title: '文档管理' },
    },
    {
      path: '/consistency',
      name: 'consistency',
      component: routeLoaders['/consistency'],
      meta: { title: '数据对账' },
    },
    {
      path: '/mcp',
      name: 'mcp',
      component: routeLoaders['/mcp'],
      meta: { title: '工具调试' },
    },
    {
      path: '/evaluation',
      name: 'evaluation',
      component: routeLoaders['/evaluation'],
      meta: { title: '效果评测' },
    },
  ],
})
