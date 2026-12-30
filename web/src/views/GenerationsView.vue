<template>
  <n-card title="生成与加工" bordered>
    <n-space vertical :size="14">
      <n-alert type="info" :show-icon="false">
        来源选择器（raw / normalized / rendered / user_edits）→ 复制 / 翻译 / LLM 加工 →
        结果自动关联回条目；异步任务轮询 15s、不重复提交，task_id 与结果链接 24h 有效。
      </n-alert>

      <n-grid :cols="2" :x-gap="12" responsive="screen" cols="1 m:2">
        <n-gi>
          <n-card size="small" title="① 来源与加工">
            <n-space vertical :size="8">
              <n-space :size="8" align="center" style="flex-wrap: wrap;">
                <n-input v-model:value="itemId" placeholder="条目 ID" style="width: 240px;" />
                <n-button size="small" @click="loadSources">读取来源</n-button>
              </n-space>
              <n-space :size="8" align="center" style="flex-wrap: wrap;">
                <n-select v-model:value="layer" :options="layerOptions" style="width: 170px;" />
                <n-select v-model:value="versionId" :options="versionOptions"
                          clearable style="width: 220px;" />
              </n-space>
              <div v-if="resolved" class="result-text">{{ resolved.text }}</div>
              <n-space :size="6" style="flex-wrap: wrap;">
                <n-button size="small" type="primary" :disabled="!itemId" @click="doCopy">复制</n-button>
                <n-button size="small" :disabled="!itemId" @click="doTranslate">翻译</n-button>
                <n-select v-model:value="instrKey" :options="instrOptions" style="width: 130px;" />
                <n-button size="small" :disabled="!itemId" @click="doLlm">LLM 加工</n-button>
              </n-space>
              <div v-if="lastResult" class="muted">
                {{ lastResult.generation_id }} · {{ lastResult.text?.slice(0, 120) }}
                <n-tag v-if="lastResult.degraded" size="tiny" type="warning">降级</n-tag>
              </div>
            </n-space>
          </n-card>

          <n-card size="small" title="② 异步生成（万相/即梦/ComfyUI）">
            <n-space vertical :size="8">
              <n-select v-model:value="asyncProvider" :options="providerOptions"
                        placeholder="选择 async_task/comfyui Provider" style="width: 100%;" />
              <n-input v-model:value="asyncPrompt" type="textarea" :rows="2"
                       placeholder="生成提示词（同参数未终态任务不会重复提交）" />
              <n-select v-model:value="storagePolicy" :options="policyOptions"
                        style="width: 220px;" />
              <n-space :size="6">
                <n-button size="small" type="primary" :disabled="!itemId || !asyncProvider"
                          @click="doSubmitAsync">提交</n-button>
                <n-button size="small" :disabled="!selected" @click="doPoll">轮询一次</n-button>
              </n-space>
              <div v-if="asyncResult" class="muted">
                {{ asyncResult.reused ? '复用已有任务' : '新提交' }} ·
                {{ asyncResult.remote_task_id }} · 过期 {{ fmtTs(asyncResult.expires_at) }}
              </div>
            </n-space>
          </n-card>
        </n-gi>
        <n-gi>
          <n-card size="small" title="③ 生成任务与存储策略">
            <n-space :size="8" style="margin-bottom: 6px;">
              <n-button size="small" @click="refresh">刷新</n-button>
              <n-tag size="small">{{ list.items?.length || 0 }} 条</n-tag>
              <n-tag size="small" type="info">24h 有效</n-tag>
            </n-space>
            <n-list bordered style="max-height: 460px; overflow: auto;">
              <n-list-item v-for="g in list.items || []" :key="g.id"
                           class="clickable"
                           :style="g.id === selected ? 'outline: 2px solid var(--cw-primary)' : ''"
                           @click="select(g)">
                <n-space vertical :size="4">
                  <n-space :size="6" align="center" style="flex-wrap: wrap;">
                    <strong>{{ g.kind }}</strong>
                    <n-tag size="tiny" :type="g.status === 'succeeded' ? 'success' :
                                              (g.status === 'failed' || g.status === 'expired' ? 'error' : 'info')">
                      {{ g.status }}
                    </n-tag>
                    <n-tag size="tiny">{{ g.storage_policy }}</n-tag>
                    <n-tag v-if="g.storage_state" size="tiny">{{ g.storage_state }}</n-tag>
                    <span class="muted mono">{{ g.id.slice(0, 8) }}…</span>
                  </n-space>
                  <div v-if="g.output_text" class="muted">{{ g.output_text.slice(0, 100) }}</div>
                  <div v-if="g.remote_task_id" class="muted">task {{ g.remote_task_id }}</div>
                </n-space>
              </n-list-item>
            </n-list>
            <n-card v-if="storage" size="small" style="margin-top: 8px;">
              <n-space vertical :size="4">
                <n-space :size="6" align="center" style="flex-wrap: wrap;">
                  <n-tag size="small" :type="storage.expired ? 'error' : 'info'">
                    {{ storage.storage_state }}
                  </n-tag>
                  <span class="muted">
                    倒计时 {{ storage.seconds_left ?? '-' }}s / {{ storage.ttl_s }}s
                  </span>
                  <n-tag v-if="storage.expired" size="small" type="error">expired</n-tag>
                </n-space>
                <div class="muted">
                  关联与版本仍保留：{{ storage.versions?.length || 0 }} 个版本 ·
                  relations_kept={{ storage.relations_kept }}
                </div>
                <n-space :size="6">
                  <n-button v-if="storage.can_transfer" size="tiny" type="primary"
                            @click="doTransfer">立即转存</n-button>
                  <n-button v-if="selected" size="tiny" @click="doCancel">取消任务</n-button>
                </n-space>
              </n-space>
            </n-card>
          </n-card>
        </n-gi>
      </n-grid>
    </n-space>
  </n-card>
