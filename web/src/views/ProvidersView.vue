<template>
  <n-card title="翻译与 LLM Provider 配置" bordered>
    <n-space vertical :size="16">
      <n-card title="新增 / 预设" size="small">
        <n-space :size="8" align="center" style="flex-wrap: wrap;">
          <n-select v-model:value="presetId" :options="presetOptions" placeholder="从预设带入"
                    style="width: 240px;" clearable @update:value="applyPreset" />
          <n-input v-model:value="form.name" placeholder="名称" style="width: 160px;" />
          <n-select v-model:value="form.kind" :options="kindOptions" style="width: 130px;" />
          <n-select v-model:value="form.adapter" :options="adapterOptions" style="width: 170px;" />
          <n-input v-model:value="form.base_url" placeholder="base_url" style="width: 280px;" />
          <n-input v-model:value="form.model_id" placeholder="模型 ID / tag" style="width: 180px;" />
          <n-input v-model:value="form.api_key" placeholder="API Key（本机加密落库）"
                   style="width: 220px;" type="password" show-password-on="click" />
          <n-button type="primary" size="small" :disabled="!form.name" @click="create">
            添加
          </n-button>
        </n-space>
        <n-space :size="10" align="center" style="flex-wrap: wrap; margin-top: 8px;">
          <span class="muted">能力声明（云端视觉要支持视频抽帧，必须勾「多图」或「视频」）：</span>
          <n-checkbox v-model:checked="form.capabilities.vision_image">单图视觉</n-checkbox>
          <n-checkbox v-model:checked="form.capabilities.multi_image">多图输入</n-checkbox>
          <n-checkbox v-model:checked="form.capabilities.vision_video">视频描述能力</n-checkbox>
        </n-space>
        <p class="muted" style="margin-top: 4px;">
          只勾「单图视觉」的云端 Provider 会进入 ②，但不能承载视频多帧；
          视频反推会返回 MULTI_IMAGE_UNSUPPORTED 并提示到此处补能力。
        </p>
        <p class="muted" style="margin-top: 8px;">
          Key 以本机加密方式落库，程序启动自动加载；列表与导出只显示 ****。
          代理可在 设置 → 网络 全局配置，也可在此 Provider 上单独覆盖；本地服务默认 bypass。
        </p>
        <n-space :size="8">
          <n-button size="small" @click="loadPresets">刷新预设</n-button>
          <n-button size="small" @click="exportCfg">复制导出配置</n-button>
        </n-space>
      </n-card>

      <n-card title="已配置 Provider" size="small">
        <n-empty v-if="!items.length" description="暂无 Provider；可从上方预设一键带入" />
        <n-list v-else bordered>
          <n-list-item v-for="p in items" :key="p.id">
            <n-space :size="6" align="center" style="flex-wrap: wrap;">
              <n-tag size="small" :type="p.enabled ? 'success' : 'warning'">
                {{ p.enabled ? '启用' : '停用' }}
              </n-tag>
              <n-tag size="small" type="info">{{ p.kind }} / {{ p.adapter }}</n-tag>
              <strong>{{ p.name }}</strong>
              <span class="muted">{{ p.model_id || p.base_url }}</span>
              <n-tag v-if="p.has_secret" size="small">Key ****</n-tag>
              <n-tag size="small" :type="p.capabilities?.multi_image || p.capabilities?.vision_video ? 'success' : 'default'">
                {{ p.capabilities?.vision_image ? '视觉' : '文本' }}{{
                  p.capabilities?.multi_image ? ' · 多图' : '' }}{{
                  p.capabilities?.vision_video ? ' · 视频' : '' }}
              </n-tag>
              <n-button size="tiny" @click="editCaps(p)">能力</n-button>
              <n-button size="tiny" @click="test(p.id)">连通性测试</n-button>
              <n-button size="tiny" @click="toggle(p)">{{ p.enabled ? '停用' : '启用' }}</n-button>
              <n-button size="tiny" type="error" @click="remove(p.id)">删除</n-button>
            </n-space>
          </n-list-item>
        </n-list>
      </n-card>

      <n-card v-if="testResult" title="六层连通性测试" size="small">
        <n-space :size="6" style="flex-wrap: wrap;">
          <n-tag v-for="l in testResult.layers" :key="l.layer" size="small"
                 :type="l.ok ? 'success' : 'error'">
            {{ l.layer }} {{ l.ok ? '✓' : '✗' }} {{ l.detail }}
          </n-tag>
        </n-space>
        <p class="muted">
          能力：{{ Object.keys(testResult.capabilities || {}).filter(k => testResult.capabilities[k]).join(', ') || '（未探测到）' }}
        </p>
      </n-card>

      <n-card v-if="capEdit" title="编辑能力声明" size="small">
        <n-space vertical :size="8">
          <strong>{{ capEdit.name }}</strong>
          <n-space :size="10" align="center" style="flex-wrap: wrap;">
            <n-checkbox v-model:checked="capForm.vision_image">单图视觉</n-checkbox>
            <n-checkbox v-model:checked="capForm.multi_image">多图输入</n-checkbox>
            <n-checkbox v-model:checked="capForm.vision_video">视频描述能力</n-checkbox>
            <n-checkbox v-model:checked="capForm.streaming">streaming</n-checkbox>
            <n-checkbox v-model:checked="capForm.tools">tools</n-checkbox>
          </n-space>
          <n-space :size="8" align="center">
            <n-button size="small" type="primary" @click="saveCaps">保存能力</n-button>
            <n-button size="small" @click="capEdit = null">取消</n-button>
          </n-space>
          <p class="muted" style="margin: 0;">
            保存后回工作台 ② 点「刷新来源」；云端单图后端请勿勾选多图，
            否则视频抽帧会把一摞帧发给不支持的服务。
          </p>
        </n-space>
      </n-card>

      <n-card title="翻译服务" size="small">
        <n-space :size="8" align="center" style="flex-wrap: wrap;">
          <n-input v-model:value="translateText" placeholder="待翻译文本" style="width: 320px;" />
          <n-input v-model:value="targetLang" placeholder="目标语言" style="width: 120px;" />
          <n-button size="small" @click="doTranslate">翻译</n-button>
        </n-space>
        <p v-if="translateOut" class="muted">结果（{{ translateOut.mode }}）：{{ translateOut.text || translateOut.error_message }}</p>
        <p class="muted">未配置云翻译 Key 时自动用已配置 LLM 兜底；不安装本地 LibreTranslate。</p>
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
const items = ref<any[]>([])
const presets = ref<any>({ llm: [], translate: [] })
const presetId = ref<string | null>(null)
const testResult = ref<any>(null)
const translateText = ref('')
const targetLang = ref('zh-CN')
const translateOut = ref<any>(null)
const form = ref<any>({
  name: '', kind: 'llm', adapter: 'openai_compat', base_url: '',
  model_id: '', api_key: '',
  capabilities: { vision_image: false, multi_image: false, vision_video: false },
})
const capEdit = ref<any>(null)
const capForm = ref<any>({ vision_image: false, multi_image: false,
                           vision_video: false, streaming: true, tools: false })

