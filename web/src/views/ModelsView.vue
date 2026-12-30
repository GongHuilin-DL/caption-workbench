<template>
  <n-card title="模型管理" bordered>
    <n-alert v-if="manifestErrors.length" type="warning" title="manifest 扫描警告"
             style="margin-bottom: 12px;">
      <ul style="margin: 0; padding-left: 18px;">
        <li v-for="e in manifestErrors" :key="e">{{ e }}</li>
      </ul>
    </n-alert>

    <n-data-table :columns="columns" :data="rows" size="small" :bordered="false" />
    <n-space justify="end" style="margin-top: 8px;">
      <n-button size="small" @click="refresh">刷新</n-button>
    </n-space>
  </n-card>
</template>

<script setup lang="ts">
import {
  NAlert, NButton, NCard, NDataTable, NSpace, NTag,
} from 'naive-ui'
import { h, onMounted, ref } from 'vue'
import { usePagePolling } from '@/composables/pagePolling'
import { api } from '@/api/client'
import { toast } from '@/api/toast'

const rows = ref<any[]>([])
const manifestErrors = ref<string[]>([])

const stateType: Record<string, 'default' | 'info' | 'success' | 'warning' | 'error'> = {
  unloaded: 'default',
  loading: 'info',
  loaded: 'success',
  inferring: 'success',
  unloading: 'warning',
  error: 'error',
}

const columns = [
  { title: '模型', key: 'model_id', width: 230 },
  {
    title: '类别', key: 'category', width: 110,
    render: (row: any) => row.manifest?.category ?? 'mock',
  },
  {
    title: '状态', key: 'state', width: 100,
    render: (row: any) => h(NTag, { type: stateType[row.state] ?? 'default', size: 'small' },
      { default: () => row.state }),
  },
  {
    title: 'conda env', key: 'env', width: 170,
    render: (row: any) => row.manifest?.conda_env_name ?? '-',
  },
  {
    title: 'max_batch', key: 'max_batch', width: 90,
    render: (row: any) => row.manifest?.max_batch ?? '-',
  },
  { title: '最近错误', key: 'last_error', ellipsis: { tooltip: true } },
  {
    title: '操作', key: 'actions', width: 150,
    render: (row: any) => h(NSpace, { size: 6 }, {
      default: () => [
        h(NButton, {
          size: 'tiny', type: 'primary',
          disabled: row.state === 'loaded' || row.state === 'inferring' || row.state === 'loading',
          onClick: () => act(row, 'load'),
        }, { default: () => '加载' }),
        h(NButton, {
          size: 'tiny', disabled: !row.alive,
          onClick: () => act(row, 'unload'),
        }, { default: () => '卸载' }),
      ],
    }),
  },
]

async function act(row: any, action: 'load' | 'unload') {
  try {
    const r = action === 'load' ? await api.loadModel(row.model_id)
                                : await api.unloadModel(row.model_id)
    toast.success(`${row.model_id} → ${r.state}`)
    await refresh()
  } catch (e: any) {
    toast.error(`${action} 失败`, String(e?.message ?? e))
  }
}

async function refresh() {
  try {
    const res = await api.listModels()
    rows.value = res.models
    manifestErrors.value = res.manifest_errors
  } catch (e: any) {
    toast.error('模型列表加载失败', String(e?.message ?? e))
  }
}

usePagePolling(refresh, 5000)

onMounted(() => {
  refresh()
})
</script>
