<template>
  <n-card title="工作台 · 新建反推任务" bordered>
    <n-space vertical :size="14">
      <n-card size="small" title="① 选择图片 / 视频">
        <n-tabs v-model:value="activeTab" type="segment" size="small" display-directive="show">
          <n-tab-pane name="image" tab="图片反推">
            <n-upload multiple :default-upload="false" list-type="image-card"
                      accept="image/*" @update:file-list="onFileList">
              <n-button>点击选择 / 拖拽到此处</n-button>
            </n-upload>
            <span class="muted">已选 {{ files.length }} 张；提交时上传并按 hash 去重</span>
          </n-tab-pane>
          <n-tab-pane name="video" tab="视频反推（3B 多图帧）">
            <VideoTaskPanel :source-id="selectedModel" @pick-source="onVideoPickSource" />
          </n-tab-pane>
        </n-tabs>
      </n-card>

      <n-card size="small" title="② 选择来源与模型（四类来源）">
        <n-space vertical :size="8">
          <n-space align="center" :size="12" style="flex-wrap: wrap;">
            <n-select v-model:value="selectedSourceKind" :options="sourceKindOptions"
                      placeholder="来源" style="min-width: 180px;" />
            <n-select v-model:value="selectedModel" :options="modelOptions"
                      filterable placeholder="选择反推模型" style="min-width: 320px;"
                      @update:value="onModelChange" />
            <n-checkbox v-if="isIntegrated" v-model:checked="showMock">显示 mock 模型</n-checkbox>
            <n-button size="tiny" @click="refreshSources">刷新来源</n-button>
            <n-checkbox v-model:checked="showSourceExplain">计数怎么来的</n-checkbox>
          </n-space>
          <n-alert v-if="showSourceExplain" type="info" :show-icon="false">
            <div v-for="(text, k) in sourceExplain?.derivation || {}" :key="k" class="muted">
              <strong>{{ k }}（{{ sourceExplain?.counts?.[k] ?? 0 }}）</strong>：{{ text }}
            </div>
            <div class="muted" style="margin-top: 4px;">{{ sourceExplain?.note }}</div>
          </n-alert>
          <n-space v-if="isIntegrated && manifestInfo" :size="8">
            <n-tag size="small">{{ manifestInfo.category }}</n-tag>
            <n-tag size="small">batch ≤ {{ manifestInfo.max_batch }}</n-tag>
            <n-tag size="small">{{ manifestInfo.preferred_backend }}</n-tag>
            <n-tag v-if="manifestInfo.conda_env_name" size="small">
              env: {{ manifestInfo.conda_env_name }}
            </n-tag>
          </n-space>
          <template v-if="!isIntegrated && sourceInfo">
            <n-space :size="6" style="flex-wrap: wrap;">
              <n-tag size="small" type="info">{{ sourceInfo.adapter }}</n-tag>
              <n-tag size="small">{{ sourceInfo.model_id }}</n-tag>
              <n-tag v-if="sourceInfo.capabilities?.multi_image" size="small">多图可用</n-tag>
              <n-tag v-if="sourceInfo.needs_provider" size="small" type="warning">
                尚未注册 Provider
              </n-tag>
            </n-space>
            <div class="muted">{{ sourceInfo.note }}</div>
            <n-alert v-if="sourceInfo.needs_provider" type="warning" :show-icon="false">
              该本地模型需到「服务与下载」/「Provider」页注册为 Provider 后，
              才能用于云端/本地 API 反推。
            </n-alert>
            <n-space :size="8" align="center" style="flex-wrap: wrap;">
              <n-input-number v-model:value="apiParams.output_limit" :min="1"
                              placeholder="输出长度上限（规范化键）" style="width: 210px;" />
              <n-input-number v-model:value="apiParams.temperature" :min="0" :max="2"
                              :step="0.1" placeholder="temperature" style="width: 160px;" />
              <n-input v-model:value="extensionsText" placeholder='扩展字段 JSON（可留空）'
                       style="width: 260px;" />
              <n-button size="tiny" @click="previewContract">预览提交契约</n-button>
            </n-space>
            <pre v-if="contractPreview" class="health">{{ JSON.stringify(contractPreview, null, 2) }}</pre>
          </template>
        </n-space>
      </n-card>

      <n-card size="small" :title="isIntegrated ? '③ 参数（留空使用模型默认值）' : '③ 参数（按来源序列化）'">
        <n-alert v-if="!isIntegrated" type="info" :show-icon="false">
          云端 / 本地模型服务 API 使用规范化键与后端别名，参数在 ② 里填写并可预览提交契约；
          集成本地模型的 SchemaForm 不用于外部服务。
        </n-alert>
        <n-spin v-else :show="loadingSchemas">
          <SchemaForm v-if="selectedModel" :schema="paramsSchema" v-model="paramsModel" />
          <template v-if="selectedModel">
            <n-divider title-placement="left">解码参数</n-divider>
            <SchemaForm :schema="decodeSchema" v-model="decodeModel" />
          </template>
        </n-spin>
        <n-form-item v-if="maxBatch > 1" label="batch_size"
                     label-placement="left" :label-width="120" style="margin-top: 8px;">
          <n-input-number v-model:value="batchSize" :min="1" :max="maxBatch"
                          style="max-width: 160px;" />
        </n-form-item>
      </n-card>

      <n-card size="small" title="④ 选择队列">
        <n-space align="center" :size="10" wrap>
          <n-select v-model:value="selectedQueue" :options="queueOptions"
                    placeholder="选择目标队列" style="min-width: 280px;" />
          <n-button size="small" @click="refreshQueues">刷新队列</n-button>
          <n-input v-model:value="newQueueName" size="small" placeholder="新队列名称"
                   style="width: 180px;" @keyup.enter="createQueue" />
          <n-button size="small" @click="createQueue">新建队列</n-button>
        </n-space>
        <p class="muted" style="margin: 8px 0 0;">
          任务进入所选队列；调度器全局串行、按队列状态与任务优先级挑选下一个任务。
          暂停中的队列会先排队，恢复后自动执行。
        </p>
        <p v-if="!isIntegrated" class="muted">
          云端 / 本地 API 反推不走本地队列调度器，④ 可不选；结果直接写回条目版本快照。
        </p>
      </n-card>

      <n-space align="center">
        <n-button type="primary" :disabled="!canSubmit" :loading="submitting" @click="submit">
          {{ isIntegrated ? '提交任务' : '提交云端 / 本地 API 反推' }}
        </n-button>
        <n-text depth="3">
          {{ isIntegrated ? '进度与结果预览见「系统」页事件流与「任务」页。' : '结果在下方直接展示，并写入 generations / 版本快照。' }}
        </n-text>
      </n-space>

      <n-card v-if="visionResult" size="small" title="云端 / 本地 API 反推结果">
        <n-space vertical :size="6">
          <n-space :size="6" style="flex-wrap: wrap;">
            <n-tag size="small" :type="visionResult.ok ? 'success' : 'error'">
              {{ visionResult.ok ? '成功' : (visionResult.error_code || '失败') }}
            </n-tag>
            <n-tag size="small">{{ visionResult.mode }}</n-tag>
            <n-tag size="small">{{ visionResult.image_mode }}</n-tag>
            <n-tag size="small">{{ visionResult.source?.source_kind }}</n-tag>
            <n-tag v-if="visionResult.version" size="small" type="info">
              版本快照 v{{ visionResult.version.version_no }}
            </n-tag>
          </n-space>
          <div v-if="visionResult.text" class="result-text">{{ visionResult.text }}</div>
          <div v-if="visionResult.error_message" class="muted">{{ visionResult.error_message }}</div>
          <div v-for="(w, i) in visionResult.warnings || []" :key="i" class="muted">⚠ {{ w }}</div>
        </n-space>
      </n-card>
    </n-space>
  </n-card>
