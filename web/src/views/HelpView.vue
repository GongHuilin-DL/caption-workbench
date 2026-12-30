<template>
  <n-card title="使用指南 · 双语" bordered>
    <n-space vertical :size="12">
      <n-space :size="8" align="center" style="flex-wrap: wrap;">
        <n-select v-model:value="lang" :options="langOptions" style="width: 160px;"
                  @update:value="onLangChange" />
        <n-input v-model:value="search" placeholder="全文搜索条目 / key" style="width: 280px;" />
        <n-select v-model:value="section" :options="sectionOptions" clearable
                  placeholder="按章节筛选" style="width: 220px;" />
        <n-tag size="small">{{ payload.count }} 条</n-tag>
        <n-tag size="small" type="info">{{ payload.sections?.length }} 章</n-tag>
      </n-space>
      <p class="muted" style="margin: 0;">
        中英切换只换文案，不重置页面与筛选；同一 help_key 双列齐全，字段级 <code>?</code>
        可深链到对应条目。内容源 HelpRegistry 与 param_fields.help_key 关联。
      </p>

      <div v-for="s in visibleSections" :key="s.id">
        <n-divider title-placement="left">
          {{ lang === 'en' ? s.title_en : s.title_zh }}（{{ entriesOf(s.id).length }}）
        </n-divider>
        <n-list bordered>
          <n-list-item v-for="e in entriesOf(s.id)" :key="e.key" :id="`help-${e.key}`">
            <n-space vertical :size="4">
              <n-space :size="6" align="center">
                <strong>{{ e.text }}</strong>
                <n-tag size="tiny">{{ e.key }}</n-tag>
              </n-space>
              <div class="muted">context：{{ e.context }}</div>
              <n-space :size="6">
                <n-button size="tiny" @click="showBoth(e)">查看双语 / deep link</n-button>
                <n-button size="tiny" @click="copyKey(e.key)">复制 help_key</n-button>
              </n-space>
            </n-space>
          </n-list-item>
        </n-list>
      </div>

      <n-card v-if="both" size="small" :title="both.key">
        <p><strong>zh</strong>：{{ both.zh }}</p>
        <p><strong>en</strong>：{{ both.en }}</p>
        <p class="muted">section：{{ both.section }} · context：{{ both.context }}</p>
        <n-button size="tiny" @click="both = null">收起</n-button>
      </n-card>
    </n-space>
  </n-card>
</template>

<script setup lang="ts">
import {
  NButton, NCard, NDivider, NInput, NList, NListItem, NSelect, NSpace, NTag,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '@/api/client'
import { useAppStore } from '@/stores/app'

const route = useRoute()
const router = useRouter()
const store = useAppStore()
// v30：帮助语言是用户偏好，启动时从 settings.ui.language 自动加载
const lang = ref(store.settings?.ui?.language === 'en' ? 'en' : 'zh')
const search = ref('')
const section = ref<string | null>(null)
const payload = ref<any>({ sections: [], entries: [], count: 0 })
const both = ref<any>(null)
const langOptions = [{ label: '中文', value: 'zh' }, { label: 'English', value: 'en' }]
const sectionOptions = computed(() => (payload.value.sections || []).map((s: any) => ({
  label: lang.value === 'en' ? s.title_en : s.title_zh, value: s.id,
})))
const visibleSections = computed(() => (payload.value.sections || []).filter((s: any) =>
  (!section.value || s.id === section.value) && entriesOf(s.id).length > 0))

function entriesOf(id: string) {
  const q = search.value.trim().toLowerCase()
  return (payload.value.entries || []).filter((e: any) => e.section === id &&
    (!q || e.text.toLowerCase().includes(q) || e.key.toLowerCase().includes(q)
      || (e.context || '').toLowerCase().includes(q)))
}
async function onLangChange() {
  await load()
  // 写失败不影响阅读；配置落 app_settings，重启服务后仍生效
  try { await api.updateSettings({ ui: { language: lang.value } }) }
  catch { /* 忽略 */ }
}
async function load() {
  payload.value = await api.getHelp(lang.value)
  // 深链：/help?key=xxx 打开双语
  const key = route.query.key as string | undefined
  if (key) await showBothByKey(key)
}
async function showBoth(e: any) {
  both.value = await api.getHelpEntry(e.key, lang.value)
  router.replace({ query: { ...route.query, key: e.key } })
}
async function showBothByKey(key: string) {
  both.value = await api.getHelpEntry(key, lang.value).catch(() => null)
}
async function copyKey(k: string) {
  await navigator.clipboard.writeText(k)
}

onMounted(load)
</script>
