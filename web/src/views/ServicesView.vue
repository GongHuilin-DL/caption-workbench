<template>
  <n-card title="本地服务与下载中心" bordered>
    <n-space vertical :size="16">
      <n-card title="本地服务（Ollama / llama.cpp）" size="small">
        <n-space :size="8" align="center" style="flex-wrap: wrap;">
          <n-button size="small" @click="probe">重新检测</n-button>
          <n-tag size="small" type="info">当前运行环境：{{ runtimeLabel }}</n-tag>
          <n-tag size="small" type="warning">
            只检测当前运行环境的 PATH；把可执行文件目录加入 PATH 后重启本服务即可
          </n-tag>
        </n-space>
        <p class="muted" style="margin: 6px 0 0;">{{ runtimePathHint }}</p>
        <div v-if="degraded.length" class="muted" style="margin-top: 6px;">
          端点探测降级：{{ degraded.map((x: any) => x.kind + (x.endpoint ? `(${x.endpoint})` : '') + ':' + (x.reason || 'degraded')).join(' · ') }}；
          已安装的服务仍可按二进制路径显示，端口启动后自动升为 ok。
        </div>
        <n-empty v-if="!services.length"
                 description="当前运行环境 PATH 未检测到 ollama / llama.cpp；把可执行文件目录加入 PATH（或设置 services.local_probe.custom_paths）后点「重新检测」" />
        <n-list v-else bordered style="margin-top: 8px;">
          <n-list-item v-for="s in services" :key="s.id">
            <n-space :size="6" align="center" style="flex-wrap: wrap;">
              <n-tag size="small" :type="s.health === 'ok' ? 'success' : 'warning'">
                {{ s.health }}
              </n-tag>
              <strong>{{ s.kind }}</strong>
              <span class="muted">{{ s.endpoint }} {{ s.version }}</span>
              <n-tag size="small">{{ s.manage_mode === 'managed' ? '系统接管' : '手动管理（只读）' }}</n-tag>
              <n-button size="tiny" @click="showModels(s.id)">模型列表</n-button>
              <n-button size="tiny" @click="switchMode(s)">
                切换为{{ s.manage_mode === 'managed' ? '手动' : '接管' }}
              </n-button>
            </n-space>
          </n-list-item>
        </n-list>
        <div v-if="models.length" style="margin-top: 8px;">
          <p class="muted" style="margin: 0 0 6px;">
            「应用于工作台」把选中模型注册成 Provider，随后自动出现在 ② 的模型来源里；
            纯文本模型注册为 llm Provider，只用于文本加工 / 翻译 / 归并，不进视觉反推列表。
          </p>
          <n-list bordered>
            <n-list-item v-for="m in models" :key="m.name">
              <n-space align="center" :size="6" style="flex-wrap: wrap;">
                <strong>{{ m.name }}</strong>
                <n-tag size="tiny"
                       :type="m.capabilities?.vision_verified ? 'success' :
                              (m.capabilities?.needs_verification ? 'warning' : 'default')">
                  {{ m.capabilities?.vision_verified ? '视觉 · 已挂载' :
                     (m.capabilities?.needs_verification ? '视觉待复核' : '纯文本') }}
                </n-tag>
                <n-tag v-if="m.capabilities?.projector" size="tiny" type="info">
                  Projector: {{ m.capabilities.projector }}
                </n-tag>
                <n-tag v-if="m.capabilities?.probe_source" size="tiny">
                  {{ m.capabilities.probe_source }}
                </n-tag>
                <span v-if="m.size" class="muted">{{ (m.size / 2 ** 30).toFixed(1) }} GB</span>
                <n-tag v-if="appliedFor(activeServiceId, m.name)" size="tiny" type="info">
                  已应用于工作台 · {{ appliedFor(activeServiceId, m.name)?.source_id }}
                </n-tag>
                <n-button v-if="!appliedFor(activeServiceId, m.name)" size="tiny"
                          type="primary" :loading="applying === m.name"
                          @click="applyModel(m)">应用于工作台</n-button>
                <n-button v-else size="tiny" :loading="applying === m.name"
                          @click="unapplyModel(m)">移除</n-button>
              </n-space>
            </n-list-item>
          </n-list>
        </div>
      </n-card>

      <n-card title="模型能力目录（按 /api/show、/props 实测）" size="small">
        <n-space :size="8" align="center" style="flex-wrap: wrap;">
          <n-button size="small" @click="refreshCatalogOnly">刷新模型目录</n-button>
          <n-tag size="small" type="info">共 {{ catalog.total }} 个模型</n-tag>
          <n-tag size="small" type="success">视觉已挂载 {{ catalog.vision_verified?.length || 0 }}</n-tag>
          <n-tag size="small" type="warning">待复核 {{ catalog.needs_verification?.length || 0 }}</n-tag>
          <n-tag v-if="catalog.stale?.length" size="small" type="error">
            已不在目录 {{ catalog.stale.length }}
          </n-tag>
          <n-checkbox v-model:checked="showCatalogDetail">查看明细</n-checkbox>
        </n-space>
        <p class="muted" style="margin: 6px 0 0;">{{ catalog.criterion }}</p>
        <p class="muted" style="margin: 2px 0 0;">{{ catalog.note }}</p>
        <div v-if="showCatalogDetail" style="margin-top: 8px;">
          <n-list bordered>
            <n-list-item v-for="m in catalog.items" :key="m.service_kind + ':' + m.model_name">
              <n-space align="center" :size="6" style="flex-wrap: wrap;">
                <n-tag size="tiny">{{ m.service_kind }}</n-tag>
                <strong>{{ m.model_name }}</strong>
                <n-tag size="tiny" :type="m.vision_verified ? 'success' : (m.needs_verification ? 'warning' : 'default')">
                  {{ m.vision_verified ? '视觉已挂载' : (m.needs_verification ? '待复核' : '纯文本') }}
                </n-tag>
                <n-tag v-if="!m.in_catalog" size="tiny" type="error">已不在目录·不进 ②</n-tag>
                <n-tag v-if="m.listed_only" size="tiny">仅列出·未加载</n-tag>
                <n-tag v-if="m.projector" size="tiny" type="info">Projector: {{ m.projector }}</n-tag>
                <n-tag size="tiny">{{ m.probe_source }}</n-tag>
              </n-space>
              <div class="muted">{{ m.note }}</div>
            </n-list-item>
          </n-list>
        </div>
      </n-card>

      <n-card title="本机安装检测（ollama / llama.cpp）" size="small">
        <n-space :size="8" style="margin-bottom: 6px;">
          <n-button size="small" @click="probeInstalls">重新检测本机安装</n-button>
          <n-tag size="small" type="info">
            与上方 HTTP 端点探测分开：这里看当前运行环境的二进制、版本与端口
          </n-tag>
        </n-space>
        <p class="muted" style="margin: 0 0 8px;">
          {{ installsBoundary || '仅探测当前运行环境 PATH 与本机回环；managed 模式可受控启停本环境自身进程' }}
        </p>
        <n-empty v-if="!installs.length" description="暂无安装记录，点击上方按钮重新检测" />
        <n-list v-else bordered>
          <n-list-item v-for="i in installs" :key="i.id">
            <n-space vertical :size="4" style="width: 100%;">
              <n-space :size="6" align="center" style="flex-wrap: wrap;">
                <n-tag size="small"
                       :type="i.health === 'running' ? 'success' : (i.health === 'installed' ? 'warning' : 'default')">
                  {{ i.health }}
                </n-tag>
                <strong>{{ i.kind }} · {{ i.host_context }}</strong>
                <span class="muted">{{ i.binary_path || '未检测到二进制' }}</span>
                <span v-if="i.version" class="muted">{{ i.version }}</span>
                <n-tag size="small">{{ i.running ? '端口在监听' : '未运行' }}</n-tag>
                <n-button v-if="i.binary_path && !i.running" size="tiny" type="primary"
                          @click="startInstall(i)">受控启动</n-button>
                <n-button v-if="i.running && i.start_command" size="tiny"
                          @click="stop(i)">停止本程序启动的进程</n-button>
              </n-space>
              <div class="muted">{{ i.note }}</div>
              <div v-if="i.start_command" class="muted">
                启动命令模板：<code>{{ i.start_command }}</code>
                <n-button size="tiny" @click="copy(i.start_command)">复制</n-button>
                <span v-if="i.kind === 'llama_cpp'">（llama-server 需 -m 模型路径，启动时在弹窗/设置里提供）</span>
              </div>
            </n-space>
          </n-list-item>
        </n-list>
        <p class="muted" style="margin: 8px 0 0;">
          「重新检测」同时做三件事：查当前运行环境 PATH 里的 ollama / llama.cpp 二进制、
          把安装态同步到上卡片的本地服务行、再探测本机回环端点；
          不扫描内网、不管理其它系统的进程、不代改环境变量。
          安装到非标准路径可在 设置 → services.local_probe.custom_paths 添加。
        </p>
      </n-card>

      <n-card title="下载中心" size="small">
        <n-space :size="8" align="center" style="flex-wrap: wrap;">
          <n-select v-model:value="dl.source_kind" :options="sourceOptions" style="width: 170px;" />
          <n-input v-model:value="dl.model_tag" placeholder="Ollama 模型 tag" style="width: 200px;" />
          <n-input v-model:value="dl.repo_id" placeholder="HF repo id" style="width: 240px;" />
          <n-select v-model:value="dl.mirror_id" :options="mirrorOptions" placeholder="选择镜像"
                    style="width: 260px;" clearable />
          <n-input v-model:value="dl.allow_patterns" placeholder="allow_patterns（逗号分隔，可留空）"
                   style="width: 260px;" />
          <n-button type="primary" size="small" @click="createDownload">创建下载</n-button>
          <n-button size="small" @click="refreshAll">刷新</n-button>
        </n-space>
        <p class="muted">
          推荐 HF-Mirror 公益镜像；verified=unverified 的源需真机探测。
          Ollama 加速源属 Win 侧配置，仅只读展示；HF 侧镜像即时生效（endpoint= 逐次传）。
        </p>

        <n-empty v-if="!downloads.length" description="暂无下载任务" />
        <n-list v-else bordered>
          <n-list-item v-for="d in downloads" :key="d.id">
            <n-space vertical :size="4" style="width: 100%;">
              <n-space :size="6" align="center" style="flex-wrap: wrap;">
                <n-tag size="small" :type="d.status === 'succeeded' ? 'success' : 'info'">
                  {{ d.status }}
                </n-tag>
                <span>{{ d.model_tag || d.repo_id }}</span>
                <span class="muted">{{ d.endpoint }} · {{ d.stage || '—' }}</span>
                <n-button size="tiny" @click="startDownload(d.id)" :disabled="d.status !== 'pending' && d.status !== 'paused'">启动</n-button>
                <n-button size="tiny" @click="cancel(d.id)">取消</n-button>
                <n-button size="tiny" @click="resume(d.id)">续传</n-button>
              </n-space>
              <div class="muted">
                字节 {{ d.completed_bytes }}/{{ d.total_bytes || '—' }} ·
                层/文件 {{ d.files_done }}/{{ d.files_total || '—' }}
              </div>
            </n-space>
          </n-list-item>
        </n-list>
      </n-card>

      <n-card title="镜像 / 下载源" size="small">
        <n-space :size="6" style="flex-wrap: wrap;">
          <n-tag v-for="m in mirrors" :key="m.id" size="small"
                 :type="m.verified === 'official' ? 'success' : (m.verified === 'unverified' ? 'warning' : 'info')">
            {{ m.name }} · {{ m.verified }}
          </n-tag>
        </n-space>
        <n-space :size="8" align="center" style="margin-top: 8px; flex-wrap: wrap;">
          <n-input v-model:value="custom.name" placeholder="自定义镜像名称" style="width: 200px;" />
          <n-input v-model:value="custom.url" placeholder="https://…（禁 IP/内网/带凭据）"
                   style="width: 300px;" />
          <n-button size="small" @click="addCustom">添加自定义镜像</n-button>
        </n-space>
      </n-card>
    </n-space>
  </n-card>