</template>

<script setup lang="ts">
import {
  NAlert, NButton, NCard, NGi, NGrid, NInput, NList, NListItem, NSelect, NSpace, NTag,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import { api } from '@/api/client'
import { toast } from '@/api/toast'

const itemId = ref('')
const layer = ref('rendered')
const versionId = ref<string | null>(null)
const sources = ref<any>({ versions: [], layers: [] })
const resolved = ref<any>(null)
const lastResult = ref<any>(null)
const list = ref<any>({ items: [] })
const selected = ref<string | null>(null)
const storage = ref<any>(null)
const asyncProvider = ref<string | null>(null)
const asyncPrompt = ref('一位穿红裙的女孩慢慢转身，雨夜街角，电影感')
const storagePolicy = ref('always_local')
const asyncResult = ref<any>(null)
const providerOptions = ref<any[]>([])
const instrKey = ref('polish')
const layerOptions = ['raw', 'normalized', 'rendered', 'user_edits']
  .map((x) => ({ label: x, value: x }))
const instrOptions = [
  { label: '润色', value: 'polish' }, { label: '精炼', value: 'condense' },
  { label: '拓展', value: 'expand' }, { label: '丰富', value: 'enrich' },
  { label: '摘要', value: 'summarize' },
]
const policyOptions = ['always_local', 'url_only', 'url_then_local', 'auto']
  .map((x) => ({ label: x, value: x }))
const versionOptions = computed(() => (sources.value.versions || [])
  .map((v: any) => ({ label: `#${v.version_no} · ${v.origin}`, value: v.version_id })))

function fmtTs(ts: number) { return ts ? new Date(ts * 1000).toLocaleString() : '-' }

async function loadSources() {
  if (!itemId.value) return
  try {
    sources.value = await api.getSources(itemId.value)
    versionId.value = sources.value.default_version_id || null
    resolved.value = await api.resolveSource(itemId.value, layer.value,
                                             versionId.value || undefined)
    await refresh()
  } catch (e) { toast.error(String(e)) }
}
async function refresh() {
  list.value = await api.listGenerations({ item_id: itemId.value || undefined })
}
async function select(g: any) {
  selected.value = g.id
  storage.value = await api.generationStorage(g.id)
}
async function doCopy() {
  lastResult.value = await api.copyGeneration({ item_id: itemId.value, layer: layer.value,
                                               version_id: versionId.value })
  await refresh()
}
async function doTranslate() {
  lastResult.value = await api.translateGeneration({ item_id: itemId.value, layer: layer.value,
                                                    target_lang: 'en' })
  await refresh()
}
async function doLlm() {
  lastResult.value = await api.llmGeneration({ item_id: itemId.value, layer: layer.value,
                                               instruction_key: instrKey.value })
  await refresh()
}
async function doSubmitAsync() {
  try {
    asyncResult.value = await api.submitAsync({
      item_id: itemId.value, provider_id: asyncProvider.value,
      prompt: asyncPrompt.value, storage_policy: storagePolicy.value,
    })
    await refresh()
    if (!asyncResult.value.ok) toast.error(asyncResult.value.error_code || '提交失败')
  } catch (e) { toast.error(String(e)) }
}
async function doPoll() {
  if (!selected.value) return
  const r = await api.pollGeneration(selected.value)
  await refresh()
  if (selected.value) storage.value = await api.generationStorage(selected.value)
  toast.info(r.skipped ? (r.reason || '已跳过') : `状态 ${r.status || r.error_code}`)
}
async function doTransfer() {
  if (!selected.value) return
  const r = await api.transferGeneration(selected.value)
  await refresh()
  storage.value = await api.generationStorage(selected.value)
  toast.success(r.storage_state === 'local' ? '已转存为本地资产' : '已发起转存')
}
async function doCancel() {
  if (!selected.value) return
  await api.cancelGeneration(selected.value)
  await refresh()
}

onMounted(async () => {
  await refresh()
  try {
    const rows = await api.listProviders()
    providerOptions.value = (rows || [])
      .filter((p: any) => p.adapter === 'async_task' || p.adapter === 'comfyui')
      .map((p: any) => ({ label: `${p.name} · ${p.adapter}`, value: p.id }))
  } catch { /* 后端未连接时列表为空 */ }
})
</script>
