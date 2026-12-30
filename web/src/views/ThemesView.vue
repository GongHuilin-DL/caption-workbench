<template>
  <n-card title="主题" bordered>
    <n-space vertical :size="14">
      <n-space :size="8" align="center" style="flex-wrap: wrap;">
        <n-input v-model:value="search" placeholder="搜索主题名 / 色系" style="width: 240px;" />
        <n-select v-model:value="darkFilter" :options="filterOptions" style="width: 150px;" />
        <n-button size="small" type="primary" @click="openNew">新建自定义主题</n-button>
        <n-button size="small" @click="exportCustom">导出自定义主题</n-button>
        <n-button size="small" @click="triggerImport">导入 JSON</n-button>
        <input ref="fileInput" type="file" accept="application/json,.json"
               style="display:none" @change="onImportFile" />
        <n-tag size="small">内置 {{ builtinCount }} 套</n-tag>
        <n-tag size="small" type="success">自定义 {{ themeStore.customCount }} 套</n-tag>
      </n-space>
      <p class="muted" style="margin:0;">
        主题基于 8 个 CSS 变量；自定义主题落库持久化，选择结果同步到
        settings.general.theme_id 与 localStorage。导入只接受颜色字面量，拒绝其它 CSS。
      </p>

      <n-card v-if="editor" size="small" :title="editor.isNew ? '新建自定义主题' : '编辑自定义主题'">
        <n-space vertical :size="8">
          <n-space :size="8" align="center" style="flex-wrap: wrap;">
            <n-input v-model:value="editor.name" placeholder="主题名称（1–40 字）"
                     style="width: 240px;" />
            <n-select v-model:value="editor.isDark" :options="darkOptions" style="width: 140px;" />
          </n-space>
          <n-grid :cols="4" :x-gap="8" :y-gap="8" responsive="screen" cols="1 s:2 m:4">
            <n-gi v-for="v in themeVars" :key="v">
              <n-form-item :label="varLabel(v)" label-placement="left" :label-width="110">
                <n-space size="small" align="center">
                  <input type="color" :value="toHex(editor.vars[v])"
                         style="width:34px;height:28px;border:none;background:none;cursor:pointer"
                         @input="onColor(v, ($event.target as HTMLInputElement).value)" />
                  <n-input :value="editor.vars[v]" size="small" style="width: 130px;"
                           @update:value="onVarValue(v, $event)" />
                </n-space>
              </n-form-item>
            </n-gi>
          </n-grid>
          <n-space :size="8">
            <n-button size="small" type="primary" :disabled="!canSave" @click="save">保存</n-button>
            <n-button size="small" @click="preview">预览</n-button>
            <n-button size="small" @click="cancelEdit">取消</n-button>
          </n-space>
          <p v-if="editorError" style="color: var(--cw-danger); font-size: 12px;">{{ editorError }}</p>
        </n-space>
      </n-card>

      <div v-for="g in groups" :key="g.name">
        <n-divider title-placement="left">{{ g.name }}（{{ g.items.length }}）</n-divider>
        <n-grid :cols="4" :x-gap="10" :y-gap="10" responsive="screen" cols="1 s:2 m:3 l:4">
          <n-gi v-for="t in g.items" :key="t.id">
            <n-card size="small" class="clickable"
                    :style="t.id === themeStore.current ? 'outline: 2px solid var(--cw-primary)' : ''"
                    @click="themeStore.setTheme(t.id)">
              <n-space vertical :size="6">
                <n-space size="small" align="center">
                  <strong>{{ t.name }}</strong>
                  <n-tag size="small">{{ t.isDark ? '暗' : '亮' }}</n-tag>
                  <n-tag v-if="t.id === themeStore.current" size="small" type="success">当前</n-tag>
                </n-space>
                <div style="display:flex; height:14px; border-radius:4px; overflow:hidden;">
                  <span v-for="v in themeVars" :key="v"
                        :style="`flex:1;background:${t.vars[v]}`" :title="v" />
                </div>
                <n-space v-if="!t.builtin" size="small" @click.stop>
                  <n-button size="tiny" @click="openEdit(t)">编辑</n-button>
                  <n-button size="tiny" @click="cloneTheme(t)">另存副本</n-button>
                  <n-button size="tiny" type="error" @click="remove(t.id)">删除</n-button>
                </n-space>
                <n-space v-else size="small" @click.stop>
                  <n-button size="tiny" @click="cloneTheme(t)">以此为基础自定义</n-button>
                </n-space>
              </n-space>
            </n-card>
          </n-gi>
        </n-grid>
      </div>
    </n-space>
  </n-card>
</template>

