<template>
  <n-card title="隔离实验 · I5（WP14–WP16）" bordered>
    <n-space vertical :size="12">
      <n-alert type="warning" :show-icon="false">
        <strong>状态：draft（草稿）</strong> · 真机环境准备中，本页所有数据均为契约 / 注入桩 /
        估算值，<strong>不是实测结论</strong>。单并发压测、8GB OOM 边界、100 条回归输出
        与质量评分待用户执行后回填。
      </n-alert>
      <n-space :size="8" align="center" style="flex-wrap: wrap;">
        <n-tag size="small">{{ ov.wp?.join(' / ') }}</n-tag>
        <n-tag size="small" type="info">候选 {{ Object.keys(ov.candidates || {}).length }}</n-tag>
        <n-tag size="small" type="info">门槛 {{ ov.gates?.passed }}/{{ ov.gates?.total }}</n-tag>
        <n-tag size="small" :type="ov.gates?.decision === 'maintain_isolation' ? 'success' : 'error'">
          {{ ov.gates?.decision }}
        </n-tag>
        <n-button size="small" @click="loadAll">刷新</n-button>
      </n-space>

      <n-tabs type="line" animated>
        <!-- WP14 -->
        <n-tab-pane name="wp14" tab="WP14 · 能力探测与三级验收">
          <n-grid :cols="2" :x-gap="10" responsive="screen" cols="1 m:2">
            <n-gi>
              <n-card size="small" title="能力过滤（纯文本不进视觉列表）">
                <div class="muted">视觉反推列表</div>
                <n-space :size="4" style="margin-bottom: 6px;">
                  <n-tag v-for="m in filters.vision || []" :key="m.model_name" size="small"
                         type="success">{{ m.model_name }}</n-tag>
                </n-space>
                <div class="muted">文本加工 / 翻译 / 归并列表</div>
                <n-space :size="4" style="margin-bottom: 6px;">
                  <n-tag v-for="m in filters.text || []" :key="m.model_name" size="small">
                    {{ m.model_name }}</n-tag>
                </n-space>
                <n-alert type="info" :show-icon="false">
                  {{ filters.excluded_from_vision?.length || 0 }} 个纯文本模型被排除；
                  1.5B GGUF 目录无 mmproj，不能做视觉反推；
                  Ollama 视觉不提供原生视频输入。
                </n-alert>
                <n-data-table :columns="capCols" :data="caps.items || []" size="small"
                              :bordered="false" style="margin-top: 8px;" />
              </n-card>
            </n-gi>
            <n-gi>
              <n-space vertical :size="10">
                <n-card size="small" title="能力探测（/api/show · /props · declared）">
                  <n-space vertical :size="8">
                    <n-select v-model:value="probeModel" :options="modelOptions" />
                    <n-select v-model:value="probeKind" :options="kindOptions" />
                    <n-button size="small" @click="doProbe">探测并写缓存</n-button>
                    <div v-if="probeResult" class="muted">
                      {{ probeResult.probe_source }} · vision={{ probeResult.vision_image }} ·
                      pure_text={{ probeResult.pure_text }} · degraded={{ probeResult.degraded }}
                    </div>
                  </n-space>
                </n-card>
                <n-card size="small" title="请求层参数序列化">
                  <n-space vertical :size="8">
                    <n-select v-model:value="serKind" :options="kindOptions" />
                    <n-input v-model:value="serText" placeholder='如 {"output_limit":512}' />
                    <n-button size="small" @click="doSerialize">序列化</n-button>
                    <pre v-if="serResult" class="health">{{ JSON.stringify(serResult, null, 2) }}</pre>
                  </n-space>
                </n-card>
                <n-card size="small" title="单图 → 多图 → 短视频三级验收">
                  <n-space vertical :size="8">
                    <n-select v-model:value="ladderModel" :options="modelOptions" />
                    <n-button size="small" type="primary" @click="doLadder">执行验收（桩）</n-button>
                    <div v-if="ladder" class="muted">
                      levels={{ ladder.levels?.join(' → ') }} ·
                      all_passed={{ ladder.all_passed }} · simulated={{ ladder.simulated }}
                    </div>
                    <div v-if="ladder" class="muted">
                      短视频路径：{{ ladder.video_path }}
                      <div v-for="(n, i) in ladder.notes" :key="i">{{ n }}</div>
                    </div>
                    <div v-if="ladder" class="muted">
                      <div v-for="r in ladder.results" :key="r.id">
                        {{ r.level }}：{{ r.ok ? '通过' : r.detail }}
                      </div>
                    </div>
                  </n-space>
                </n-card>
              </n-space>
            </n-gi>
          </n-grid>
        </n-tab-pane>

        <!-- WP15 -->
        <n-tab-pane name="wp15" tab="WP15 · 三轴对照与降级">
          <n-grid :cols="2" :x-gap="10" :y-gap="10" responsive="screen" cols="1 m:2">
            <n-gi>
              <n-card size="small" title="8GB OOM 边界（估算，非实测）">
                <n-space :size="6" style="margin-bottom: 6px;">
                  <n-tag size="tiny">estimated={{ oom.estimated }}</n-tag>
                  <n-tag size="tiny" type="warning">measured={{ oom.measured }}</n-tag>
                </n-space>
                <n-data-table :columns="ladderCols" :data="oom.ladder?.items || []"
                              size="small" :bordered="false" />
                <div class="muted" style="margin-top: 6px;">{{ oom.note }}</div>
                <div class="muted">
                  keep_alive：{{ ov.recommendations?.keep_alive }}
                </div>
                <div class="muted">num_gpu：{{ ov.recommendations?.num_gpu }}</div>
              </n-card>
              <n-card size="small" title="单并发压测记录" style="margin-top: 10px;">
                <n-space vertical :size="8">
                  <n-space :size="6" style="flex-wrap: wrap;">
                    <n-select v-model:value="benchCandidate" :options="candidateOptions"
                              style="width: 160px;" />
                    <n-select v-model:value="benchAxis" :options="axisOptions"
                              style="width: 130px;" />
                    <n-input-number v-model:value="benchConcurrency" :min="1" :max="4"
                                    style="width: 110px;" />
                  </n-space>
                  <n-input v-model:value="runId" placeholder="run_id（留空自动生成）" />
                  <n-button size="small" type="primary" @click="doBench">记录一次压测</n-button>
                  <div v-if="benchResult" class="muted">
                    {{ benchResult.run_id }} · simulated={{ benchResult.simulated }} ·
                    measured={{ benchResult.measured }}
                  </div>
                  <pre v-if="comparison" class="health">{{ JSON.stringify(comparison.matrix, null, 2) }}</pre>
                </n-space>
              </n-card>
            </n-gi>
            <n-gi>
              <n-card size="small" title="降级链 7B → 3B → 集成 AWQ">
                <n-space vertical :size="8">
                  <n-select v-model:value="degradeFrom" :options="candidateOptions" />
                  <n-button size="small" @click="doDegrade">模拟失败并降级</n-button>
                  <div v-if="degradeResult" class="muted">
                    {{ degradeResult.from_model }} → {{ degradeResult.to_model ?? '（链尾）' }} ·
                    terminal={{ degradeResult.terminal }}
                  </div>
                  <div class="muted">事件 {{ isoEvents.total }}</div>
                  <n-list bordered>
                    <n-list-item v-for="e in (isoEvents.items || []).slice(0, 5)" :key="e.id">
                      {{ e.from_model }} → {{ e.to_model }} · {{ e.error_code ?? e.reason }}
                    </n-list-item>
                  </n-list>
                </n-space>
              </n-card>
              <n-card size="small" title="三轴与候选" style="margin-top: 10px;">
                <pre class="health">{{ JSON.stringify(ov.candidates, null, 2) }}</pre>
                <div class="muted">axes={{ ov.axes?.join(' / ') }} · chain={{ ov.chain?.join(' → ') }}</div>
              </n-card>
            </n-gi>
          </n-grid>
        </n-tab-pane>

        <!-- WP16 -->
        <n-tab-pane name="wp16" tab="WP16 · 回归集 / 门槛 / 基准报告">
          <n-grid :cols="2" :x-gap="10" :y-gap="10" responsive="screen" cols="1 m:2">
            <n-gi>
              <n-card size="small" title="三组回归集规格（不伪造样本）">
                <div v-for="(s, k) in regCases.specs || ov.sets || {}" :key="k" class="muted"
                     style="margin-bottom: 6px;">
                  <strong>{{ k }}</strong>：{{ s.target }} · {{ s.dimensions?.join(' / ') }}
                  <div>{{ s.note }}</div>
                </div>
                <n-space :size="6">
                  <n-tag size="small">用例槽位 {{ regCases.total }}</n-tag>
                  <n-button size="tiny" @click="doRecord">登记一次桩结果</n-button>
                </n-space>
                <div v-if="recordResult" class="muted">
                  passed={{ recordResult.passed }}/{{ recordResult.total }} ·
                  simulated={{ recordResult.simulated }}
                </div>
              </n-card>
              <n-card size="small" title="§1.5 决策门槛" style="margin-top: 10px;">
                <n-space :size="6" style="margin-bottom: 6px;">
                  <n-tag size="small">{{ gates.passed }}/{{ gates.total }} 满足</n-tag>
                  <n-tag size="small" type="success">{{ gates.decision }}</n-tag>
                </n-space>
                <div v-for="(g, k) in gates.gates || {}" :key="k" class="muted">
                  {{ g.ok ? '✓' : '✗' }} {{ g.label }}
                </div>
                <div class="muted" style="margin-top: 6px;">{{ gates.reason }}</div>
              </n-card>
            </n-gi>
            <n-gi>
              <n-card size="small" title="隔离候选（默认 isolated）">
                <n-list bordered>
                  <n-list-item v-for="c in isoCandidates.items || []" :key="c.id">
                    <n-space vertical :size="4">
                      <n-space :size="6" align="center">
                        <strong>{{ c.name }}</strong>
                        <n-tag size="tiny">{{ c.kind }}</n-tag>
                        <n-tag size="tiny" :type="c.status === 'isolated' ? 'info' : 'error'">
                          {{ c.status }}</n-tag>
                        <n-button size="tiny" @click="doPromote(c.id)">尝试提升</n-button>
                      </n-space>
                      <div class="muted">{{ c.reason }}</div>
                    </n-space>
                  </n-list-item>
                </n-list>
              </n-card>
              <n-card size="small" title="基准报告（草稿）" style="margin-top: 10px;">
                <n-space :size="6" style="margin-bottom: 6px;">
                  <n-button size="small" type="primary" @click="doReport">生成报告</n-button>
                  <n-tag size="small">{{ report?.status ?? '—' }}</n-tag>
                </n-space>
                <pre v-if="report" class="health" style="max-height: 320px; overflow: auto;">{{ report.report_md }}</pre>
              </n-card>
            </n-gi>
          </n-grid>
        </n-tab-pane>
      </n-tabs>
    </n-space>
  </n-card>
