<template>
  <n-space vertical :size="12">
    <n-alert type="info" :show-icon="false">
      视频反推 P0：FFmpeg 抽帧 → Qwen2.5-VL-3B 多图消息 → 分段局部描述 → 文本 LLM 归并。
      8 帧 / 1 FPS / max_pixels=401408 / max_new_tokens=512 为 8GB 安全阀；不新增 conda 环境。
    </n-alert>

    <n-space :size="8" align="center" style="flex-wrap: wrap;">
      <n-upload :default-upload="false" :max="1" accept="video/*"
                @update:file-list="onFileList">
        <n-button size="small">选择视频</n-button>
      </n-upload>
      <span class="muted">{{ videoFile ? videoFile.name : '未选择视频' }}</span>
      <n-button size="small" :disabled="!videoFile || uploading" :loading="uploading"
                @click="doUpload">上传并探测</n-button>
      <n-tag v-if="probe" size="small" type="success">
        {{ probe.duration }}s · {{ probe.fps }}fps · {{ probe.width }}×{{ probe.height }} · {{ probe.codec }}
      </n-tag>
      <n-tag v-if="probe?.segments?.length" size="small">
        建议分 {{ probe.segments.length }} 段（30s/段）
      </n-tag>
    </n-space>

    <n-grid :cols="4" :x-gap="8" :y-gap="8" responsive="screen" cols="1 s:2 m:4">
      <n-gi>
        <n-form-item label="抽帧策略" label-placement="left" :label-width="80">
          <n-select v-model:value="opts.strategy" :options="strategyOptions" size="small" />
        </n-form-item>
      </n-gi>
      <n-gi>
        <n-form-item label="FPS" label-placement="left" :label-width="60">
          <n-input-number v-model:value="opts.fps" :min="0.1" :max="8" :step="0.5" size="small" />
        </n-form-item>
      </n-gi>
      <n-gi>
        <n-form-item label="最大帧数" label-placement="left" :label-width="80">
          <n-select v-model:value="opts.max_frames" :options="maxFramesChoices" size="small" />
        </n-form-item>
      </n-gi>
      <n-gi>
        <n-form-item label="max_pixels" label-placement="left" :label-width="90">
          <n-input-number v-model:value="opts.max_pixels" :min="784" :max="1003520"
                          :step="784" size="small" />
        </n-form-item>
      </n-gi>
    </n-grid>
    <n-space v-if="opts.strategy === 'scene_transnet'" :size="8" align="center" style="flex-wrap: wrap;">
      <span class="muted">ORT 执行提供器</span>
      <n-select v-model:value="opts.ort_ep" :options="ortEpChoices" size="small"
                style="min-width: 260px;" />
      <span class="muted">权重需先运行 download_video_models.py --model transnet_v2；运行时不联网下载</span>
    </n-space>
    <p class="muted" style="margin: 0;">
      max_pixels 是总像素（宽×高）不是宽或高。最大帧数是用户最终上限：候选帧不足时全部保留，
      超出则按首/中/尾 + 去重 + 跳过渐变转场选到该档位；档位过高若导致 OOM/offload，请自行调低。
    </p>
    <div v-if="toolsInfo?.detectors" class="muted" style="font-size: 12px;">
      检测器状态：scenedetect {{ toolsInfo.detectors.scenedetect ? '✓' : '✗' }} ·
      cv2 {{ toolsInfo.detectors.cv2 ? '✓' : '✗' }} ·
      onnxruntime {{ toolsInfo.detectors.onnxruntime ? '✓' : '✗' }} ·
      ORT 权重 {{ toolsInfo.detectors.ort_weight ? '✓' : '✗' }}
    </div>
    <div v-if="strategyInfo" class="muted" style="font-size: 12px;">
      <strong>{{ opts.strategy }}</strong>：{{ strategyInfo[opts.strategy]?.principle }}
      <span v-if="strategyInfo[opts.strategy]?.vf">（ffmpeg 滤镜 <code>{{ strategyInfo[opts.strategy].vf }}</code>）</span>
      <div>{{ timestampSource }}</div>
    </div>

    <n-space :size="8" align="center" style="flex-wrap: wrap;">
      <n-select v-model:value="videoSourceKind" :options="sourceKindOptions"
                placeholder="来源" style="min-width: 170px;" size="small" />
      <n-select v-model:value="videoSourceId" :options="videoModelOptions" filterable
                placeholder="选择反推模型" style="min-width: 320px;" size="small"
                @update:value="(v: string) => pickSource(v)" />
      <n-select v-if="videoRoute === 'scheduler'" v-model:value="selectedQueue"
                :options="queueOptions" placeholder="选择队列"
                style="min-width: 200px;" size="small" />
      <n-tag size="small" :type="videoRoute === 'scheduler' ? 'success' : 'info'">
        {{ videoRoute === 'scheduler' ? '本地调度器' : '云端 / 本地 API' }}
      </n-tag>
      <n-button size="small" @click="refreshLists">刷新列表</n-button>
      <n-button type="primary" size="small" :disabled="!canSubmit"
                :loading="submitting || apiRunning || segmentApiRunning"
                @click="submit">提交视频任务</n-button>
      <n-button size="small" @click="loadLadder">显存阶梯</n-button>
      <n-checkbox v-model:checked="showModelWhy">为何是这些来源 / 模型</n-checkbox>
      <n-checkbox v-model:checked="showSourceExplain">计数怎么来的</n-checkbox>
    </n-space>
    <n-alert v-if="showSourceExplain" type="info" :show-icon="false">
      <div v-for="(text, k) in sourceExplain?.derivation || {}" :key="k" class="muted">
        <strong>{{ k }}（{{ sourceExplain?.counts?.[k] ?? 0 }}，视频可用 {{ sourceCounts[k] || 0 }}）</strong>：{{ text }}
      </div>
      <div class="muted" style="margin-top: 4px;">{{ sourceExplain?.note }}</div>
    </n-alert>
    <p class="muted" style="margin: 0;">
      ① 与 ② 完全同源的四类来源；选中 integrated 走原任务调度器（队列 + manifest），
      选 ollama / llama_cpp / cloud 走 FFmpeg 抽帧 → 多图消息（逐帧编号 + 时间戳）→ 视觉模型 API，
      提交按钮自动路由。长视频可勾下方「分段局部描述 + 文本 LLM 归并」：
      每段独立抽帧推理，再用文本 LLM 归并，避免 8GB 显存一次送太多帧。
    </p>
    <n-alert v-if="currentSource?.needs_provider" type="warning" :show-icon="false">
      该本地模型需到「服务与下载」/「Provider」页注册为 Provider 后，才能用于 API 反推。
    </n-alert>
    <n-card v-if="segmentApiResult" size="small" title="分段 API 反推 · 文本 LLM 归并结果">
      <n-space vertical :size="6">
        <n-space :size="6" style="flex-wrap: wrap;">
          <n-tag size="small" :type="segmentApiResult.ok ? 'success' : 'error'">
            {{ segmentApiResult.ok ? '成功' : (segmentApiResult.error_code || '失败') }}
          </n-tag>
          <n-tag v-if="segmentApiResult.merge_mode" size="small">{{ segmentApiResult.merge_mode }}</n-tag>
          <n-tag v-if="segmentApiResult.degraded" size="small" type="warning">降级拼接</n-tag>
          <n-tag v-if="segmentApiResult.version_id" size="small" type="info">已写入版本快照</n-tag>
        </n-space>
        <div v-if="segmentApiResult.text" class="result-text">{{ segmentApiResult.text }}</div>
        <div v-for="s in segmentApiResult.segments || []" :key="s.segment_no" class="muted">
          #{{ s.segment_no }} {{ s.start_s }}s-{{ s.end_s }}s（{{ s.frame_count }} 帧）：
          {{ s.local_text || '（' + (s.error_code || '无描述') + '）' }}
        </div>
        <div v-for="(w, i) in segmentApiResult.warnings || []" :key="i" class="muted">⚠ {{ w }}</div>
        <div v-if="segmentApiResult.note" class="muted">{{ segmentApiResult.note }}</div>
      </n-space>
    </n-card>

    <n-alert v-if="showModelWhy" type="info" :show-icon="false">
      <div>视频反推 P0 把 FFmpeg 抽出的多帧组成一条多图消息，因此只放行
        <code>multi_image</code> / <code>vision_video</code> 或 manifest
        <code>video_frames</code> / <code>video.supported</code> 的模型；
        四类来源合计 {{ videoSourceOptions.length }} 个可用。</div>
      <div v-for="s in sourceKindOptions" :key="s.value" class="muted">
        · {{ s.value }}（{{ s.count }}）：{{ s.route === 'scheduler' ? '本地调度器' : '云端 / 本地 API' }}
      </div>
      <div v-for="m in excludedSources" :key="m.id" class="muted">
        · {{ m.label }}：{{ m.reason }}
      </div>
      <div class="muted" style="margin-top: 4px;">{{ modelOptionsCriterion }}</div>
      <div class="muted" style="margin-top: 4px;">{{ routeNote }}</div>
    </n-alert>

    <n-space :size="8" align="center" style="flex-wrap: wrap;">
      <n-checkbox v-model:checked="segmented">分段局部描述 + 文本 LLM 归并</n-checkbox>
      <n-input-number v-if="segmented" v-model:value="segmentSeconds" :min="5" :max="300"
                      :step="5" size="small" style="width: 160px;" />
      <span v-if="segmented" class="muted">秒/段</span>
      <n-select v-if="segmented" v-model:value="mergeProviderId" :options="llmProviders"
                placeholder="归并用文本 LLM（留空则降级拼接）" clearable
                style="min-width: 260px;" size="small" />
      <n-button v-if="segmented" size="small" :disabled="!lastTaskId" :loading="merging"
                @click="doMerge">归并分段描述</n-button>
      <n-button v-if="segmented" size="small" :disabled="!lastTaskId"
                @click="loadTaskSegments">查看分段</n-button>
    </n-space>
    <p v-if="segmented" class="muted" style="margin: 0;">
      勾选后主提交按钮自动按来源路由：integrated 走分段调度任务，
      其余三类走「分段 API 反推 + 归并」。
      工作流：每段抽帧 ≤{{ opts.max_frames }} 帧 → 每段一条局部描述（走本地队列调度器）→
      选择文本 LLM（Ollama qwen2.5:7b / llama3.1:8b / llama.cpp / 云 LLM）把多段描述归并为一段；
      无 LLM 时降级拼接并标 degraded。归并结果写入 generations 与条目版本快照。
    </p>
    <n-space :size="8" align="center" style="flex-wrap: wrap;">
      <n-checkbox v-model:checked="finalize">生成最终视频描述（文本 LLM）</n-checkbox>
      <n-select v-if="finalize" v-model:value="finalizeProviderId" :options="llmProviders"
                placeholder="文本 LLM（留空自动选已启用 Provider）" clearable
                style="min-width: 260px;" size="small" />
      <n-button v-if="finalize" size="small" :disabled="!currentVideoText"
                :loading="finalizing" @click="doFinalize">生成最终描述</n-button>
    </n-space>
    <div v-if="finalize" style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
      <span class="muted">自定义指令</span>
      <n-input v-model:value="finalizeInstruction" size="small" clearable
               placeholder="可选，例如：写成适合 Wan 视频模型的镜头语言"
               style="min-width: 320px; max-width: 560px;" />
    </div>
    <p v-if="finalize" class="muted" style="margin: 0;">
      工作流：多帧视觉模型输出（按时间戳描述）
      → 文本 LLM 整理成一段连贯的最终视频描述 → 写 generations 与条目版本快照。
      勾选后主提交按钮按来源自动带上这一步；也可先用上面的按钮对已有结果单独生成/重试。
      分段归并且已选归并 LLM 时，再勾选本项会对归并结果做第二次加工，请按需使用。
      无可用 LLM 时返回原文并标 degraded，不伪装成模型生成。
    </p>
    <n-card v-if="finalResult" size="small" title="最终视频描述（文本 LLM）">
      <n-space vertical :size="6">
        <n-space :size="6" style="flex-wrap: wrap;">
          <n-tag size="small" :type="finalResult.degraded ? 'warning' : 'success'">
            {{ finalResult.mode }}{{ finalResult.degraded ? ' · 降级原文' : '' }}
          </n-tag>
          <n-tag v-if="finalResult.version_id" size="small" type="info">已写入版本快照</n-tag>
        </n-space>
        <div class="result-text">{{ finalResult.text }}</div>
        <div v-if="finalResult.error_code" class="muted">{{ finalResult.error_code }}</div>
        <div v-for="(w, i) in finalResult.warnings || []" :key="i" class="muted">⚠ {{ w }}</div>
        <div v-if="finalResult.note" class="muted">{{ finalResult.note }}</div>
      </n-space>
    </n-card>
    <n-card v-if="segmentList.length" size="small" title="分段局部描述">
      <div v-for="s in segmentList" :key="s.segment_no" class="muted">
        #{{ s.segment_no }} {{ s.start_s }}s-{{ s.end_s }}s（{{ s.frame_count }} 帧）：
        {{ s.local_text || '（尚无描述文本）' }}
      </div>
    </n-card>
    <n-card v-if="mergeResult" size="small" title="文本 LLM 归并结果">
      <n-space vertical :size="6">
        <n-space :size="6">
          <n-tag size="small" :type="mergeResult.degraded ? 'warning' : 'success'">
            {{ mergeResult.mode }}{{ mergeResult.degraded ? ' · 降级拼接' : '' }}
          </n-tag>
          <n-tag v-if="mergeResult.version_id" size="small" type="info">已写入版本快照</n-tag>
        </n-space>
        <div class="result-text">{{ mergeResult.text }}</div>
        <div v-if="mergeResult.error_code" class="muted">{{ mergeResult.error_code }}</div>
      </n-space>
    </n-card>

    <n-alert v-if="errorText" type="error" :show-icon="false" closable @close="errorText = ''">
      {{ errorText }}
      <template #header>{{ errorCode || '操作失败' }}</template>
    </n-alert>

    <n-card v-if="result" size="small" title="任务已创建">
      <n-space :size="6" align="center" style="flex-wrap: wrap;">
        <n-tag size="small" :type="result.extract_ok ? 'success' : 'warning'">
          抽帧 {{ result.extract_ok ? `${result.frames} 帧` : '失败' }}
        </n-tag>
        <span class="muted">task {{ result.task_id }}</span>
        <n-button size="tiny" @click="goTask(result.task_id)">查看任务</n-button>
        <n-button size="tiny" @click="submit">重试</n-button>
      </n-space>
      <p v-if="result.hint" class="muted">{{ result.hint }}</p>
    </n-card>

    <n-card v-if="apiResult" size="small" title="云端 / 本地 API 视频反推结果">
      <n-space vertical :size="6">
        <n-space :size="6" style="flex-wrap: wrap;">
          <n-tag size="small" :type="apiResult.ok ? 'success' : 'error'">
            {{ apiResult.ok ? '成功' : (apiResult.error_code || '失败') }}
          </n-tag>
          <n-tag size="small">{{ apiResult.mode }}</n-tag>
          <n-tag size="small">{{ apiResult.image_mode }}</n-tag>
          <n-tag v-if="apiResult.version" size="small" type="info">
            版本快照 v{{ apiResult.version.version_no }}
          </n-tag>
        </n-space>
        <div v-if="apiResult.text" class="result-text">{{ apiResult.text }}</div>
        <div v-if="apiResult.error_message" class="muted">{{ apiResult.error_message }}</div>
        <div v-for="(w, i) in apiResult.warnings || []" :key="i" class="muted">⚠ {{ w }}</div>
      </n-space>
    </n-card>

    <n-card v-if="ladder" size="small" title="1/4/8/16 帧显存阶梯（估算）">
      <n-space :size="6" style="flex-wrap: wrap;">
        <n-tag v-for="x in ladder.items" :key="x.frames" size="small"
               :type="x.risk === 'high' ? 'error' : (x.risk === 'medium' ? 'warning' : 'success')">
          {{ x.frames }} 帧 · {{ x.visual_tokens }} token · ≈{{ x.est_vram_mb }}MB · {{ x.risk }}
        </n-tag>
      </n-space>
      <p class="muted" style="margin: 6px 0 0;">{{ ladder.note }}；预算 {{ ladder.budget_mb }}MB</p>
    </n-card>
  </n-space>
