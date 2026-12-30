<template>
  <n-card title="视频目标风格模板 · WP20" bordered>
    <n-space vertical :size="12">
      <n-alert type="info" :show-icon="false">
        同一视频反推四路渲染：Wan T2V / Wan I2V / Hailuo 方括号运镜 / Seedance @引用。
        I2V 丢弃外观与场景字段；引用编号按上传顺序；无声模型过滤音画；镜头词表从官方指南抽取。
      </n-alert>
      <n-space :size="8" align="center" style="flex-wrap: wrap;">
        <n-tag size="small">{{ catalog.total }} 个视频模板</n-tag>
        <n-tag size="small" type="info">{{ catalog.shot_motion?.length }} 个 shot_motion</n-tag>
        <n-button size="small" @click="loadBooks">{{ booksVisible ? '隐藏' : '查看' }}官方词表</n-button>
      </n-space>

      <n-card size="small" title="视频反推 normalized 输入">
        <n-grid :cols="3" :x-gap="8" responsive="screen" cols="1 s:2 m:3">
          <n-gi v-for="(label, key) in fieldLabels" :key="key">
            <n-form-item :label="label" label-placement="left" :label-width="80">
              <n-input v-model:value="fields[key]" size="small" />
            </n-form-item>
          </n-gi>
        </n-grid>
        <n-space :size="8">
          <n-input v-model:value="raw" placeholder="raw 反推原文" style="width: 420px;" />
          <n-button size="small" type="primary" @click="doFourWays">四路渲染</n-button>
        </n-space>
      </n-card>

      <n-card v-if="books" size="small" title="官方词表（不自造）">
        <div v-for="(v, k) in books" :key="k" class="muted" style="margin-bottom:4px;">
          <strong>{{ k }}</strong>：{{ Object.keys(v).length ? JSON.stringify(v) : '—' }}
        </div>
      </n-card>

      <n-grid v-if="four" :cols="2" :x-gap="10" :y-gap="10" responsive="screen" cols="1 m:2">
        <n-gi v-for="tid in four.template_ids" :key="tid">
          <n-card size="small" :title="tid">
            <div class="result-text">{{ four.renders[tid]?.user_edits }}</div>
            <n-space :size="6" style="flex-wrap: wrap; margin-top:6px;">
              <n-tag size="tiny" :type="four.renders[tid]?.validator?.passed ? 'success' : 'error'">
                校验 {{ four.renders[tid]?.validator?.passed ? '通过' : '未通过' }}
              </n-tag>
              <n-tag size="tiny">
                {{ four.renders[tid]?.audio_filter?.supported ? '音画同 pass' : '无声模型' }}
              </n-tag>
              <n-tag v-if="four.renders[tid]?.dropped_fields?.length" size="tiny" type="warning">
                I2V 丢弃 {{ four.renders[tid].dropped_fields.join('/') }}
              </n-tag>
            </n-space>
            <div v-if="four.renders[tid]?.wordbook &&
                        Object.keys(four.renders[tid].wordbook).length"
                 class="muted">
              词表：{{ Object.keys(four.renders[tid].wordbook).join(', ') }}
            </div>
          </n-card>
        </n-gi>
      </n-grid>

      <n-grid :cols="2" :x-gap="10" responsive="screen" cols="1 m:2">
        <n-gi>
          <n-card size="small" title="引用编号与上传顺序校验">
            <n-space vertical :size="8">
              <n-select v-model:value="refTemplate" :options="templateOptions" />
              <n-input v-model:value="refText" placeholder="逗号分隔，如 @Image1,@Video1" />
              <n-input v-model:value="orderText" placeholder="上传顺序（逗号分隔，可留空）" />
              <n-button size="small" @click="doRefCheck">校验</n-button>
              <div v-if="refCheck" class="muted">
                ok={{ refCheck.ok }} · syntax={{ refCheck.syntax }} ·
                misordered={{ refCheck.misordered }}
                <div v-for="(f, i) in refCheck.findings" :key="i">{{ f }}</div>
                <div>重排后：{{ refCheck.reordered?.join(', ') }}</div>
              </div>
            </n-space>
          </n-card>
        </n-gi>
        <n-gi>
          <n-card size="small" title="Hailuo 方括号运镜校验">
            <n-space vertical :size="8">
              <n-input v-model:value="bracketText"
                       placeholder="如 [Push in] 一位女孩 [Tracking shot]" />
              <n-button size="small" @click="doBracketCheck">校验</n-button>
              <div v-if="bracketCheck" class="muted">
                ok={{ bracketCheck.ok }} · commands={{ bracketCheck.commands?.join(' ') }}
                <div v-for="(f, i) in bracketCheck.findings" :key="i">{{ f }}</div>
                <div>{{ bracketCheck.note }}</div>
              </div>
            </n-space>
          </n-card>
        </n-gi>
      </n-grid>
    </n-space>
  </n-card>
