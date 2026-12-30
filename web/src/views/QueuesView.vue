<template>
  <n-card title="队列" bordered>
    <n-space :size="8" align="center" style="margin-bottom: 12px;">
      <n-input v-model:value="newName" placeholder="新队列名称" style="width: 220px;"
               @keyup.enter="createQueue" />
      <n-button type="primary" @click="createQueue">创建队列</n-button>
      <n-button size="small" @click="refresh">刷新</n-button>
    </n-space>

    <n-list bordered>
      <n-list-item v-for="q in queues" :key="q.id">
        <n-space justify="space-between" align="center">
          <n-space align="center" :size="10">
            <strong>{{ q.name }}</strong>
            <n-tag size="small" :type="stateType(q.state)">{{ stateText(q.state) }}</n-tag>
          </n-space>
          <n-space :size="6">
            <n-button size="tiny" :disabled="q.state === 'paused_gentle'"
                      @click="pause(q, 'gentle')">暂停·温和</n-button>
            <n-button size="tiny" type="warning"
                      :disabled="q.state === 'paused_immediate'"
                      @click="pause(q, 'immediate')">暂停·立即</n-button>
            <n-button size="tiny" type="success" :disabled="q.state === 'active'"
                      @click="resume(q)">恢复</n-button>
            <n-button size="tiny" type="error" @click="clearPending(q)">清空排队</n-button>
            <n-button size="tiny" :disabled="q.sort_order === 0" @click="move(q, -1)">上移</n-button>
            <n-button size="tiny" @click="move(q, 1)">下移</n-button>
            <n-button size="tiny" type="error" @click="removeQueue(q)">删除</n-button>
          </n-space>
        </n-space>
      </n-list-item>
      <n-list-item v-if="!queues.length">
        <n-empty description="尚无队列——在工作台提交任务时会自动创建「默认队列」" />
      </n-list-item>
    </n-list>
    <p class="muted">
      温和 = 当前批完成后截停；立即 = 中断当前项并记录断点（cancelled / PAUSED_BY_USER）。
      清空仅删除 pending 任务（记录级，不动文件）。
    </p>
  </n-card>
</template>

<script setup lang="ts">
import { useDialog } from 'naive-ui'
import {
  NButton, NCard, NEmpty, NInput, NList, NListItem, NSpace, NTag,
} from 'naive-ui'
import { onMounted, ref } from 'vue'
import { usePagePolling } from '@/composables/pagePolling'
import { api } from '@/api/client'
import { toast } from '@/api/toast'

const dialog = useDialog()
const queues = ref<any[]>([])
const newName = ref('')

const stateType = (s: string) =>
  s === 'active' ? 'success' : s === 'paused_gentle' ? 'warning' : 'error'
const stateText = (s: string) =>
  ({ active: '运行中', paused_gentle: '已暂停（温和）', paused_immediate: '已暂停（立即）' }[s] ?? s)

async function refresh() {
  try {
    queues.value = await api.listQueues()
  } catch (e: any) {
    toast.error('队列加载失败', String(e?.message ?? e))
  }
}

async function createQueue() {
  if (!newName.value.trim()) return
  try {
    await api.createQueue(newName.value.trim())
    newName.value = ''
    toast.success('队列已创建')
    await refresh()
  } catch (e: any) {
    toast.error('创建失败', String(e?.message ?? e))
  }
}

async function pause(q: any, mode: 'gentle' | 'immediate') {
  try {
    await api.pauseQueue(q.id, mode)
    toast.success(mode === 'gentle' ? '已温和暂停' : '已立即暂停')
    await refresh()
  } catch (e: any) {
    toast.error('操作失败', String(e?.message ?? e))
  }
}

async function resume(q: any) {
  try {
    await api.resumeQueue(q.id)
    toast.success('已恢复')
    await refresh()
  } catch (e: any) {
    toast.error('操作失败', String(e?.message ?? e))
  }
}

async function move(q: any, dir: -1 | 1) {
  const ids = queues.value.map((x) => x.id)
  const i = ids.indexOf(q.id)
  const j = i + dir
  if (j < 0 || j >= ids.length) return
  ;[ids[i], ids[j]] = [ids[j], ids[i]]
  await api.reorderQueues(ids)
  await refresh()
}

function removeQueue(q: any) {
  dialog.warning({
    title: '删除队列',
    content: `仅允许删除空队列（不含任何任务）。确定删除「${q.name}」？`,
    positiveText: '删除',
    onPositiveClick: async () => {
      try {
        await api.deleteQueue(q.id)
        toast.success('已删除')
        await refresh()
      } catch (e: any) {
        toast.error('删除失败', String(e?.message ?? e))
      }
    },
  })
}

function clearPending(q: any) {
  dialog.warning({
    title: '清空排队任务',
    content: `将删除队列「${q.name}」中所有 pending 任务（记录级删除，不删文件）。运行中/已暂停任务不受影响。`,
    positiveText: '清空',
    onPositiveClick: async () => {
      try {
        const r = await api.clearQueuePending(q.id)
        toast.success(`已清空 ${r.cleared} 个任务`)
        await refresh()
      } catch (e: any) {
        toast.error('清空失败', String(e?.message ?? e))
      }
    },
  })
}

usePagePolling(refresh, 5000)

onMounted(() => {
  refresh()
})
</script>