</template>

<script setup lang="ts">
import {
  NAlert, NButton, NCard, NCheckbox, NFormItem, NGi, NGrid, NInput, NInputNumber,
  NSelect, NSpace, NTag, NUpload,
} from 'naive-ui'
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '@/api/client'
import { toast } from '@/api/toast'
import { useAppStore } from '@/stores/app'

// v33：① 的来源与 ② 完全同源；选中后回写 ② 保持两处一致
const props = defineProps<{ sourceId?: string | null }>()
const emit = defineEmits<{ (e: 'pickSource', id: string): void }>()
const router = useRouter()
// v30：草稿状态必须在任何 watch 注册之前声明，避免后置 let 的时序/暂时性死区隐患
const store = useAppStore()
const FRAME_STRATEGY_VALUES = ['fixed_fps', 'keyframes', 'scene_change',
                               'scene_content', 'scene_transnet']
let draftTimer: ReturnType<typeof setTimeout> | null = null
let restoring = true
const videoFile = ref<File | null>(null)
const apiRunning = ref(false)
const apiResult = ref<any>(null)
const canApiRun = computed(() => !!effectiveSourceId.value && !!videoPath.value)
// v33：① 的两级来源/模型选择（与 ② 同数据、同计数、同能力口径）
const videoSourceKind = ref<string>('integrated')
const videoSourceId = ref<string | null>(null)
const videoSourceOptions = ref<any[]>([])
const sourceKindOptions = ref<any[]>([])
const sourceCounts = ref<Record<string, number>>({})
const excludedSources = ref<any[]>([])
const modelOptionsCriterion = ref('')
const routeNote = ref('')
const sourceExplain = ref<any>(null)
const showSourceExplain = ref(false)
const effectiveSourceId = computed(() => videoSourceId.value || props.sourceId || null)
const currentSource = computed(() =>
  videoSourceOptions.value.find((x: any) => x.id === effectiveSourceId.value) || null)