</template>

<script setup lang="ts">
import type { UploadFileInfo } from 'naive-ui'
import {
  NAlert, NButton, NCard, NCheckbox, NDivider, NFormItem, NInput, NInputNumber,
  NSelect, NSpace, NSpin, NTabPane, NTabs, NTag, NText, NUpload,
} from 'naive-ui'
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '@/api/client'
import { toast } from '@/api/toast'
import { useAppStore } from '@/stores/app'
import VideoTaskPanel from '@/components/VideoTaskPanel.vue'
import SchemaForm from '@/components/SchemaForm/SchemaForm.vue'
import { schemaDefaults } from '@/components/SchemaForm/defaults'

void (null as unknown as UploadFileInfo)  // 类型占位，避免未使用告警

// v30：草稿状态与 ① tab 在任何 watch 注册之前声明，消除后置 let 的时序隐患
const store = useAppStore()
let draftTimer: ReturnType<typeof setTimeout> | null = null
let restoring = true
// v33：① 视频面板选择来源回写 ② 时，跳过「切来源清空模型」的 watch
let suppressSourceWatch = false
const activeTab = ref<'image' | 'video'>('image')

const files = ref<File[]>([])
function onFileList(data: any) {
  const list: any[] = Array.isArray(data) ? data : (data?.fileList ?? [])
  files.value = list.map((i) => i.file as File).filter(Boolean)
}

