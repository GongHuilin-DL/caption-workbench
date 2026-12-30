<template>
  <MainLayout />
</template>

<script setup lang="ts">
import { useMessage } from 'naive-ui'
import { onMounted } from 'vue'
import MainLayout from '@/layout/MainLayout.vue'
import { registerToast, toast } from '@/api/toast'
import { useAppStore } from '@/stores/app'
import { useThemeStore } from '@/stores/theme'

registerToast(useMessage())

const app = useAppStore()
const theme = useThemeStore()

onMounted(() => {
  theme.init()
  app.init().catch(() => {
    toast.error('后端未连接：请确认 uvicorn 已启动（127.0.0.1:8321）')
  })
})
</script>