const videoRoute = computed(() =>
  currentSource.value?.route ||
  (effectiveSourceId.value?.startsWith('integrated:') ? 'scheduler' : 'api'))
const videoModelOptions = computed(() =>
  videoSourceOptions.value
    .filter((x: any) => x.source_kind === videoSourceKind.value)
    .map((x: any) => ({
      label: `${x.label}${x.needs_provider ? ' · 需注册' : ''}` +
             (x.needs_verification ? ' · 待复核' : ''),
      value: x.id,
    })))
const videoPath = ref('')
const probe = ref<any>(null)
const uploading = ref(false)
const submitting = ref(false)
const errorText = ref('')
const errorCode = ref('')
const result = ref<any>(null)
const ladder = ref<any>(null)
const selectedQueue = ref<string | null>(null)
const queueOptions = ref<any[]>([])
const opts = ref<any>({ strategy: 'fixed_fps', fps: 1.0, max_frames: 8,
                        max_pixels: 401408, ort_ep: 'cpu' })
const strategyOptions = [
  { label: '固定 FPS', value: 'fixed_fps' },
  { label: '关键帧（码流 I 帧）', value: 'keyframes' },
  { label: '场景变化（FFmpeg scene）', value: 'scene_change' },
  { label: '场景内容（PySceneDetect）', value: 'scene_content' },
  { label: '镜头边界（TransNetV2 ONNX）', value: 'scene_transnet' },
]
const maxFramesChoices = [8, 10, 12, 14, 16, 18].map(n => ({ label: `${n} 帧`, value: n }))
const ortEpChoices = [
  { label: 'CPU EP（串行，默认）', value: 'cpu' },
  { label: 'GPU EP（不支持自动回退 CPU）', value: 'cuda' },
]
const toolsInfo = ref<any>(null)
const canSubmit = computed(() =>
  !!videoPath.value && !!effectiveSourceId.value &&
  (videoRoute.value === 'scheduler' ? !!selectedQueue.value : true))