</template>

<script setup lang="ts">
import {
  NAlert, NButton, NCard, NFormItem, NGi, NGrid, NInput, NSelect, NSpace, NTag,
} from 'naive-ui'
import { onMounted, ref } from 'vue'
import { api } from '@/api/client'
import { toast } from '@/api/toast'

const catalog = ref<any>({ items: [], total: 0 })
const books = ref<any>(null)
const booksVisible = ref(false)
const four = ref<any>(null)
const raw = ref('一位穿红裙的女孩在雨夜街角慢慢转身')
const refTemplate = ref('seedance_ref')
const refText = ref('@Image1,@Video1')
const orderText = ref('@Image1,@Video1,@Audio1')
const refCheck = ref<any>(null)
const bracketText = ref('[Push in] 一位女孩 [Tracking shot]')
const bracketCheck = ref<any>(null)
const fieldLabels: Record<string, string> = {
  subject: '主体', subject_details: '主体细节', scene: '场景', style: '风格',
  lighting: '光线', motion_subject: '主体动作', motion_scene: '场景运动',
  camera_motion: '运镜', text_to_render: '画面文字', references: '引用',
  audio: '声音',
}
const fields = ref<Record<string, any>>({
  subject: '一位穿红裙的女孩', subject_details: '长发、白鞋', scene: '雨夜的街角',
  style: '电影感', lighting: '霓虹侧光', motion_subject: '慢慢转身并撑开伞',
  motion_scene: '雨水沿着路灯飘落', camera_motion: '推近', text_to_render: 'OPEN',
  references: '@Image1,@Video1', audio: '她说："你好"',
})
const templateOptions = ref<any[]>([])

function payload(): Record<string, any> {
  const f: Record<string, any> = {}
  for (const [k, v] of Object.entries(fields.value)) {
    f[k] = k === 'references' ? String(v).split(',').map((x) => x.trim()).filter(Boolean) : v
  }
  return f
}
async function doFourWays() {
  try { four.value = await api.renderFourWays({ raw: raw.value, fields: payload() }) }
  catch (e) { toast.error(String(e)) }
}
async function loadBooks() {
  booksVisible.value = !booksVisible.value
  if (booksVisible.value && !books.value)
    books.value = (await api.videoTemplateWordbooks()).wordbooks
}
async function doRefCheck() {
  refCheck.value = await api.validateVideoReferences({
    template_id: refTemplate.value,
    references: refText.value.split(',').map((x) => x.trim()).filter(Boolean),
    upload_order: orderText.value.split(',').map((x) => x.trim()).filter(Boolean),
  })
}
async function doBracketCheck() {
  bracketCheck.value = await api.validateVideoBrackets({ text: bracketText.value })
}
onMounted(async () => {
  catalog.value = await api.listVideoTemplates()
  templateOptions.value = (catalog.value.items || [])
    .map((x: string) => ({ label: x, value: x }))
  await doFourWays()
})
</script>
