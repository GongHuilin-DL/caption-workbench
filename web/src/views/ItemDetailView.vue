<template>
  <n-card :title="`条目 ${itemId.slice(0, 8)}…`" bordered>
    <n-spin :show="!data">
      <template v-if="data">
        <n-descriptions :column="3" size="small" bordered>
          <n-descriptions-item label="状态">{{ data.item.status }}</n-descriptions-item>
          <n-descriptions-item label="模型">{{ data.task?.model_id ?? '-' }}</n-descriptions-item>
          <n-descriptions-item label="后端">{{ data.task?.backend ?? '-' }}</n-descriptions-item>
          <n-descriptions-item label="耗时">{{ data.item.duration_ms ?? '-' }} ms</n-descriptions-item>
          <n-descriptions-item label="显存峰值">
            {{ data.item.vram_peak_mb ?? '-' }} MB
          </n-descriptions-item>
          <n-descriptions-item label="源文件">
            <span class="mono">{{ data.item.source_ref }}</span>
          </n-descriptions-item>
        </n-descriptions>

        <n-divider title-placement="left">推理原图</n-divider>
        <div v-if="image?.available" class="image-box">
          <img :src="api.itemImageUrl(itemId)" :alt="image.filename"
               @error="imageFailed = true" @load="imageFailed = false" />
          <n-space align="center" :size="8" style="margin-top: 8px;">
            <span class="muted">{{ image.filename }} · {{ fmtSize(image.size_bytes) }}</span>
            <n-button size="tiny" @click="openOriginal">在新窗口打开原图</n-button>
          </n-space>
          <n-alert v-if="imageFailed" type="warning" :bordered="false"
                   style="margin-top: 8px;">
            图片加载失败：文件可能已被删除、移动或符号链接断开，可点「刷新」重新检查。
          </n-alert>
        </div>
        <n-alert v-else type="warning" :bordered="false">
          {{ image?.reason ?? '正在检查源图…' }}
        </n-alert>

        <n-space style="margin-top: 12px;" :size="8">
          <n-button size="small" type="primary" @click="rerun">重跑整任务（按快照复现）</n-button>
          <n-button size="small" :disabled="!currentText" @click="copyText">复制当前结果</n-button>
          <n-button size="small" @click="load">刷新</n-button>
          <n-button size="small" @click="goGenerations">来源选择器 / 生成与加工</n-button>
        </n-space>

        <n-divider title-placement="left">关联生成任务（{{ generations.length }}）</n-divider>
        <n-empty v-if="!generations.length" description="暂无生成任务；可在「生成与加工」页创建" />
        <n-space v-else vertical :size="6">
          <n-card v-for="g in generations" :key="g.id" size="small">
            <n-space :size="6" align="center" style="flex-wrap: wrap;">
              <strong>{{ g.kind }}</strong>
              <n-tag size="tiny" :type="g.status === 'succeeded' ? 'success' :
                                       (g.status === 'expired' || g.status === 'failed' ? 'error' : 'info')">
                {{ g.status }}
              </n-tag>
              <n-tag v-if="g.storage_state" size="tiny">{{ g.storage_state }}</n-tag>
              <span class="muted mono">{{ g.id.slice(0, 8) }}…</span>
              <n-button v-if="g.remote_url" size="tiny" type="primary"
                        @click="transfer(g.id)">立即转存</n-button>
            </n-space>
            <div v-if="g.output_text" class="muted">{{ g.output_text.slice(0, 140) }}</div>
            <div v-if="g.expires_at" class="muted">
              结果链接到期：{{ fmtTs(g.expires_at) }} · {{ secondsLeft(g.expires_at) }}s
            </div>
          </n-card>
        </n-space>

        <n-divider title-placement="left">资产画廊（{{ assets.items?.length || 0 }}）</n-divider>
        <n-empty v-if="!assets.items?.length" description="暂无生成物资产" />
        <n-grid v-else :cols="4" :x-gap="8" :y-gap="8" responsive="screen" cols="2 s:3 m:4">
          <n-gi v-for="a in assets.items" :key="a.link_id">
            <n-card size="small">
              <img v-if="a.media_kind?.startsWith('image/') && a.available"
                   :src="api.assetPreviewUrl(a.id)" class="asset-thumb" />
              <video v-else-if="a.playable && a.available"
                     :src="api.assetPreviewUrl(a.id)" controls class="asset-thumb" />
              <div class="muted">
                {{ a.link_role }} · ref={{ a.ref_count }} · {{ a.media_kind }}
              </div>
            </n-card>
          </n-gi>
        </n-grid>

        <n-divider title-placement="left">版本历史（{{ versions.length }}）</n-divider>
        <n-list>
          <n-list-item v-for="v in versions" :key="v.id">
            <n-space vertical :size="8">
              <n-space align="center" :size="8">
                <n-tag size="small">#{{ v.version_no }}</n-tag>
                <n-tag size="small" type="info">{{ v.origin }}</n-tag>
                <n-tag v-if="v.is_current" size="small" type="success">当前</n-tag>
                <n-tag v-if="v.conda_env" size="small">{{ v.conda_env }}</n-tag>
                <span class="muted">
                  {{ fmtTs(v.created_at) }} · {{ v.model_id }} · {{ v.backend ?? '-' }}
                </span>
                <n-button size="tiny" @click="selectedId = selectedId === v.id ? null : v.id">
                  {{ selectedId === v.id ? '收起' : '查看' }}
                </n-button>
              </n-space>
              <template v-if="selectedId === v.id">
                <div v-if="v.text_en" class="result-text">{{ v.text_en }}</div>
                <div v-if="v.text_zh" class="result-text">{{ v.text_zh }}</div>
                <n-space v-if="(v.tags ?? []).length" :size="4" style="margin-top: 6px;">
                  <n-tag v-for="(t, ti) in v.tags" :key="ti" size="small" :bordered="false">
                    {{ t.name }}{{ typeof t.confidence === 'number'
                      ? ` ${(t.confidence * 100).toFixed(0)}%` : '' }}
                  </n-tag>
                </n-space>
                <div v-if="v.negative" class="muted">negative: {{ v.negative }}</div>
                <n-collapse v-if="v.params">
                  <n-collapse-item title="参数快照（用户 / 默认 / 生效）" name="p">
                    <pre v-for="sec in paramSections(v)" :key="sec.label" class="health">{{ sec.label }}：
{{ sec.text }}</pre>
                  </n-collapse-item>
                </n-collapse>
              </template>
            </n-space>
          </n-list-item>
        </n-list>
      </template>
    </n-spin>
  </n-card>