// v27 + v33：模型排除说明 + 分段局部描述→文本 LLM 归并
const showModelWhy = ref(false)
const segmented = ref(false)
const segmentSeconds = ref(30)
const mergeProviderId = ref<string | null>(null)
const llmProviders = ref<any[]>([])
const lastTaskId = ref('')
const merging = ref(false)
const segmentList = ref<any[]>([])
const mergeResult = ref<any>(null)
const strategyInfo = ref<any>(null)
const timestampSource = ref('')
const segmentApiRunning = ref(false)
const segmentApiResult = ref<any>(null)
// v35：多帧推理文本 → 文本 LLM → 最终视频描述
const finalize = ref(false)
const finalizeProviderId = ref<string | null>(null)
const finalizeInstruction = ref('')
const finalizing = ref(false)
const finalResult = ref<any>(null)
const currentVideoText = computed(() =>
  String(apiResult.value?.text || segmentApiResult.value?.text
         || mergeResult.value?.text || '').trim())

function onFileList(data: any) {
  const list: any[] = Array.isArray(data) ? data : (data?.fileList ?? [])
  const f = list[0]?.file as File | undefined
  videoFile.value = f || null
  videoPath.value = ''
  result.value = null
}
function showError(e: any, code?: string) {
  errorCode.value = code || ''
  errorText.value = typeof e === 'string' ? e : (e?.message || String(e))
}
function clearError() { errorText.value = ''; errorCode.value = '' }