function editCaps(p: any) {
  capEdit.value = p
  const c = p.capabilities || {}
  capForm.value = { vision_image: !!c.vision_image, multi_image: !!c.multi_image,
                    vision_video: !!c.vision_video, streaming: !!c.streaming,
                    tools: !!c.tools }
}
async function saveCaps() {
  if (!capEdit.value) return
  try {
    await api.updateProvider(capEdit.value.id, { capabilities: { ...capForm.value, chat: true } })
    capEdit.value = null
    await refresh()
    toast.success('能力已保存；回工作台 ② 点「刷新来源」')
  } catch (e) { toast.error(String(e)) }
}

const kindOptions = [
  { label: 'LLM', value: 'llm' }, { label: '翻译', value: 'translate' },
  { label: '视觉', value: 'vision' }, { label: '文生图', value: 'image_gen' },
  { label: '文生视频', value: 'video_gen' },
]
const adapterOptions = [
  { label: 'OpenAI 兼容', value: 'openai_compat' },
  { label: 'Ollama 原生', value: 'ollama' },
  { label: 'llama-server', value: 'llama_server' },
  { label: '云翻译', value: 'translate' },
]
const presetOptions = ref<any[]>([])

async function refresh() {
  try { items.value = await api.listProviders() } catch (e) { toast.error(String(e)) }
}
async function loadPresets() {
  try {
    presets.value = await api.getProviderPresets()
    presetOptions.value = [
      ...(presets.value.llm || []).map((p: any) => ({ label: `LLM · ${p.name}`, value: p.id })),
      ...(presets.value.translate || []).map((p: any) => ({ label: `翻译 · ${p.name}`, value: p.id })),
    ]
  } catch (e) { toast.error(String(e)) }
}
function applyPreset(id: string | null) {
  if (!id) return
  const p = [...(presets.value.llm || []), ...(presets.value.translate || [])]
    .find((x: any) => x.id === id)
  if (!p) return
  const isTranslate = (presets.value.translate || []).includes(p)
  form.value.name = p.name
  form.value.base_url = p.base_url || p.url
  form.value.kind = isTranslate ? 'translate' : 'llm'
  form.value.adapter = p.adapter || (isTranslate ? 'translate' : 'openai_compat')
}
async function create() {
  try {
    await api.createProvider(form.value)
    form.value.api_key = ''
    await refresh()
    toast.success('Provider 已添加')
  } catch (e) { toast.error(String(e)) }
}
async function test(id: string) {
  try { testResult.value = await api.testProvider(id) } catch (e) { toast.error(String(e)) }
}
async function toggle(p: any) {
  try { await api.updateProvider(p.id, { enabled: !p.enabled }); await refresh() }
  catch (e) { toast.error(String(e)) }
}
async function remove(id: string) {
  try { await api.deleteProvider(id); await refresh() } catch (e) { toast.error(String(e)) }
}
async function exportCfg() {
  try {
    const cfg = await api.exportProviders()
    await navigator.clipboard.writeText(JSON.stringify(cfg, null, 2))
    toast.success('导出配置已复制（不含 Key 明文）')
  } catch (e) { toast.error(String(e)) }
}
async function doTranslate() {
  try { translateOut.value = await api.translateText(translateText.value, targetLang.value) }
  catch (e) { toast.error(String(e)) }
}

onMounted(async () => { await loadPresets(); await refresh() })
</script>