const models = ref<any[]>([])
const showMock = ref(false)
const selectedModel = ref<string | null>(null)
const manifestInfo = ref<any>(null)

// v25：② 四类来源（integrated / ollama / llama_cpp / cloud）
const sources = ref<any>({ items: [], source_kinds: [], by_source: {} })
const sourceExplain = ref<any>(null)
const showSourceExplain = ref(false)
const selectedSourceKind = ref<string>('integrated')
const sourceInfo = ref<any>(null)
const apiParams = ref<any>({ output_limit: null, temperature: null })
const extensionsText = ref('')
const contractPreview = ref<any>(null)
const visionResult = ref<any>(null)
const isIntegrated = computed(() => selectedSourceKind.value === 'integrated')
const sourceKindOptions = computed(() =>
  (sources.value.source_kinds || ['integrated']).map((k: string) => ({
    label: `${k}（${(sources.value.by_source?.[k] || []).length}）`, value: k,
  })),
)

const modelOptions = computed(() => {
  if (isIntegrated.value) {
    return models.value
      .filter((m) => (showMock.value ? true : !!m.manifest))
      .map((m) => ({
        label: `${m.model_id}${m.manifest ? ` · ${m.manifest.category}` : ' · mock'}`,
        value: m.model_id,
      }))
  }
  return (sources.value.items || [])
    .filter((x: any) => x.source_kind === selectedSourceKind.value)
    .map((x: any) => ({ label: `${x.label}${x.needs_provider ? ' · 需注册' : ''}`,
                        value: x.id }))
})

watch(selectedSourceKind, () => {
  if (restoring || suppressSourceWatch) return
  selectedModel.value = null
  sourceInfo.value = null
  manifestInfo.value = null
  paramsSchema.value = null
  decodeSchema.value = null
  contractPreview.value = null
  visionResult.value = null
})

/** v33：① 视频面板选中来源后同步 ②，保持两处选择一致（② integrated 用裸 model_id）。 */
async function onVideoPickSource(id: string) {
  const kind = id.split(':')[0] || 'integrated'
  const model = kind === 'integrated' ? id.replace(/^integrated:/, '') : id
  suppressSourceWatch = true
  try {
    selectedSourceKind.value = kind
    selectedModel.value = model
    await onModelChange(model)
  } catch (e: any) {
    toast.error('同步 ② 来源失败', String(e?.message ?? e))
  } finally {
    // watch 默认 flush:'pre'，同一 tick 内复位即可
    suppressSourceWatch = false
  }
}

async function refreshSources() {
  try {
    sources.value = await api.listModelSources()
    try { sourceExplain.value = await api.explainModelSources() }
    catch { sourceExplain.value = null }
    if (!sourceKindOptions.value.some((o: any) => o.value === selectedSourceKind.value)) {
      selectedSourceKind.value = 'integrated'
    }
  } catch (e: any) {
    toast.error('来源清单加载失败', String(e?.message ?? e))
  }
}

function apiParamsBody(): Record<string, any> {
  const p: Record<string, any> = {}
  if (apiParams.value.output_limit != null) p.output_limit = apiParams.value.output_limit
  if (apiParams.value.temperature != null) p.temperature = apiParams.value.temperature
  return p
}
function extensionsBody(): Record<string, any> {
  try {
    const v = JSON.parse(extensionsText.value.trim() || '{}')
    return v && typeof v === 'object' && !Array.isArray(v) ? v : {}
  } catch { return {} }
}
async function previewContract() {
  if (!selectedModel.value) return
  try {
    contractPreview.value = await api.serializeSourceParams({
      source_id: selectedModel.value, params: apiParamsBody(),
      extensions: extensionsBody(),
    })
  } catch (e: any) {
    toast.error('提交契约预览失败', String(e?.message ?? e))
  }
}

