import { createRouter, createWebHistory } from 'vue-router'
const routes = [
  { path: '/', redirect: '/workbench' },
  {
    path: '/workbench',
    name: 'workbench',
    component: () => import('@/views/WorkbenchView.vue'),
    meta: { title: '工作台', menu: true },
  },
  {
    path: '/queues',
    name: 'queues',
    component: () => import('@/views/QueuesView.vue'),
    meta: { title: '队列', menu: true },
  },
  {
    path: '/tasks',
    name: 'tasks',
    component: () => import('@/views/TasksView.vue'),
    meta: { title: '任务', menu: true },
  },
  {
    path: '/tasks/:id',
    name: 'task-detail',
    component: () => import('@/views/TaskDetailView.vue'),
    meta: { title: '任务详情' },
  },
  {
    path: '/items/:id',
    name: 'item-detail',
    component: () => import('@/views/ItemDetailView.vue'),
    meta: { title: '条目详情' },
  },
  {
    path: '/history',
    name: 'history',
    component: () => import('@/views/HistoryView.vue'),
    meta: { title: '历史', menu: true },
  },
  {
    path: '/models',
    name: 'models',
    component: () => import('@/views/ModelsView.vue'),
    meta: { title: '模型', menu: true },
  },
  {
    path: '/providers',
    name: 'providers',
    component: () => import('@/views/ProvidersView.vue'),
    meta: { title: 'Provider', menu: true },
  },
  {
    path: '/services',
    name: 'services',
    component: () => import('@/views/ServicesView.vue'),
    meta: { title: '服务与下载', menu: true },
  },
  {
    path: '/llm-templates',
    name: 'templates',
    component: () => import('@/views/TemplatesView.vue'),
    meta: { title: '模板', menu: true },
  },
  {
    path: '/generations',
    name: 'generations',
    component: () => import('@/views/GenerationsView.vue'),
    meta: { title: '生成与加工', menu: true },
  },
  {
    path: '/presets',
    name: 'presets',
    component: () => import('@/views/PresetsView.vue'),
    meta: { title: '参数预设', menu: true },
  },
  {
    path: '/video-templates',
    name: 'video-templates',
    component: () => import('@/views/VideoTemplatesView.vue'),
    meta: { title: '视频模板', menu: true },
  },
  {
    path: '/help',
    name: 'help',
    component: () => import('@/views/HelpView.vue'),
    meta: { title: '使用指南', menu: true },
  },
  {
    path: '/isolation',
    name: 'isolation',
    component: () => import('@/views/IsolationView.vue'),
    meta: { title: '隔离实验', menu: true },
  },
  {
    path: '/settings',
    name: 'settings',
    component: () => import('@/views/SettingsView.vue'),
    meta: { title: '设置', menu: true },
  },
  {
    path: '/themes',
    name: 'themes',
    component: () => import('@/views/ThemesView.vue'),
    meta: { title: '主题', menu: true },
  },
  {
    path: '/system',
    name: 'system',
    component: () => import('@/views/SystemView.vue'),
    meta: { title: '系统', menu: true },
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.afterEach((to) => {
  const t = to.meta.title as string | undefined
  document.title = t ? `${t} · 反推工作台` : '反推工作台'
})

export default router