<script setup lang="ts">
import {
  NButton, NCard, NDivider, NFormItem, NGi, NGrid, NInput, NSelect, NSpace, NTag,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import { api } from '@/api/client'
import { toast } from '@/api/toast'
import { useThemeStore } from '@/stores/theme'
import { applyTheme, BUILTIN_THEME_IDS, COLOR_RE, setThemeVars,
         THEME_VARS, themeList, type ThemeMeta } from '@/theme/themes'

const themeStore = useThemeStore()
const search = ref('')
const darkFilter = ref<'all' | 'dark' | 'light' | 'custom'>('all')
const builtinCount = ref(BUILTIN_THEME_IDS.length)
const themeVars = THEME_VARS as unknown as string[]
const editor = ref<{ isNew: boolean; id?: string; name: string;
                     isDark: boolean; vars: Record<string, string> } | null>(null)
const editorError = ref('')
const fileInput = ref<HTMLInputElement | null>(null)
const filterOptions = [
  { label: '全部', value: 'all' }, { label: '暗色', value: 'dark' },
  { label: '亮色', value: 'light' }, { label: '仅自定义', value: 'custom' },
]
const darkOptions = [{ label: '暗色', value: true }, { label: '亮色', value: false }]
const VAR_LABELS: Record<string, string> = {
  '--cw-bg': '背景', '--cw-surface': '面板', '--cw-text': '正文',
  '--cw-text-muted': '次要文字', '--cw-primary': '主色',
  '--cw-border': '边框', '--cw-danger': '危险', '--cw-warning': '警告',
}
const varLabel = (v: string) => VAR_LABELS[v] || v

const groups = computed(() => {
  const q = search.value.trim().toLowerCase()
  const items = themeList().filter((t: ThemeMeta) => {
    if (q && !(t.name.toLowerCase().includes(q) || t.group.toLowerCase().includes(q)
               || t.id.includes(q))) return false
    if (darkFilter.value === 'dark' && !t.isDark) return false
    if (darkFilter.value === 'light' && t.isDark) return false
    if (darkFilter.value === 'custom' && t.builtin) return false
    return true
  })
  const order = ['默认', '绿系', '蓝系', '紫系', '红粉系', '橙棕系', '黄绿系', '特色', '自定义']
  const map = new Map<string, ThemeMeta[]>()
  for (const t of items) {
    if (!map.has(t.group)) map.set(t.group, [])
    map.get(t.group)!.push(t)
  }
  return [...map.entries()]
    .sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]))
    .map(([name, list]) => ({ name, items: list }))
})

const canSave = computed(() => {
  const e = editor.value
  if (!e || !e.name.trim() || e.name.trim().length > 40) return false
  if (Object.keys(e.vars).length !== THEME_VARS.length) return false
  return Object.values(e.vars).every((v) => typeof v === 'string' && COLOR_RE.test(v.trim()))
})

function toHex(v: string): string {
  // <input type=color> 只接受 #rrggbb；hsl() 主题给一个近似回退色
  if (/^#[0-9a-fA-F]{6}$/.test(v)) return v
  if (/^#[0-9a-fA-F]{3}$/.test(v)) return '#' + v.slice(1).split('').map((c) => c + c).join('')
  return '#808080'
}
function onColor(v: string, hex: string) { if (editor.value) editor.value.vars[v] = hex }
function onVarValue(v: string, value: string) {
  if (editor.value) editor.value.vars[v] = value
}
function copyVars(t: ThemeMeta): Record<string, string> { return { ...t.vars } }
function openNew() {
  editor.value = { isNew: true, name: '我的主题', isDark: true,
                   vars: copyVars(themeList()[0]) }
  editorError.value = ''
}
function openEdit(t: ThemeMeta) {
  editor.value = { isNew: false, id: t.id, name: t.name, isDark: t.isDark, vars: copyVars(t) }
  editorError.value = ''
}
function cloneTheme(t: ThemeMeta) {
  editor.value = { isNew: true, name: `${t.name} · 副本`, isDark: t.isDark, vars: copyVars(t) }
  editorError.value = ''
}
function preview() {
  if (!editor.value) return
  setThemeVars('__preview__', editor.value.vars)
}
function cancelEdit() { editor.value = null; applyTheme(themeStore.current) }

async function save() {
  if (!editor.value || !canSave.value) return
  const e = editor.value
  const body = { name: e.name.trim(), isDark: e.isDark, vars: e.vars, id: e.id }
  try {
    if (e.isNew) await api.createTheme(body)
    else await api.updateTheme(e.id!, body)
    await themeStore.loadCustom()
    editor.value = null
    toast.success('自定义主题已保存')
  } catch (err) { editorError.value = String(err) }
}
async function remove(id: string) {
  try {
    await api.deleteTheme(id)
    themeStore.dropCurrentIfDeleted(id)
    await themeStore.loadCustom()
    toast.success('已删除')
  } catch (e) { toast.error(String(e)) }
}
async function exportCustom() {
  const items = themeStore.custom.map((t) => ({ id: t.id, name: t.name,
                                                 isDark: t.isDark, vars: t.vars }))
  const blob = new Blob([JSON.stringify({ schema: 'cw-themes/1', items }, null, 2)],
                        { type: 'application/json' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = 'caption-workbench-themes.json'
  a.click()
  URL.revokeObjectURL(a.href)
}
function triggerImport() { fileInput.value?.click() }
async function onImportFile(ev: Event) {
  const f = (ev.target as HTMLInputElement).files?.[0]
  if (!f) return
  try {
    const cfg = JSON.parse(await f.text())
    const r = await api.importThemes({ items: cfg.items || [] })
    await themeStore.loadCustom()
    toast.success(`导入 ${r.created.length} 套；跳过 ${r.skipped.length} 项`)
  } catch (e) { toast.error(String(e)) }
  ;(ev.target as HTMLInputElement).value = ''
}

onMounted(async () => {
  await themeStore.loadCustom()
  builtinCount.value = (await api.listThemes().catch(() => ({ builtin_count: 52 }))).builtin_count || 52
})
</script>