</template>

<script setup lang="ts">
import {
  NButton, NCard, NEmpty, NInput, NList, NListItem, NSelect, NSpace, NTag,
} from 'naive-ui'
import { onMounted, ref } from 'vue'
import { api } from '@/api/client'
import { toast } from '@/api/toast'

const services = ref<any[]>([])
const installs = ref<any[]>([])
const installsBoundary = ref('')
const runtimeLabel = ref('检测中…')
const runtimePathHint = ref('')
const degraded = ref<any[]>([])
// v31：真机模型能力目录（探测结果缓存，刷新走 /api/services/catalog/refresh）
const catalog = ref<any>({ items: [], total: 0, criterion: '', note: '' })
const showCatalogDetail = ref(false)
const models = ref<any[]>([])
const activeServiceId = ref('')
const applied = ref<any[]>([])
const applying = ref('')
const mirrors = ref<any[]>([])
const downloads = ref<any[]>([])
const dl = ref<any>({ source_kind: 'ollama_library', model_tag: '', repo_id: '',
                      mirror_id: 'hf-mirror-com', allow_patterns: '' })
const custom = ref<any>({ name: '', url: '' })

const sourceOptions = [
  { label: 'Ollama 库', value: 'ollama_library' },
  { label: 'Hugging Face', value: 'huggingface' },
  { label: 'ModelScope', value: 'modelscope' },
]
const mirrorOptions = ref<any[]>([])

