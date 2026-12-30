<template>
  <n-card title="历史归档" bordered>
    <n-space :size="8" align="center" style="margin-bottom: 12px;">
      <n-select v-model:value="fStatuses" :options="statusOptions" multiple
                placeholder="状态（默认终态四种）" style="min-width: 320px;"
                @update:value="resetAndReload" />
      <n-input v-model:value="fModel" placeholder="模型名模糊检索" style="width: 220px;"
               clearable @update:value="resetAndReload" @keyup.enter="resetAndReload" />
      <n-select v-model:value="fSort" :options="sortOptions" style="width: 190px;"
                @update:value="reload" />
      <n-button size="small" @click="reload">刷新</n-button>
    </n-space>

    <n-data-table remote :columns="columns" :data="rows" size="small"
                  :row-key="(r: any) => r.id" :pagination="pagination" />
  </n-card>
</template>

<script setup lang="ts">
import {
  NButton, NCard, NDataTable, NInput, NSelect, NSpace, NTag, useDialog,
} from 'naive-ui'
import { defineComponent, h, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { usePagePolling } from '@/composables/pagePolling'
import { api } from '@/api/client'
import { toast } from '@/api/toast'

const router = useRouter()
const dialog = useDialog()

const rows = ref<any[]>([])
const fStatuses = ref<string[]>(['completed', 'partially_failed', 'failed', 'cancelled'])
const fModel = ref<string | null>(null)
const fSort = ref('finished_at:desc')

const statusOptions = ['completed', 'partially_failed', 'failed', 'cancelled']
  .map((s) => ({ label: s, value: s }))
const sortOptions = [
  { label: '完成时间 ↓', value: 'finished_at:desc' },
  { label: '完成时间 ↑', value: 'finished_at:asc' },
  { label: '耗时 ↓', value: 'duration_ms:desc' },
  { label: '耗时 ↑', value: 'duration_ms:asc' },
  { label: '添加时间 ↓', value: 'created_at:desc' },
]

const pagination = reactive({
  page: 1, pageSize: 20, itemCount: 0,
  onChange: (p: number) => {
    pagination.page = p
    reload()
  },
})

function resetAndReload() {
  pagination.page = 1
  reload()
}

function fmtTs(ts?: number) {
  return ts ? new Date(ts * 1000).toLocaleString() : '-'
}

const TaskExpand = defineComponent({
  props: { row: { type: Object, required: true } },
  setup(props) {
    const items = ref<any[]>([])
    onMounted(async () => {
      try {
        const t = await api.getTask(props.row.id)
        items.value = t.items
      } catch {
        /* ignore */
      }
    })
    return () => h(NSpace, { vertical: true, size: 4 }, {
      default: () => items.value.map((it: any) => h('a', {
        key: it.id,
        style: 'cursor:pointer;color:var(--cw-primary);font-size:12px;',
        onClick: () => router.push(`/items/${it.id}`),
      }, `#${it.idx} ${it.status} → 条目详情`)),
    })
  },
})

const columns = [
  { type: 'expand', renderExpand: (row: any) => h(TaskExpand, { row }) },
  { title: '模型', key: 'model_id', width: 220 },
  {
    title: '状态', key: 'status', width: 140,
    render: (row: any) => h(NTag, {
      size: 'small',
      type: row.status === 'completed' ? 'success'
        : row.status === 'failed' ? 'error'
        : row.status === 'partially_failed' ? 'warning' : 'default',
    }, { default: () => row.status }),
  },
  { title: '完成时间', key: 'finished_at', width: 165, render: (row: any) => fmtTs(row.finished_at) },
  {
    title: '耗时', key: 'duration_ms', width: 90,
    render: (row: any) => row.duration_ms != null ? `${(row.duration_ms / 1000).toFixed(1)}s` : '-',
  },
  {
    title: '显存峰值', key: 'vram', width: 100,
    render: (row: any) => row.vram_peak_mb != null ? `${row.vram_peak_mb} MB` : '-',
  },
  {
    title: '操作', key: 'actions', width: 130,
    render: (row: any) => h(NSpace, { size: 4 }, {
      default: () => [
        h(NButton, { size: 'tiny', onClick: () => act(row) }, { default: () => '重跑' }),
        h(NButton, {
          size: 'tiny', type: 'error',
          onClick: () => dialog.warning({
            title: '删除归档任务',
            content: `将删除任务 ${row.id.slice(0, 8)}… 及其条目与版本记录；文件默认保留。`,
            positiveText: '删除',
            onPositiveClick: async () => {
              try {
                await api.deleteTask(row.id, false)
                toast.success('已删除')
                await reload()
              } catch (e: any) {
                toast.error('删除失败', String(e?.message ?? e))
              }
            },
          }),
        }, { default: () => '删除' }),
      ],
    }),
  },
]

async function act(row: any) {
  try {
    const r = await api.rerunTask(row.id)
    toast.success(`复现任务 ${r.task_id.slice(0, 8)}… 已创建`)
    router.push(`/tasks/${r.task_id}`)
  } catch (e: any) {
    toast.error('重跑失败', String(e?.message ?? e))
  }
}

async function reload() {
  try {
    const [sb, so] = fSort.value.split(':')
    const res = await api.listTasks({
      status: fStatuses.value.join(',') || undefined,
      model_like: fModel.value || undefined,
      sort_by: sb,
      sort_order: so,
      offset: (pagination.page - 1) * pagination.pageSize,
      limit: pagination.pageSize,
    })
    rows.value = res.items
    pagination.itemCount = res.total
  } catch (e: any) {
    toast.error('历史加载失败', String(e?.message ?? e))
  }
}

usePagePolling(reload, 8000)

onMounted(() => {
  reload()
})
</script>