const paramsSchema = ref<any>(null)
const decodeSchema = ref<any>(null)
const paramsModel = ref<Record<string, any>>({})
const decodeModel = ref<Record<string, any>>({})
const loadingSchemas = ref(false)
const maxBatch = ref(1)
const batchSize = ref(1)

async function onModelChange(id: string) {
  contractPreview.value = null
  visionResult.value = null
  if (!isIntegrated.value) {
    manifestInfo.value = null
    sourceInfo.value = (sources.value.items || []).find((x: any) => x.id === id) || null
    paramsSchema.value = null
    decodeSchema.value = null
    return
  }
  sourceInfo.value = null
  const m = models.value.find((x) => x.model_id === id)
  manifestInfo.value = m?.manifest ?? null
  paramsSchema.value = null
  decodeSchema.value = null
  paramsModel.value = {}
  decodeModel.value = {}
  maxBatch.value = m?.manifest?.max_batch ?? 1
  batchSize.value = 1
  if (!m?.manifest) return
  loadingSchemas.value = true
  try {
    const s = await api.getModelSchemas(id)
    paramsSchema.value = s.params
    decodeSchema.value = s.decode
    paramsModel.value = schemaDefaults(s.params)
    decodeModel.value = schemaDefaults(s.decode)
  } catch (e: any) {
    toast.error('Schema 加载失败', String(e?.message ?? e))
  } finally {
    loadingSchemas.value = false
  }
}

// ---- 队列选择（v11：不再固定取第一个队列）----
const queues = ref<any[]>([])
const selectedQueue = ref<string | null>(null)
const newQueueName = ref('')

const queueStateText = (s: string) =>
  ({ active: '运行中', paused_gentle: '已暂停(温和)', paused_immediate: '已暂停(立即)' }[s] ?? s)

const queueOptions = computed(() =>
  queues.value.map((q) => ({
    label: `${q.name} · ${queueStateText(q.state)}`,
    value: q.id,
  })),
)

async function refreshQueues(keepSelection = true) {
  try {
    const list = await api.listQueues()
    queues.value = list
    const stillThere = keepSelection && list.some((q: any) => q.id === selectedQueue.value)
    if (!stillThere) {
      // 默认选中第一个运行中队列；全是暂停队列时退而选第一个
      const active = list.find((q: any) => q.state === 'active')
      selectedQueue.value = (active ?? list[0])?.id ?? null
    }
  } catch (e: any) {
    toast.error('队列加载失败', String(e?.message ?? e))
  }
}

async function createQueue() {
  const name = newQueueName.value.trim()
  if (!name) return
  try {
    const q = await api.createQueue(name)
    newQueueName.value = ''
    await refreshQueues(false)
    selectedQueue.value = q.id
    toast.success(`队列「${name}」已创建并选中`)
  } catch (e: any) {
    toast.error('创建失败', String(e?.message ?? e))
  }
}

/** 提交前校验所选队列仍存在；仅在一个队列都没有时兜底创建（保留旧版行为）。 */
async function ensureQueue(): Promise<string> {
  const list = await api.listQueues()
  queues.value = list
  // 保留用户当前选择，不因刷新而重置；队列被删时才回落到默认项
  if (selectedQueue.value && list.some((q: any) => q.id === selectedQueue.value)) {
    return selectedQueue.value
  }
  if (!list.length) {
    const q = await api.createQueue('默认队列')
    queues.value = await api.listQueues()
    selectedQueue.value = q.id
    return q.id
  }
  const active = list.find((q: any) => q.state === 'active')
  selectedQueue.value = (active ?? list[0]).id
  return selectedQueue.value
}

const canSubmit = computed(() =>
  !!selectedModel.value && files.value.length > 0 &&
  (isIntegrated.value ? !!selectedQueue.value : true))
const submitting = ref(false)