</template>

<script setup lang="ts">
import {
  NAlert, NButton, NCard, NDataTable, NGi, NGrid, NInput, NInputNumber, NList,
  NListItem, NSelect, NSpace, NTabPane, NTabs, NTag,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import { api } from '@/api/client'
import { toast } from '@/api/toast'

const ov = ref<any>({})
const caps = ref<any>({ items: [] })
const filters = ref<any>({})
const oom = ref<any>({})
const isoEvents = ref<any>({ items: [], total: 0 })
const comparison = ref<any>(null)
const benchResult = ref<any>(null)
const degradeResult = ref<any>(null)
const regCases = ref<any>({ items: [], specs: {} })
const recordResult = ref<any>(null)
const gates = ref<any>({})
const isoCandidates = ref<any>({ items: [] })
const report = ref<any>(null)
const probeModel = ref('qwen2.5vl:3b')
const probeKind = ref('ollama')
const probeResult = ref<any>(null)
const serKind = ref('ollama')
const serText = ref('{"output_limit": 512, "ctx_size": 8192}')
const serResult = ref<any>(null)
const ladderModel = ref('qwen2.5vl:3b')
const ladder = ref<any>(null)
const benchCandidate = ref('local_3b')
const benchAxis = ref('vram')
const benchConcurrency = ref(1)
const runId = ref('')
const degradeFrom = ref('local_7b')

const modelOptions = computed(() => (caps.value.known_models || caps.value.items || [])
  .map((m: any) => ({ label: m.name || m.model_name, value: m.name || m.model_name })))
const kindOptions = [
  { label: 'ollama', value: 'ollama' },
  { label: 'llama_cpp', value: 'llama_cpp' },
  { label: 'integrated（对照轴）', value: 'integrated' },
]
const candidateOptions = computed(() => Object.keys(ov.value.candidates || {})
  .map((k) => ({ label: k, value: k })))
const axisOptions = ['vram', 'latency', 'quality'].map((x) => ({ label: x, value: x }))
const capCols = [
  { title: '模型', key: 'model_name' }, { title: '来源', key: 'service_kind' },
  { title: '视觉', key: 'vision_image' }, { title: '多图', key: 'multi_image' },
  { title: '探测源', key: 'probe_source' },
]
const ladderCols = [
  { title: '帧数', key: 'frames' }, { title: '视觉 token', key: 'visual_tokens' },
  { title: '估算显存 MB', key: 'est_vram_mb' }, { title: '风险', key: 'risk' },
  { title: '8GB 内', key: 'within_8gb' },
]

async function loadAll() {
  const [o, c, f, b, e, g, r, is] = await Promise.all([
    api.isolationOverview(), api.isolationCapabilities(), api.isolationFilters(),
    api.isolationOom(), api.isolationEvents(), api.isolationGates(),
    api.isolationCases(), api.isolationCandidates(),
  ])
  ov.value = o; caps.value = c; filters.value = f; oom.value = b
  isoEvents.value = e; gates.value = g; regCases.value = r; isoCandidates.value = is
}
async function doProbe() {
  probeResult.value = await api.isolationProbe({ model_name: probeModel.value,
                                                 service_kind: probeKind.value })
  await loadAll()
}
async function doSerialize() {
  try {
    serResult.value = await api.isolationSerialize({
      model_name: probeModel.value, service_kind: serKind.value,
      params: JSON.parse(serText.value),
    })
  } catch (e) { toast.error(String(e)) }
}
async function doLadder() {
  // 按所选模型推断运行环境：llama_cpp 的 1.5B GGUF 不是 ollama 模型，
  // 固定传 'ollama' 会误报 MODEL_NOT_PROBED。
  const kind = (caps.value.items || [])
    .find((x: any) => x.model_name === ladderModel.value)?.service_kind || 'ollama'
  ladder.value = await api.isolationAcceptance({ model_name: ladderModel.value,
                                                 service_kind: kind })
}
async function doBench() {
  try {
    benchResult.value = await api.isolationBenchRun({
      candidate: benchCandidate.value, axis: benchAxis.value,
      concurrency: benchConcurrency.value, run_id: runId.value || undefined,
    })
    comparison.value = await api.isolationCompare(benchResult.value.run_id)
  } catch (e) { toast.error(String(e)) }
}
async function doDegrade() {
  degradeResult.value = await api.isolationDegrade({ failed_candidate: degradeFrom.value,
                                                     error_code: 'OOM' })
  isoEvents.value = await api.isolationEvents()
}
async function doRecord() {
  recordResult.value = await api.isolationRecord({ run_id: 'web-run',
                                                   candidate: 'local_3b' })
}
async function doPromote(id: string) {
  try {
    const r = await api.isolationPromote(id)
    toast.info(`${r.decision} · ${r.status}`)
    isoCandidates.value = await api.isolationCandidates()
  } catch (e) { toast.error(String(e)) }
}
async function doReport() {
  report.value = await api.isolationReport()
}

onMounted(loadAll)
</script>