function applyServiceSnapshot(svc: any) {
  services.value = svc.services || []
  installs.value = svc.installs?.items || []
  installsBoundary.value = svc.installs?.boundary || svc.boundary || ''
  runtimeLabel.value = svc.runtime?.label || svc.installs?.runtime?.label || '未知'
  runtimePathHint.value = svc.runtime?.path_hint || ''
  degraded.value = (svc.detected?.degraded || []).filter((x: any) => !!x.reason)
  applied.value = svc.applied?.items || []
  // probe 返回的是 refresh()（内含 catalog 汇总）；list_services 返回的是缓存摘要
  const cat = svc.catalog?.catalog || svc.catalog?.refresh
  if (cat) catalog.value = cat
}
async function refreshCatalogOnly() {
  try {
    const r = await api.refreshServiceCatalog()
    catalog.value = r.catalog || catalog.value
    toast.success(r.ok
      ? `已刷新模型目录：探测 ${r.probed} 个模型（视觉已挂载 ${r.catalog?.vision_verified?.length || 0}）`
      : `目录刷新部分失败：${(r.errors || []).length} 处；已保留原有能力缓存`)
    if (activeServiceId.value) await showModels(activeServiceId.value)
  } catch (e) { toast.error(String(e)) }
}
async function refreshAll() {
  try {
    const svc = await api.listServices()
    applyServiceSnapshot(svc)
    const mir = await api.listMirrors()
    mirrors.value = mir.mirrors || []
    mirrorOptions.value = mirrors.value
      .filter((m: any) => m.kind === 'hf_endpoint' || m.kind === 'ollama_registry')
      .map((m: any) => ({ label: `${m.name}${m.id === mir.recommended ? '（推荐）' : ''}`, value: m.id }))
    downloads.value = (await api.listDownloads()).items || []
  } catch (e) { toast.error(String(e)) }
}
async function probe() {
  try {
    const svc = await api.probeServices()
    applyServiceSnapshot(svc)
    await refreshAll()
    const n = services.value.length
    toast.success(n
      ? `已重新检测当前运行环境：发现 ${n} 个本地服务（${svc.sync?.count || 0} 个来自 PATH 安装态）`
      : '当前运行环境 PATH 未检测到 ollama / llama.cpp，请检查 PATH 或 custom_paths')
  } catch (e) { toast.error(String(e)) }
}
async function probeInstalls() {
  try {
    const r = await api.probeInstalls()
    installs.value = r.items || []
    installsBoundary.value = r.boundary || ''
    if (r.runtime) { runtimeLabel.value = r.runtime.label; runtimePathHint.value = r.runtime.path_hint || '' }
    await refreshAll()
    toast.success(`已重新检测当前运行环境 ${runtimeLabel.value} 的安装态`)
  } catch (e) { toast.error(String(e)) }
}
async function startInstall(i: any) {
  try {
    let model_path: string | undefined
    if (i.kind === 'llama_cpp') {
      model_path = window.prompt('输入 GGUF 模型绝对路径（需在 data/ 或 $HOME 白名单内）') || undefined
      if (model_path === undefined) return
    }
    const r = await api.startInstall(i.id, model_path ? { model_path } : {})
    if (r.ok) { toast.success(`已启动 pid=${r.pid}`); await probeInstalls() }
    else toast.error(r.reason || '启动失败')
  } catch (e) { toast.error(String(e)) }
}
async function stop(i: any) {
  try {
    const r = await api.stopInstall(i.id)
    if (r.ok) { toast.success('已停止'); await probeInstalls() }
    else toast.error(r.reason || '停止失败')
  } catch (e) { toast.error(String(e)) }
}
async function copy(text: string) {
  try { await navigator.clipboard.writeText(text); toast.success('命令已复制') }
  catch (e) { toast.error(String(e)) }
}
async function showModels(id: string) {
  try {
    activeServiceId.value = id
    const r = await api.listServiceModels(id)
    if (!r.ok) {
      models.value = []
      toast.error(`${r.reason || '模型列表读取失败'}：${r.hint || '请确认服务已启动'}`)
      return
    }
    models.value = r.models || []
  } catch (e) { toast.error(String(e)) }
}
function appliedFor(serviceId: string, name: string) {
  return applied.value.find((x: any) => x.service_id === serviceId && x.model_name === name)
}
async function applyModel(m: any) {
  applying.value = m.name
  try {
    const r = await api.applyServiceModel(activeServiceId.value, m.name)
    toast.success(r.created
      ? (r.appears_in_vision_sources
          ? `已注册：${r.source_id}，刷新工作台 ② 即可选择`
          : `已注册为 llm Provider（${r.note}）`)
      : `已存在同端点同模型 Provider，直接复用：${r.source_id}`)
    applied.value = (await api.listAppliedProviders()).items || []
  } catch (e) { toast.error(String(e)) }
  finally { applying.value = '' }
}
async function unapplyModel(m: any) {
  const a = appliedFor(activeServiceId.value, m.name)
  if (!a) return
  applying.value = m.name
  try {
    await api.unapplyServiceModel(activeServiceId.value, a.provider_id)
    toast.success('已撤销注册')
    applied.value = (await api.listAppliedProviders()).items || []
  } catch (e) { toast.error(String(e)) }
  finally { applying.value = '' }
}
async function switchMode(s: any) {
  try {
    await api.setServiceMode(s.id, s.manage_mode === 'managed' ? 'manual' : 'managed')
    await refreshAll()
  } catch (e) { toast.error(String(e)) }
}
async function createDownload() {
  const body: any = {
    source_kind: dl.value.source_kind,
    model_tag: dl.value.model_tag || undefined,
    repo_id: dl.value.repo_id || undefined,
    mirror_id: dl.value.mirror_id || undefined,
  }
  if (dl.value.allow_patterns.trim()) {
    body.allow_patterns = dl.value.allow_patterns.split(',').map((x: string) => x.trim()).filter(Boolean)
  }
  try { await api.createDownload(body); await refreshAll(); toast.success('下载任务已创建') }
  catch (e) { toast.error(String(e)) }
}
async function startDownload(id: string) {
  try { await api.startDownload(id); await refreshAll() } catch (e) { toast.error(String(e)) }
}
async function cancel(id: string) {
  try { await api.cancelDownload(id); await refreshAll() } catch (e) { toast.error(String(e)) }
}
async function resume(id: string) {
  try { await api.resumeDownload(id); await refreshAll() } catch (e) { toast.error(String(e)) }
}
async function addCustom() {
  try {
    await api.addCustomMirror(custom.value)
    custom.value.url = ''
    await refreshAll()
    toast.success('自定义镜像已添加')
  } catch (e) { toast.error(String(e)) }
}

onMounted(refreshAll)
</script>