async function submit() {
  if (!selectedModel.value) return
  submitting.value = true
  try {
    if (!isIntegrated.value) {
      const uploaded = await api.uploadFiles(files.value)
      visionResult.value = await api.runVisionSource({
        source_id: selectedModel.value,
        image_paths: uploaded.map((x) => x.path),
        params: apiParamsBody(), extensions: extensionsBody(),
      })
      const r = visionResult.value
      if (r.ok) toast.success(`反推完成（${r.mode} · ${r.image_count} 图）`)
      else toast.error(`${r.error_code || '反推失败'}：${r.error_message || ''}`)
      return
    }
    const qid = await ensureQueue()
    const qname = queues.value.find((q) => q.id === qid)?.name ?? qid.slice(0, 8)
    const results = await api.uploadFiles(files.value)
    const hashes = results.map((r) => r.hash)
    const params = { ...paramsModel.value, ...decodeModel.value }
    const res = await api.createTask({
      queue_id: qid,
      model_id: selectedModel.value,
      image_hashes: hashes,
      batch_size: batchSize.value,
      params,
    })
    toast.success(`已提交到「${qname}」：${res.task_id.slice(0, 8)}…（${res.items} 张，batch ${res.batch_size}）`)
  } catch (e: any) {
    toast.error('提交失败', String(e?.message ?? e))
  } finally {
    submitting.value = false
  }
}

// ---- v28/v30：表单草稿持久化（服务端 settings.ui.drafts，不含密钥/文件）----
function saveDraft() {
  const s: any = store.settings
  if (restoring || !s || s.ui?.remember_drafts === false) return
  if (draftTimer) clearTimeout(draftTimer)
  draftTimer = setTimeout(async () => {
    try {
      await api.updateSettings({ ui: { drafts: { workbench: {
        source_kind: selectedSourceKind.value, model_id: selectedModel.value,
        queue_id: selectedQueue.value, show_mock: showMock.value,
        batch_size: batchSize.value, api_params: apiParams.value,
        extensions_text: extensionsText.value, active_tab: activeTab.value,
      } } } })
    } catch { /* 草稿写失败不打断提交流程 */ }
  }, 400)
}

watch([selectedSourceKind, selectedModel, selectedQueue, showMock, batchSize,
       apiParams, extensionsText, activeTab], saveDraft, { deep: true, flush: 'post' })

// v30：来源/清单变化后，若当前模型已不在新选项里就清空，避免两个下拉状态错配
watch(modelOptions, (opts) => {
  if (restoring || !selectedModel.value) return
  if (!opts.some((o: any) => o.value === selectedModel.value)) {
    selectedModel.value = null
    sourceInfo.value = null
    manifestInfo.value = null
    paramsSchema.value = null
    decodeSchema.value = null
  }
})

async function restoreDraft() {
  const d: any = store.settings?.ui?.drafts?.workbench
  if (!d || typeof d !== 'object') return
  if (typeof d.source_kind === 'string' &&
      (d.source_kind === 'integrated' || (sources.value.by_source?.[d.source_kind] || []).length)) {
    selectedSourceKind.value = d.source_kind
  }
  if (typeof d.show_mock === 'boolean') showMock.value = d.show_mock
  if (typeof d.batch_size === 'number' && d.batch_size >= 1) batchSize.value = d.batch_size
  if (d.api_params && typeof d.api_params === 'object') {
    apiParams.value = { output_limit: d.api_params.output_limit ?? null,
                        temperature: d.api_params.temperature ?? null }
  }
  if (typeof d.extensions_text === 'string') extensionsText.value = d.extensions_text
  if (d.active_tab === 'image' || d.active_tab === 'video') activeTab.value = d.active_tab
  // 模型/队列要等清单加载完再校验，避免恢复到已删除的 id
  if (typeof d.model_id === 'string') {
    const ok = isIntegrated.value
      ? models.value.some((m: any) => m.model_id === d.model_id)
      : (sources.value.items || []).some((x: any) => x.id === d.model_id)
    if (ok) {
      selectedModel.value = d.model_id
      await onModelChange(d.model_id)
    }
  }
  if (typeof d.queue_id === 'string' && queues.value.some((q: any) => q.id === d.queue_id)) {
    selectedQueue.value = d.queue_id
  }
}

onMounted(async () => {
  try {
    const res = await api.listModels()
    models.value = res.models
  } catch (e: any) {
    toast.error('模型列表加载失败', String(e?.message ?? e))
  }
  try {
    await refreshSources()
    await refreshQueues(false)
    await restoreDraft()
  } catch (e) {
    console.warn('[WorkbenchView] 初始化未完全成功', e)
  } finally { restoring = false }
})
</script>