async function refreshLists() {
  try {
    const [why, queues] = await Promise.all([api.getVideoModelOptions(), api.listQueues()])
    // v33：① 与 ② 共用 /api/model-sources 的清单，只多一层「可否承载多图帧」过滤
    const srcs: any[] = why.sources || []
    if (srcs.length) {
      videoSourceOptions.value = srcs
      sourceKindOptions.value = why.source_kind_options || []
      const counts: Record<string, number> = {}
      for (const o of sourceKindOptions.value) counts[o.value] = o.count || 0
      sourceCounts.value = counts
      excludedSources.value = why.excluded_sources || []
      modelOptionsCriterion.value = why.criterion || ''
      routeNote.value = why.route_note || ''
    } else {
      // 兼容旧后端：退化为两个集成视频 worker，仍带 integrated: 前缀统一路由
      videoSourceOptions.value = (why.supported || []).map((m: any) => ({
        id: `integrated:${m.model_id}`, source_kind: 'integrated',
        model_id: m.model_id, label: `${m.display_name || m.model_id} · 集成本地`,
        route: 'scheduler', needs_provider: false,
      }))
      sourceKindOptions.value = [{ label: `integrated（${videoSourceOptions.value.length}）`,
                                   value: 'integrated', count: videoSourceOptions.value.length,
                                   route: 'scheduler' }]
      sourceCounts.value = { integrated: videoSourceOptions.value.length }
      excludedSources.value = (why.excluded || []).map((m: any) => ({
        id: `integrated:${m.model_id}`, source_kind: 'integrated',
        label: m.display_name || m.model_id, reason: m.reason,
      }))
      modelOptionsCriterion.value = why.note || ''
      routeNote.value = ''
    }
    // ② 的来源计数说明（与 ② 的「计数怎么来的」完全同数据）
    try { sourceExplain.value = await api.explainModelSources() }
    catch { sourceExplain.value = null }
    // 选项变化后清掉不属于新清单的选择，避免把旧 id 提交给后端
    if (videoSourceId.value && !videoSourceOptions.value
        .some((x: any) => x.id === videoSourceId.value)) videoSourceId.value = null
    queueOptions.value = (queues || []).map((q: any) => ({ label: q.name, value: q.id }))
    if (!selectedQueue.value && queueOptions.value.length) {
      selectedQueue.value = queueOptions.value[0].value
    }
    if (!videoSourceId.value) syncFromProps()
    if (!videoSourceId.value) {
      const first = videoModelOptions.value[0]
      if (first) pickSource(first.value, false)
    }
    try {
      const t = await api.getVideoTools()
      strategyInfo.value = t.strategy_info || null
      timestampSource.value = t.timestamp_source || ''
      toolsInfo.value = t
    } catch { strategyInfo.value = null }
    try {
      const ps = await api.listProviders()
      llmProviders.value = (ps || [])
        .filter((p: any) => p.kind === 'llm' && p.enabled)
        .map((p: any) => ({ label: `${p.name}（${p.adapter}）`, value: p.id }))
    } catch { llmProviders.value = [] }
  } catch (e) { showError(e) }
}

