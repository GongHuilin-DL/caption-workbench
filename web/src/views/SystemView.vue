<template>
  <n-card title="系统状态" bordered>
    <n-space vertical :size="16">
      <pre class="health">{{ healthText }}</pre>

      <n-card title="环境自检（安装向导）" size="small">
        <n-spin :show="!deps">
          <template v-if="deps">
            <n-space :size="6" style="margin-bottom: 8px;">
              <n-tag size="small" :type="deps.conda ? 'success' : 'error'">
                conda {{ deps.conda ? '✓' : '✗' }}
              </n-tag>
              <n-tag size="small" :type="deps.nvidia_smi ? 'success' : 'error'">
                nvidia-smi {{ deps.nvidia_smi ? '✓' : '✗' }}
              </n-tag>
              <n-tag v-if="deps.gpu" size="small">{{ deps.gpu }}</n-tag>
              <n-tag size="small" :type="deps.ffmpeg ? 'success' : 'warning'">
                ffmpeg {{ deps.ffmpeg ? '✓' : '✗（P1 视频抽帧必需）' }}
              </n-tag>
            </n-space>
            <n-space :size="6">
              <n-tag v-for="(ok, env) in deps.envs" :key="env" size="small"
                     :type="ok ? 'success' : 'error'">
                {{ env }} {{ ok ? '✓' : '✗ 未创建' }}
              </n-tag>
            </n-space>
            <n-space :size="6" style="margin-top: 6px;">
              <n-tag v-for="(ok, mid) in deps.weights" :key="mid" size="small"
                     :type="ok ? 'success' : 'warning'">
                权重 {{ mid }} {{ ok ? '✓' : '✗ 未下载' }}
              </n-tag>
            </n-space>
          </template>
        </n-spin>
        <p class="muted">
          一键安装：`powershell scripts/setup.ps1`；单项自检：`python scripts/install_check.py`
        </p>
      </n-card>

      <n-card title="最近 SSE 事件（内存保留 20 条）" size="small">
        <n-empty v-if="!store.recentEvents.length"
                 description="暂无事件；可运行 scripts/emit_test_event.py 注入验证" />
        <n-list v-else bordered>
          <n-list-item v-for="ev in store.recentEvents" :key="ev.id">
            <n-space size="small" align="center">
              <n-tag size="small">#{{ ev.id }}</n-tag>
              <n-tag size="small" type="info">{{ ev.topic }}</n-tag>
              <n-tag size="small" type="success">{{ ev.type }}</n-tag>
              <span class="muted">{{ ev.ts }}</span>
            </n-space>
          </n-list-item>
        </n-list>
      </n-card>

      <n-button size="small" @click="refreshAll">刷新</n-button>
    </n-space>
  </n-card>
</template>

<script setup lang="ts">
import {
  NButton, NCard, NEmpty, NList, NListItem, NSpace, NSpin, NTag,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import { api } from '@/api/client'
import { useAppStore } from '@/stores/app'

const store = useAppStore()
const deps = ref<any>(null)

const healthText = computed(() =>
  store.health ? JSON.stringify(store.health, null, 2) : '（未连接）')

async function refreshAll() {
  await store.init().catch(() => {})
  try {
    deps.value = await api.getSystemDeps()
  } catch {
    /* ignore */
  }
}

onMounted(refreshAll)
</script>
