<template>
  <n-layout has-sider position="absolute">
    <n-layout-sider bordered :width="220" style="overflow-y: auto;">
      <div class="brand">反推工作台</div>
      <n-menu :options="menuOptions" :value="activeKey" @update:value="onMenu" />
    </n-layout-sider>
    <n-layout>
      <n-layout-header bordered class="header">
        <n-space align="center" :size="16">
          <n-tag :type="statusTag.type" size="small" round>
            {{ statusTag.text }}
          </n-tag>
          <span class="muted">心跳 {{ store.heartbeatCount }}</span>
          <span class="muted">last_id {{ store.lastEventId }}</span>
          <n-tag size="small">后端 v{{ store.backendVersion || '—' }}</n-tag>
        </n-space>
      </n-layout-header>
      <n-layout-content content-style="padding: 16px;">
        <router-view v-slot="{ Component, route: viewRoute }">
          <KeepAlive :max="20">
            <component :is="Component" :key="viewRoute.fullPath" />
          </KeepAlive>
        </router-view>
      </n-layout-content>
    </n-layout>
  </n-layout>
</template>

<script setup lang="ts">
import {
  NLayout,
  NLayoutContent,
  NLayoutHeader,
  NLayoutSider,
  NMenu,
  NSpace,
  NTag,
} from 'naive-ui'
import { computed, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAppStore } from '@/stores/app'

const route = useRoute()
const router = useRouter()
const store = useAppStore()

// KeepAlive 保住了组件实例与响应式状态；滚动条位置是 DOM 级的，需要单独记忆。
// 记忆表只在内存里，手动刷新浏览器后自然清空 —— 正好符合"仅手动刷新才重置"。
const scrollMemory = new Map<string, number[]>()
const scrollContainers = () =>
  Array.from(document.querySelectorAll<HTMLElement>('.n-layout-scroll-container'))

router.beforeEach((_to, from) => {
  if (from.fullPath && from.fullPath !== '/') {
    scrollMemory.set(from.fullPath, scrollContainers().map((el) => el.scrollTop))
  }
})
router.afterEach((to) => {
  const saved = scrollMemory.get(to.fullPath)
  if (!saved) return
  nextTick(() => requestAnimationFrame(() => {
    scrollContainers().forEach((el, i) => {
      if (saved[i] != null) el.scrollTop = saved[i]
    })
  }))
})

const menuOptions = computed(() =>
  router
    .getRoutes()
    .filter((r) => r.meta?.menu)
    .map((r) => ({ label: String(r.meta.title), key: r.path })),
)

const activeKey = computed(() => route.path)

function onMenu(key: string) {
  router.push(key)
}

const statusTag = computed(() => {
  switch (store.sseStatus) {
    case 'connected':
      return { type: 'success' as const, text: 'SSE 已连接' }
    case 'connecting':
      return { type: 'info' as const, text: 'SSE 连接中' }
    case 'reconnecting':
      return { type: 'warning' as const, text: 'SSE 重连中' }
    default:
      return { type: 'error' as const, text: 'SSE 离线' }
  }
})
</script>