/** ② 变化时把 ① 同步过去（① 尚未显式选择，或旧选择已失效时）。 */
function syncFromProps() {
  let id = props.sourceId || ''
  // ② 的 integrated 选项用裸 model_id（不带 integrated: 前缀），补齐后与 ① 同源
  if (id && !id.includes(':') &&
      videoSourceOptions.value.some((x: any) => x.id === `integrated:${id}`)) {
    id = `integrated:${id}`
  }
  if (!id || !videoSourceOptions.value.some((x: any) => x.id === id)) return
  videoSourceKind.value = id.split(':')[0] || 'integrated'
  videoSourceId.value = id
}
function pickSource(id: string | null, notify = true) {
  if (!id) { videoSourceId.value = null; return }
  videoSourceId.value = id
  videoSourceKind.value = id.split(':')[0] || 'integrated'
  if (notify) emit('pickSource', id)
}
watch(videoSourceKind, () => {
  if (restoring) return
  if (videoSourceId.value && !videoModelOptions.value
      .some((o: any) => o.value === videoSourceId.value)) videoSourceId.value = null
})
watch(() => props.sourceId, () => {
  if (restoring) return
  if (!videoSourceId.value || !videoSourceOptions.value
      .some((x: any) => x.id === videoSourceId.value)) syncFromProps()
})

