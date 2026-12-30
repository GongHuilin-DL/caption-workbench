<template>
  <n-card title="任务列表" bordered>
    <n-space :size="8" align="center" style="margin-bottom: 12px;">
      <n-select v-model:value="fStatus" :options="statusOptions" clearable
                placeholder="状态" style="width: 170px;" @update:value="resetAndReload" />
      <n-select v-model:value="fQueue" :options="queueOptions" clearable
                placeholder="队列" style="width: 200px;" @update:value="resetAndReload" />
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
  NButton, NCard, NDataTable, NSelect, NSpace, NTag, useDialog,
} from 'naive-ui'
import { computed, defineComponent, h, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { usePagePolling } from '@/composables/pagePolling'
import { api } from '@/api/client'
import { toast } from '@/api/toast'

const router = useRouter()
const dialog = useDialog()

const rows = ref<any[]>([])
const queues = ref<any[]>([])
const fStatus = ref<string | null>(null)
const fQueue = ref<string | null>(null)
const fSort = ref('created_at:desc')

const statusOptions = ['pending', 'running', 'completed', 'partially_failed',
  'failed', 'cancelled', 'paused'].map((s) => ({ label: s, value: s }))
const queueOptions = computed(() =>
  queues.value.map((q) => ({ label: q.name, value: q.id })))
const sortOptions = [
  { label: '添加时间 ↓', value: 'created_at:desc' },
  { label: '添加时间 ↑', value: 'created_at:asc' },
  { label: '开始时间 ↓', value: 'started_at:desc' },
  { label: '完成时间 ↓', value: 'finished_at:desc' },
  { label: '耗时 ↓', value: 'duration_ms:desc' },
  { label: '耗时 ↑', value: 'duration_ms:asc' },
  { label: '优先级 ↓', value: 'priority:desc' },
  { label: '模型 ↑', value: 'model_id:asc' },
  { label: '状态 ↑', value: 'status:asc' },
]

const pagination = reactive({
  page: 1,
  pageSize: 20,
  itemCount: 0,
  onChange: (p: number) => {
    pagination.page = p
    reload()
  },
})

function resetAndReload() {
  pagination.page = 1
  reload()
}

const taskStatusType = (s: string) =>
  (({
    pending: 'default', running: 'info', completed: 'success',
    partially_failed: 'warning', failed: 'error', cancelled: 'default',
    paused: 'warning',
  } as Record<string, any>)[s] ?? 'default')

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
      default: () => items.value.map((it: any) => h(NSpace, {
        key: it.id, align: 'center', size: 6,
      }, {
        default: () => [
          h(NTag, {
            size: 'small',
            type: it.status === 'succeeded' ? 'success'
              : it.status === 'failed' ? 'error' : 'default',
          }, { default: () => `#${it.idx} ${it.status}` }),
          h('a', {
            style: 'cursor:pointer;color:var(--cw-primary);font-size:12px;',
            onClick: () => router.push(`/items/${it.id}`),
          }, '条目详情'),
        ],
      })),
    })
  },
})

const columns = [
  { type: 'expand', renderExpand: (row: any) => h(TaskExpand, { row }) },
  { title: '模型', key: 'model_id', width: 200 },
  { title: '优先级', key: 'priority', width: 70 },
  {
    title: '状态', key: 'status', width: 140,
    render: (row: any) => h(NTag, { size: 'small', type: taskStatusType(row.status) },
      { default: () => row.status }),
  },
  {
    title: 'batch', key: 'batch', width: 60,
    render: (row: any) => {
      try {
        return String(JSON.parse(row.effective_params_json || '{}').batch_size ?? '-')
      } catch {
        return '-'
      }
    },
  },
  { title: '添加时间', key: 'created_at', width: 165, render: (row: any) => fmtTs(row.created_at) },
  {
    title: '耗时', key: 'duration_ms', width: 90,
    render: (row: any) => row.duration_ms != null ? `${(row.duration_ms / 1000).toFixed(1)}s` : '-',
  },
  { title: '错误', key: 'error_code', width: 110, render: (row: any) => row.error_code ?? '-' },
  {
    title: '操作', key: 'actions', width: 250,
    render: (row: any) => h(NSpace, { size: 4 }, {
      default: () => [
        h(NButton, {
          size: 'tiny',
          disabled: !['pending', 'running'].includes(row.status),
          onClick: () => act(row, 'cancel'),
        }, { default: () => '取消' }),
        h(NButton, {
          size: 'tiny', disabled: row.status !== 'pending',
          onClick: () => act(row, 'top'),
        }, { default: () => '置顶' }),
        h(NButton, {
          size: 'tiny', disabled: row.status === 'running',
          onClick: () => act(row, 'rerun'),
        }, { default: () => '重跑' }),
        h(NButton, {
          size: 'tiny',
          onClick: () => act(row, 'retry'),
        }, { default: () => '重试失败项' }),
        h(NButton, {
          size: 'tiny', type: 'error', disabled: row.status === 'running',
          onClick: () => confirmDelete(row),
        }, { default: () => '删除' }),
      ],
    }),
  },
]

async function reload() {
  try {
    const [sb, so] = fSort.value.split(':')
    const res = await api.listTasks({
      status: fStatus.value ?? undefined,
      queue_id: fQueue.value ?? undefined,
      sort_by: sb,
      sort_order: so,
      offset: (pagination.page - 1) * pagination.pageSize,
      limit: pagination.pageSize,
    })
    rows.value = res.items
    pagination.itemCount = res.total
  } catch (e: any) {
    toast.error('任务加载失败', String(e?.message ?? e))
  }
}

async function act(row: any, action: 'cancel' | 'top' | 'rerun' | 'retry') {
  try {
    if (action === 'cancel') {
      await api.cancelTask(row.id)
      toast.success('已请求取消')
    }
    if (action === 'top') {
      await api.topTask(row.id)
      toast.success('已置顶（不抢占运行中）')
    }
    if (action === 'rerun') {
      const r = await api.rerunTask(row.id)
      toast.success(`复现任务 ${r.task_id.slice(0, 8)}… 已创建`)
    }
    if (action === 'retry') {
      const r = await api.retryFailedItems(row.id)
      toast.success(`已重试 ${r.requeued} 个失败项`)
    }
    await reload()
  } catch (e: any) {
    toast.error(`${action} 失败`, String(e?.message ?? e))
  }
}

function confirmDelete(row: any) {
  dialog.warning({
    title: '删除任务',
    content: `将删除任务 ${row.id.slice(0, 8)}… 及其条目与版本记录；图片文件默认保留（引用计数保护）。`,
    positiveText: '仅删记录',
    negativeText: '删记录并删文件',
    onPositiveClick: async () => {
      await doDelete(row, false)
    },
    onNegativeClick: async () => {
      await doDelete(row, true)
    },
  })
}

async function doDelete(row: any, deleteFiles: boolean) {
  try {
    const r = await api.deleteTask(row.id, deleteFiles)
    toast.success(`已删除；文件删除 ${r.files_deleted.length} / 保留 ${r.files_retained.length}`)
    await reload()
  } catch (e: any) {
    toast.error('删除失败', String(e?.message ?? e))
  }
}

usePagePolling(reload, 5000)

onMounted(async () => {
  try {
    queues.value = await api.listQueues()
  } catch {
    /* ignore */
  }
  reload()
})
</script>
