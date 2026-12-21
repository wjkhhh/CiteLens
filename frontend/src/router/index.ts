// 功能：配置前端六大工作台模块路由。
import { createRouter, createWebHistory } from 'vue-router'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'workspace',
      component: () => import('@/views/WorkspaceView.vue'),
      meta: { title: '知识问答' },
    },
    {
      path: '/traces',
      name: 'traces',
      component: () => import('@/views/QueryTraceView.vue'),
      meta: { title: '检索追踪' },
    },
    {
      path: '/documents',
      name: 'documents',
      component: () => import('@/views/DocumentsView.vue'),
      meta: { title: '文档管理' },
    },
    {
      path: '/consistency',
      name: 'consistency',
      component: () => import('@/views/ConsistencyView.vue'),
      meta: { title: '数据对账' },
    },
    {
      path: '/mcp',
      name: 'mcp',
      component: () => import('@/views/McpPlaygroundView.vue'),
      meta: { title: '工具调试' },
    },
    {
      path: '/evaluation',
      name: 'evaluation',
      component: () => import('@/views/EvaluationView.vue'),
      meta: { title: '效果评测' },
    },
  ],
})
