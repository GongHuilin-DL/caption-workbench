<template>
  <n-card title="提示词模板 · 29 个目标风格" bordered>
    <n-space vertical :size="14">
      <n-space :size="8" align="center" style="flex-wrap: wrap;">
        <n-select v-model:value="family" :options="familyOptions" placeholder="语法族"
                  clearable style="width: 200px;" />
        <n-select v-model:value="task" :options="taskOptions" placeholder="任务类型"
                  clearable style="width: 150px;" />
        <n-input v-model:value="search" placeholder="搜索模板 ID" style="width: 220px;" />
        <n-button size="small" @click="refresh">刷新</n-button>
        <n-tag size="small">{{ items.length }} / {{ total }} 套</n-tag>
        <n-tag size="small" type="info">6 个语法族</n-tag>
        <n-tag size="small" type="success">15 条校验规则</n-tag>
      </n-space>

      <n-grid :cols="2" :x-gap="12" responsive="screen" cols="1 m:2">
        <n-gi>
          <n-card size="small" title="模板列表">
            <n-list bordered style="max-height: 420px; overflow: auto;">
              <n-list-item v-for="t in filtered" :key="t.id"
                           class="clickable" @click="select(t.id)">
                <n-space :size="6" align="center" style="flex-wrap: wrap;">
                  <strong>{{ t.id }}</strong>
                  <n-tag size="tiny">{{ t.grammar_family }}</n-tag>
                  <n-tag size="tiny">{{ t.task_type }}</n-tag>
                  <n-tag size="tiny"
                         :type="t.verified === 'official' ? 'success' : (t.verified === 'unverified' ? 'warning' : 'info')">
                    {{ t.verified }}
                  </n-tag>
                  <span class="muted">v{{ t.version }}</span>
                </n-space>
              </n-list-item>
            </n-list>
          </n-card>
        </n-gi>
        <n-gi>
          <n-space vertical :size="12">
            <n-card v-if="detail" size="small" :title="detail.id">
              <n-space :size="6" style="flex-wrap: wrap;">
                <n-tag size="small">{{ detail.grammar_family }}</n-tag>
                <n-tag size="small">{{ detail.task_type }}</n-tag>
                <n-tag size="small">{{ detail.language }}</n-tag>
                <n-tag size="small">negative: {{ detail.negative_mode }}</n-tag>
                <n-tag size="small">权重: {{ detail.weight_syntax }}</n-tag>
                <n-tag size="small">v{{ detail.version }}</n-tag>
              </n-space>
              <p class="muted" style="margin: 6px 0;">{{ detail.render_syntax }}</p>
              <n-space :size="8" align="center">
                <n-input v-model:value="editExample" placeholder="示例文本" style="width: 260px;" />
                <n-button size="small" :disabled="!detail" @click="saveExample">保存（乐观锁）</n-button>
                <n-select v-model:value="diffFrom" :options="versionOptions" style="width: 90px;" />
                <n-select v-model:value="diffTo" :options="versionOptions" style="width: 90px;" />
                <n-button size="small" @click="showDiff">版本 diff</n-button>
                <n-select v-model:value="rollbackVersion" :options="versionOptions"
                          style="width: 90px;" />
                <n-button size="small" @click="doRollback">回滚</n-button>
              </n-space>
              <div v-if="diff" class="muted" style="margin-top: 6px;">
                <div v-for="c in diff" :key="c.field">
                  {{ c.field }}：{{ JSON.stringify(c.from) }} → {{ JSON.stringify(c.to) }}
                </div>
                <div v-if="!diff.length">两版无差异</div>
              </div>
            </n-card>

            <n-card size="small" title="四层渲染试验（raw → normalized → rendered → user_edits）">
              <n-space vertical :size="8">
                <n-input v-model:value="raw" type="textarea" :rows="3"
                         placeholder="粘贴反推 raw 描述" />
                <n-space :size="8" align="center">
                  <n-select v-model:value="renderMode" :options="modeOptions" style="width: 190px;" />
                  <n-select v-model:value="renderTarget" :options="targetOptions"
                            style="width: 220px;" />
                  <n-button size="small" type="primary" @click="doRender">渲染并校验</n-button>
                </n-space>
                <template v-if="rendered">
                  <div class="result-text">{{ rendered.user_edits }}</div>
                  <n-space :size="6" style="flex-wrap: wrap;">
                    <n-tag size="tiny">{{ rendered.mode }}</n-tag>
                    <n-tag size="tiny" :type="rendered.validator.passed ? 'success' : 'error'">
                      校验 {{ rendered.validator.passed ? '通过' : '未通过' }}
                    </n-tag>
                    <n-tag v-if="rendered.degraded" size="tiny" type="warning">已降级</n-tag>
                  </n-space>
                  <div v-if="rendered.validator.findings.length" class="muted">
                    <div v-for="(f, i) in rendered.validator.findings" :key="i">
                      {{ f.rule_id }} [{{ f.severity }}] {{ f.message }}
                    </div>
                  </div>
                  <details>
                    <summary class="muted">normalized 层 JSON</summary>
                    <pre class="health">{{ JSON.stringify(rendered.normalized, null, 2) }}</pre>
                  </details>
                </template>
              </n-space>
            </n-card>

            <n-card size="small" title="五种指令（默认本地 Ollama）">
              <n-space :size="8" align="center" style="flex-wrap: wrap;">
                <n-select v-model:value="instrKey" :options="instrOptions" style="width: 150px;" />
                <n-button size="small" @click="doInstr">运行指令</n-button>
                <n-button size="small" @click="showRules">{{ rulesVisible ? '隐藏' : '查看' }} 15 条规则</n-button>
                <n-button size="small" @click="showWordbooks">{{ booksVisible ? '隐藏' : '查看' }} 官方词表</n-button>
              </n-space>
              <p v-if="instrOut" class="result-text">{{ instrOut.text }}
                <span v-if="instrOut.degraded" class="muted">（{{ instrOut.error_message }}）</span>
              </p>
              <div v-if="rulesVisible" class="muted">
                <div v-for="r in rules" :key="r.id">{{ r.id }} {{ r.name }} · {{ r.severity }}：{{ r.note }}</div>
              </div>
              <div v-if="booksVisible" class="muted">
                <div v-for="(v, k) in wordbooks" :key="k">{{ k }}：{{ v.join(' / ') }}</div>
              </div>
            </n-card>
          </n-space>
        </n-gi>
      </n-grid>
    </n-space>
  </n-card>
