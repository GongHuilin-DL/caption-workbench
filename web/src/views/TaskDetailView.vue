<template>
  <n-card :title="`任务 ${taskId.slice(0, 8)}…`" bordered>
    <n-spin :show="!data">
      <template v-if="data">
        <n-descriptions :column="3" size="small" bordered>
          <n-descriptions-item label="状态">{{ data.status }}</n-descriptions-item>
          <n-descriptions-item label="模型">{{ data.model_id }}</n-descriptions-item>
          <n-descriptions-item label="后端">{{ data.backend ?? '-' }}</n-descriptions-item>
          <n-descriptions-item label="batch">{{ batch }}</n-descriptions-item>
          <n-descriptions-item label="seed">{{ data.seed ?? '-' }}</n-descriptions-item>
          <n-descriptions-item label="耗时">
            {{ data.duration_ms != null ? `${(data.duration_ms / 1000).toFixed(1)}s` : '-' }}
          </n-descriptions-item>
          <n-descriptions-item label="显存峰值">
            {{ data.vram_peak_mb ?? '-' }} MB
          </n-descriptions-item>
          <n-descriptions-item label="错误">{{ data.error_code ?? '-' }}</n-descriptions-item>
          <n-descriptions-item label="复现自">
            {{ data.rerun_of_task_id ? data.rerun_of_task_id.slice(0, 8) + '…' : '-' }}
          </n-descriptions-item>
        </n-descriptions>

        <n-space style="margin-top: 12px;" :size="8">
          <n-button size="small" :disabled="!['pending', 'running'].includes(data.status)"
                    @click="act('cancel')">取消</n-button>
          <n-button size="small" :disabled="data.status !== 'pending'"
                    @click="act('top')">置顶</n-button>
          <n-button size="small" :disabled="data.status === 'running'"
                    @click="act('rerun')">重跑（按快照复现）</n-button>
          <n-button size="small" type="error" :disabled="data.status === 'running'"
                    @click="confirmDelete">删除</n-button>
          <n-button size="small" @click="load">刷新</n-button>
        </n-space>

        <n-divider title-placement="left">参数快照（用户 / 默认 / 生效）</n-divider>
        <n-collapse>
          <n-collapse-item title="展开查看" name="p">
            <pre v-for="sec in paramSections" :key="sec.label" class="health">{{ sec.label }}：
{{ sec.text }}</pre>
          </n-collapse-item>
        </n-collapse>

        <n-divider title-placement="left">条目（{{ items.length }}）</n-divider>
        <n-list bordered>
          <n-list-item v-for="it in items" :key="it.id">
            <n-space justify="space-between" align="center">
              <n-space align="center" :size="8">
                <n-tag size="small">#{{ it.idx }}</n-tag>
                <n-tag size="small" :type="it.status === 'succeeded' ? 'success'
                  : it.status === 'failed' ? 'error' : 'default'">{{ it.status }}</n-tag>
                <span class="mono">{{ it.source_ref }}</span>
              </n-space>
              <n-button size="tiny" @click="router.push(`/items/${it.id}`)">条目详情 / 结果</n-button>
            </n-space>
          </n-list-item>
        </n-list>
      </template>
    </n-spin>
  </n-card>
</template>

<script setup lang="ts">
import { useDialog } from 'naive-ui'
import {
  NButton, NCard, NCollapse, NCollapseItem, NDescriptions, NDescriptionsItem,
  NDivider, NList, NListItem, NSpace, NSpin, NTag,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { usePagePolling } from '@/composables/pagePolling'
import { api } from '@/api/client'
import { toast } from '@/api/toast'

const route = useRoute()
const router = useRouter()
const dialog = useDialog()
const taskId = computed(() => String(route.params.id))
const data = ref<any>(null)

const items = computed<any[]>(() => data.value?.items ?? [])
const batch = computed(() => {
  try {
    return String(JSON.parse(data.value?.effective_params_json || '{}').batch_size ?? '-')
  } catch {
    return '-'
  }
})
const paramSections = computed(() => {
  const d = data.value
  if (!d) return []
  const parse = (s: string | null) => {
    try {
      return JSON.stringify(JSON.parse(s || '{}'), null, 2)
    } catch {
      return s || '{}'
    }
  }
  return [
    { label: '用户参数', text: parse(d.user_params_json) },
    { label: '默认参数', text: parse(d.default_params_json) },
    { label: '生效参数', text: parse(d.effective_params_json) },
  ]
})

async function load() {
  try {
    data.value = await api.getTask(taskId.value)
  } catch (e: any) {
    toast.error('任务加载失败', String(e?.message ?? e))
  }
}

async function act(action: 'cancel' | 'top' | 'rerun') {
  try {
    if (action === 'cancel') {
      await api.cancelTask(taskId.value)
      toast.success('已请求取消')
    }
    if (action === 'top') {
      await api.topTask(taskId.value)
      toast.success('已置顶（不抢占运行中）')
    }
    if (action === 'rerun') {
      const r = await api.rerunTask(taskId.value)
      toast.success(`复现任务 ${r.task_id.slice(0, 8)}… 已创建`)
      router.push(`/tasks/${r.task_id}`)
      return
    }
    await load()
  } catch (e: any) {
    toast.error(`${action} 失败`, String(e?.message ?? e))
  }
}

function confirmDelete() {
  dialog.warning({
    title: '删除任务',
    content: '将删除任务及其条目与版本记录；图片文件默认保留（引用计数保护）。',
    positiveText: '仅删记录',
    negativeText: '删记录并删文件',
    onPositiveClick: async () => {
      const r = await api.deleteTask(taskId.value, false)
      toast.success(`已删除；文件删除 ${r.files_deleted.length} / 保留 ${r.files_retained.length}`)
      router.push('/tasks')
    },
    onNegativeClick: async () => {
      const r = await api.deleteTask(taskId.value, true)
      toast.success(`已删除；文件删除 ${r.files_deleted.length} / 保留 ${r.files_retained.length}`)
      router.push('/tasks')
    },
  })
}

usePagePolling(load, 5000)

onMounted(() => {
  load()
})
</script>
