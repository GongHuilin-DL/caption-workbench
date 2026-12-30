<template>
  <n-card title="参数预设编辑器" bordered>
    <n-space vertical :size="12">
      <p class="muted" style="margin:0;">
        另存 → 编辑 → 应用 → 快照还原；内置预设只读，改之前先另存。
        scope_json 可限定 grammar_family / task_type，与 29 个模板 ID 联动。
      </p>
      <n-grid :cols="2" :x-gap="12" responsive="screen" cols="1 m:2">
        <n-gi>
          <n-card size="small" title="预设列表">
            <n-list bordered>
              <n-list-item v-for="p in list.items || []" :key="p.id" class="clickable"
                          @click="select(p)">
                <n-space :size="6" align="center" style="flex-wrap: wrap;">
                  <strong>{{ p.name }}</strong>
                  <n-tag size="tiny">{{ p.builtin ? '内置' : '自定义' }}</n-tag>
                  <n-tag size="tiny">v{{ p.version }}</n-tag>
                  <n-tag v-if="p.is_default" size="tiny" type="success">默认</n-tag>
                </n-space>
                <div class="muted">{{ p.description }}</div>
                <div class="muted mono">{{ Object.keys(p.params_json || {}).join(', ') }}</div>
              </n-list-item>
            </n-list>
          </n-card>
        </n-gi>
        <n-gi>
          <n-space vertical :size="12">
            <n-card size="small" :title="detail ? `编辑 ${detail.name}` : '未选择预设'">
              <n-space vertical :size="8">
                <n-input v-model:value="form.name" placeholder="名称" />
                <n-input v-model:value="form.description" placeholder="描述" />
                <n-input v-model:value="paramsText" type="textarea" :rows="6"
                         placeholder="params JSON" />
                <n-input v-model:value="scopeText" type="textarea" :rows="3"
                         placeholder="scope JSON（grammar_family / task_type）" />
                <n-space :size="6" style="flex-wrap: wrap;">
                  <n-button size="small" type="primary" :disabled="!detail || detail.builtin"
                            @click="doEdit">保存编辑（写快照）</n-button>
                  <n-button size="small" :disabled="!detail" @click="doApply">应用</n-button>
                  <n-input v-model:value="newName" placeholder="另存为…" style="width: 180px;" />
                  <n-button size="small" :disabled="!detail" @click="doSaveAs">另存副本</n-button>
                </n-space>
                <div v-if="detail?.versions?.length" class="muted">
                  快照：
                  <n-space :size="4" style="display:inline-flex;">
                    <n-button v-for="v in detail.versions" :key="v.id" size="tiny"
                              @click="doRestore(v.version)">
                      还原 v{{ v.version }}（{{ v.reason }}）
                    </n-button>
                  </n-space>
                </div>
              </n-space>
            </n-card>
            <n-card v-if="applied" size="small" title="应用结果快照">
              <pre class="health">{{ JSON.stringify(applied, null, 2) }}</pre>
            </n-card>
          </n-space>
        </n-gi>
      </n-grid>
    </n-space>
  </n-card>
</template>

<script setup lang="ts">
import {
  NButton, NCard, NGi, NGrid, NInput, NList, NListItem, NSpace, NTag,
} from 'naive-ui'
import { onMounted, ref } from 'vue'
import { api } from '@/api/client'
import { toast } from '@/api/toast'

const list = ref<any>({ items: [] })
const detail = ref<any>(null)
const form = ref({ name: '', description: '' })
const paramsText = ref('{}')
const scopeText = ref('{}')
const newName = ref('')
const applied = ref<any>(null)

async function refresh() { list.value = await api.listPresets() }
async function select(p: any) {
  detail.value = await api.getPreset(p.id)
  form.value = { name: detail.value.name, description: detail.value.description || '' }
  paramsText.value = JSON.stringify(detail.value.params_json || {}, null, 2)
  scopeText.value = JSON.stringify(detail.value.scope_json || {}, null, 2)
  applied.value = null
}
function parse(s: string) {
  try { return JSON.parse(s) } catch { toast.error('JSON 格式不合法'); return null }
}
async function doEdit() {
  if (!detail.value) return
  const params = parse(paramsText.value), scope = parse(scopeText.value)
  if (params === null || scope === null) return
  try {
    await api.editPreset(detail.value.id, {
      name: form.value.name, description: form.value.description,
      params_json: params, scope_json: scope,
    })
    await select(detail.value); await refresh(); toast.success('已保存并写入快照')
  } catch (e) { toast.error(String(e)) }
}
async function doApply() {
  if (!detail.value) return
  applied.value = await api.applyPreset(detail.value.id, {})
}
async function doSaveAs() {
  if (!detail.value || !newName.value.trim()) return
  try {
    const r = await api.saveAsPreset({ source_id: detail.value.id, name: newName.value.trim() })
    await refresh(); await select(r.preset); toast.success('已另存为自定义预设')
  } catch (e) { toast.error(String(e)) }
}
async function doRestore(version: number) {
  if (!detail.value) return
  try {
    const r = await api.restorePreset(detail.value.id, version)
    detail.value = r.preset
    await select(detail.value); await refresh(); toast.success(`已还原 v${version}`)
  } catch (e) { toast.error(String(e)) }
}
onMounted(refresh)
</script>