</template>

<script setup lang="ts">
import {
  NButton, NCard, NGi, NGrid, NInput, NList, NListItem, NSelect, NSpace, NTag,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import { api } from '@/api/client'
import { toast } from '@/api/toast'

const items = ref<any[]>([])
const total = ref(0)
const family = ref<string | null>(null)
const task = ref<string | null>(null)
const search = ref('')
const detail = ref<any>(null)
const raw = ref('1girl, smile, outdoors, cinematic lighting, (soft light:1.2)')
const renderMode = ref('strict_template')
const renderTarget = ref('sd15_tag')
const rendered = ref<any>(null)
const editExample = ref('')
const diffFrom = ref(1)
const diffTo = ref(2)
const rollbackVersion = ref(1)
const diff = ref<any[] | null>(null)
const instrKey = ref('polish')
const instrOut = ref<any>(null)
const rules = ref<any[]>([])
const wordbooks = ref<Record<string, string[]>>({})
const rulesVisible = ref(false)
const booksVisible = ref(false)
const families = ref<any>({})
const familyOptions = computed(() => Object.keys(families.value.families || {})
  .map((k) => ({ label: k, value: k })))
const taskOptions = ['t2i', 'i2i', 't2v', 'i2v'].map((x) => ({ label: x, value: x }))
const modeOptions = ['strict_template', 'llm_fields', 'llm_rewrite']
  .map((x) => ({ label: x, value: x }))
const targetOptions = computed(() => items.value.map((t) => ({ label: t.id, value: t.id })))
const filtered = computed(() => items.value.filter((t) =>
  (!family.value || t.grammar_family === family.value) &&
  (!task.value || t.task_type === task.value) &&
  (!search.value || t.id.includes(search.value.trim()))))
const versionOptions = computed(() => (detail.value?.versions || [])
  .map((v: any) => ({ label: `v${v.version}`, value: v.version })))
const instrOptions = [
  { label: '润色', value: 'polish' }, { label: '精炼', value: 'condense' },
  { label: '拓展', value: 'expand' }, { label: '丰富', value: 'enrich' },
  { label: '摘要', value: 'summarize' },
]

async function refresh() {
  try {
    const r = await api.listTemplates()
    items.value = r.items || []
    total.value = r.total
    families.value = await api.templateFamilies()
  } catch (e) { toast.error(String(e)) }
}
async function select(id: string) {
  try {
    detail.value = await api.getTemplate(id)
    renderTarget.value = id
    editExample.value = detail.value.example || ''
    diff.value = null
    const vs = detail.value.versions || []
    if (vs.length) {
      diffFrom.value = vs[0].version
      diffTo.value = vs[vs.length - 1].version
      rollbackVersion.value = vs[0].version
    }
  } catch (e) { toast.error(String(e)) }
}
async function saveExample() {
  if (!detail.value) return
  try {
    await api.updateTemplate(detail.value.id, { example: editExample.value },
                             detail.value.version)
    await select(detail.value.id)
    await refresh()
    toast.success('已保存并生成新版本快照')
  } catch (e) { toast.error(String(e)) }
}
async function showDiff() {
  if (!detail.value) return
  try { diff.value = (await api.templateDiff(detail.value.id, diffFrom.value, diffTo.value)).changes }
  catch (e) { toast.error(String(e)) }
}
async function doRollback() {
  if (!detail.value) return
  try {
    await api.rollbackTemplate(detail.value.id, rollbackVersion.value)
    await select(detail.value.id)
    await refresh()
    toast.success('已回滚（生成新版本，不删除历史）')
  } catch (e) { toast.error(String(e)) }
}
async function doRender() {
  try {
    rendered.value = await api.renderTemplate({ template_id: renderTarget.value,
                                               raw: raw.value, mode: renderMode.value })
  } catch (e) { toast.error(String(e)) }
}
async function doInstr() {
  try { instrOut.value = await api.runInstruction({ text: raw.value, instruction_key: instrKey.value }) }
  catch (e) { toast.error(String(e)) }
}
async function showRules() {
  rulesVisible.value = !rulesVisible.value
  if (rulesVisible.value && !rules.value.length) rules.value = (await api.templateRules()).rules
}
async function showWordbooks() {
  booksVisible.value = !booksVisible.value
  if (booksVisible.value && !Object.keys(wordbooks.value).length)
    wordbooks.value = (await api.templateWordbooks()).wordbooks
}

onMounted(async () => {
  await refresh()
  await select('sd15_tag')
  rules.value = (await api.templateRules().catch(() => ({ rules: [] }))).rules || []
})
</script>