</template>

<script setup lang="ts">
import {
  NAlert, NButton, NCard, NCollapse, NCollapseItem, NDescriptions, NDescriptionsItem,
  NDivider, NEmpty, NGi, NGrid, NList, NListItem, NSpace, NSpin, NTag,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '@/api/client'
import { toast } from '@/api/toast'

const route = useRoute()
const router = useRouter()
const itemId = computed(() => String(route.params.id))
const data = ref<any>(null)
const selectedId = ref<string | null>(null)
const image = ref<any>(null)
const imageFailed = ref(false)
const generations = ref<any[]>([])
const assets = ref<any>({ items: [] })

const versions = computed<any[]>(() => data.value?.versions ?? [])
const selected = computed(() =>
  versions.value.find((v) => v.id === selectedId.value) ?? versions.value[0])
const currentText = computed(() => {
  const v = selected.value
  if (!v) return ''
  return v.text_en ?? v.text_zh ?? ''
})

function paramSections(v: any) {
  const p = v.params ?? {}
  return [
    { label: '用户参数', text: JSON.stringify(p.user ?? {}, null, 2) },
    { label: '默认参数', text: JSON.stringify(p.default ?? {}, null, 2) },
    { label: '生效参数', text: JSON.stringify(p.effective ?? {}, null, 2) },
  ]
}

function fmtTs(ts: number) {
  return new Date(ts * 1000).toLocaleString()
}

function fmtSize(n: number | null) {
  if (typeof n !== 'number') return '-'
  return n >= 2**20 ? `${(n / 2**20).toFixed(1)} MB` : `${(n / 1024).toFixed(1)} KB`
}

function openOriginal() {
  window.open(api.itemImageUrl(itemId.value), '_blank', 'noopener')
}

async function load() {
  try {
    const [d, img, gens, gal] = await Promise.all([
      api.getItem(itemId.value),
      api.getItemImageStatus(itemId.value).catch(() => ({
        available: false, reason: '无法获取源图状态（后端可能未启动）',
      })),
      api.listGenerations({ item_id: itemId.value }).catch(() => ({ items: [] })),
      api.getItemAssets(itemId.value).catch(() => ({ items: [] })),
    ])
    data.value = d
    image.value = img
    generations.value = gens.items || []
    assets.value = gal
    imageFailed.value = false
    selectedId.value = versions.value[0]?.id ?? null
  } catch (e: any) {
    toast.error('条目加载失败', String(e?.message ?? e))
  }
}

function secondsLeft(ts: number) {
  return Math.max(0, Math.round(ts - Date.now() / 1000))
}
function goGenerations() { router.push('/generations') }
async function transfer(gid: string) {
  try {
    const r = await api.transferGeneration(gid)
    toast.success(r.storage_state === 'local' ? '已转存为本地资产' : '已发起转存')
    await load()
  } catch (e) { toast.error(String(e)) }
}

async function rerun() {
  try {
    const r = await api.rerunTask(data.value.task.id)
    toast.success(`已创建复现任务 ${r.task_id.slice(0, 8)}…（${r.items} 张）`)
  } catch (e: any) {
    toast.error('重跑失败', String(e?.message ?? e))
  }
}

async function copyText() {
  await navigator.clipboard.writeText(currentText.value)
  toast.success('已复制')
}

onMounted(load)
</script>

<style scoped>
.asset-thumb {
  display: block;
  width: 100%;
  max-height: 140px;
  border-radius: 6px;
  object-fit: contain;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid rgba(255, 255, 255, 0.12);
}
.image-box img {
  display: block;
  max-width: 100%;
  max-height: 420px;
  border-radius: 6px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  object-fit: contain;
  background: rgba(255, 255, 255, 0.03);
}
</style>