async function doUpload() {
  if (!videoFile.value) return
  clearError()
  uploading.value = true
  try {
    const out = await api.uploadVideos([videoFile.value])
    videoPath.value = out[0].path
    const p = await api.probeVideo(videoPath.value)
    if (!p.ok) { showError(p.error_message, p.error_code); return }
    probe.value = p
    toast.success(`视频已上传并探测：${p.duration}s / ${p.fps}fps`)
  } catch (e) { showError(e) }
  finally { uploading.value = false }
}
async function loadLadder() {
  try { ladder.value = await api.getVramLadder(probe.value?.width, probe.value?.height,
                                               opts.value.max_pixels) }
  catch (e) { showError(e) }
}
async function submit() {
  if (!canSubmit.value) return
  clearError()
  // v33：① 选中 integrated 走调度器，其余三类走 API；分段开关同时作用于两条路线
  if (videoRoute.value !== 'scheduler') {
    if (segmented.value) await submitSegmentedViaSource()
    else await submitViaSource()
    return
  }
  submitting.value = true
  try {
    const modelId = (effectiveSourceId.value || '').replace(/^integrated:/, '')
    const r = await api.createVideoTask({
      queue_id: selectedQueue.value, model_id: modelId,
      video_path: videoPath.value,
      extract: { ...opts.value },
      ...(segmented.value ? {
        segmented: true, segment_seconds: segmentSeconds.value,
        merge_provider_id: mergeProviderId.value || undefined,
      } : {}),
      ...(finalize.value ? {
        finalize: true,
        finalize_provider_id: finalizeProviderId.value || undefined,
        finalize_instruction: finalizeInstruction.value || '',
      } : {}),
    })
    result.value = r
    lastTaskId.value = r.task_id || ''
    mergeResult.value = null
    segmentList.value = []
    if (!r.extract_ok) showError(r.error_message, r.error_code)
    else toast.success(r.segmented
      ? `已创建分段任务（${r.segment_count} 段，共 ${r.frames} 帧）`
      : `视频任务已创建，抽取 ${r.frames} 帧`)
  } catch (e) { showError(e) }
  finally { submitting.value = false }
}
async function submitViaSource() {
  if (!canApiRun.value || !effectiveSourceId.value) return
  clearError()
  apiRunning.value = true
  try {
    const r = await api.runVisionSource({
      source_id: effectiveSourceId.value, video_path: videoPath.value,
      extract: { ...opts.value },
      finalize: finalize.value,
      finalize_provider_id: finalizeProviderId.value || undefined,
      finalize_instruction: finalizeInstruction.value || '',
    })
    apiResult.value = r
    if (r.final_description) finalResult.value = r.final_description
    if (r.ok) toast.success(`API 视频反推完成（${r.mode} · ${r.image_count} 帧）`)
    else showError(r.error_message, r.error_code)
  } catch (e) { showError(e) }
  finally { apiRunning.value = false }
}
async function submitSegmentedViaSource() {
  if (!canApiRun.value || !effectiveSourceId.value) return
  clearError()
  segmentApiRunning.value = true
  try {
    const r = await api.runSegmentedVisionSource({
      source_id: effectiveSourceId.value, video_path: videoPath.value,
      extract: { ...opts.value },
      segment_seconds: segmentSeconds.value,
      merge_provider_id: mergeProviderId.value || undefined,
      finalize: finalize.value,
      finalize_provider_id: finalizeProviderId.value || undefined,
      finalize_instruction: finalizeInstruction.value || '',
    })
    segmentApiResult.value = r
    if (r.final_description) finalResult.value = r.final_description
    if (r.ok) toast.success(r.degraded
      ? `分段归并完成（降级拼接，${r.segments?.length || 0} 段）`
      : `分段反推 + 文本 LLM 归并完成（${r.segments?.length || 0} 段）`)
    else showError(r.error_message, r.error_code)
  } catch (e) { showError(e) }
  finally { segmentApiRunning.value = false }
}
async function doMerge() {
  if (!lastTaskId.value) return
  merging.value = true
  try {
    const r = await api.mergeFromTask({
      task_id: lastTaskId.value,
      provider_id: mergeProviderId.value || undefined,
    })
    mergeResult.value = r
    if (r.degraded) toast.warning(`已降级为拼接：${r.error_code || '无可用文本 LLM'}`)
    else toast.success(`归并完成（${r.mode}），已写入版本快照`)
  } catch (e) { showError(e) }
  finally { merging.value = false }
}
async function doFinalize() {
  const text = currentVideoText.value
  if (!text) { toast.warning('还没有可加工的多帧推理文本'); return }
  clearError()
  finalizing.value = true
  try {
    const r = await api.finalizeDescription({
      text,
      item_id: result.value?.item_id || undefined,
      provider_id: finalizeProviderId.value || undefined,
      instruction: finalizeInstruction.value || '',
    })
    finalResult.value = r
    if (r.ok) toast.success(r.version_id ? '最终描述已生成并写入版本快照'
                                         : '最终描述已生成')
    else toast.warning(`已降级返回原文：${r.error_code || '无可用文本 LLM'}`)
  } catch (e) { showError(e) }
  finally { finalizing.value = false }
}
async function loadTaskSegments() {
  if (!lastTaskId.value) return
  try {
    const r = await api.getTaskSegments(lastTaskId.value)
    segmentList.value = r.segments || []
    if (r.missing_text?.length) toast.warning(`${r.missing_text.length} 段尚无描述文本，可能任务未完成`)
  } catch (e) { showError(e) }
}
function goTask(id: string) { router.push(`/tasks/${id}`) }

// ---- v28/v30：抽帧/分段参数草稿持久化（服务端 settings.ui.drafts.video）----
function saveDraft() {
  const s: any = store.settings
  if (restoring || !s || s.ui?.remember_drafts === false) return
  if (draftTimer) clearTimeout(draftTimer)
  draftTimer = setTimeout(async () => {
    try {
      await api.updateSettings({ ui: { drafts: { video: {
        opts: opts.value, segmented: segmented.value,
        segment_seconds: segmentSeconds.value,
        merge_provider_id: mergeProviderId.value,
        finalize: finalize.value,
        finalize_provider_id: finalizeProviderId.value,
        finalize_instruction: finalizeInstruction.value,
        video_source_id: videoSourceId.value,
        video_source_kind: videoSourceKind.value,
      } } } })
    } catch { /* 草稿写失败不打断提交流程 */ }
  }, 400)
}
watch([opts, segmented, segmentSeconds, mergeProviderId, finalize,
       finalizeProviderId, finalizeInstruction], saveDraft, { deep: true })

async function restoreDraft() {
  const d: any = store.settings?.ui?.drafts?.video
  if (!d || typeof d !== 'object') return
  if (d.opts && typeof d.opts === 'object') {
    const o = d.opts
    opts.value = {
      strategy: FRAME_STRATEGY_VALUES.includes(o.strategy) ? o.strategy : 'fixed_fps',
      fps: typeof o.fps === 'number' ? Math.min(8, Math.max(0.1, o.fps)) : 1.0,
      max_frames: maxFramesChoices.some(c => c.value === o.max_frames) ? o.max_frames : 8,
      max_pixels: typeof o.max_pixels === 'number'
        ? Math.min(1003520, Math.max(784, o.max_pixels)) : 401408,
      ort_ep: ortEpChoices.some(c => c.value === o.ort_ep) ? o.ort_ep : 'cpu',
    }
  }
  if (typeof d.segmented === 'boolean') segmented.value = d.segmented
  if (typeof d.segment_seconds === 'number') segmentSeconds.value = d.segment_seconds
  if (typeof d.merge_provider_id === 'string' &&
      llmProviders.value.some((p: any) => p.value === d.merge_provider_id)) {
    mergeProviderId.value = d.merge_provider_id
  }
  if (typeof d.finalize === 'boolean') finalize.value = d.finalize
  if (typeof d.finalize_provider_id === 'string' &&
      llmProviders.value.some((p: any) => p.value === d.finalize_provider_id)) {
    finalizeProviderId.value = d.finalize_provider_id
  }
  if (typeof d.finalize_instruction === 'string') {
    finalizeInstruction.value = d.finalize_instruction
  }
  // v33：来源/模型选择只在 id 仍在上次刷新得到的清单里时恢复，避免 stale 草稿
  if (typeof d.video_source_id === 'string' &&
      videoSourceOptions.value.some((x: any) => x.id === d.video_source_id)) {
    videoSourceKind.value = d.video_source_id.split(':')[0] || 'integrated'
    videoSourceId.value = d.video_source_id
  }
}
watch([videoSourceId, videoSourceKind], saveDraft, { flush: 'post' })
onMounted(async () => {
  try {
    await refreshLists()
    await restoreDraft()
  } catch (e) {
    // 草稿恢复失败不阻断面板渲染；仍要解除 restoring，否则后续 watch 会被误吞
    console.warn('[VideoTaskPanel] 初始化未完全成功', e)
  } finally { restoring = false }
})
</script>
