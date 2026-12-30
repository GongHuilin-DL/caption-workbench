<template>
  <div v-if="fields.length === 0" class="muted">该模型无可调参数</div>
  <div v-else>
    <template v-for="g in groups" :key="g.title">
      <n-divider v-if="g.title !== '参数'" title-placement="left" style="margin: 10px 0 4px;">
        {{ g.title }}
      </n-divider>
      <n-form label-placement="left" :label-width="150" size="small">
        <template v-for="f in g.fields" :key="f.key">
          <n-form-item v-if="isVisible(f, model)" :label="f.key">
            <n-space vertical :size="2" style="width: 100%;">
              <n-switch v-if="widget(f) === 'checkbox' || widget(f) === 'switch'"
                        :value="!!model[f.key]"
                        @update:value="(v: boolean) => set(f.key, v)" />
              <n-select v-else-if="widget(f) === 'select'"
                        :value="model[f.key] ?? f.schema.default"
                        :options="optionsOf(f)"
                        @update:value="(v: any) => set(f.key, v)"
                        clearable style="max-width: 340px;" />
              <n-slider v-else-if="widget(f) === 'slider'"
                        :value="numOf(f)"
                        :min="f.ui.min ?? f.schema.minimum ?? 0"
                        :max="f.ui.max ?? f.schema.maximum ?? 1"
                        :step="f.ui.step ?? 0.01"
                        format-tooltip
                        @update:value="(v: number) => set(f.key, v)"
                        style="max-width: 340px;" />
              <n-input-number v-else-if="widget(f) === 'number'"
                        :value="model[f.key] ?? null"
                        :min="f.ui.min ?? (f.schema.minimum as number | undefined)"
                        :max="f.ui.max ?? (f.schema.maximum as number | undefined)"
                        :step="f.ui.step"
                        :precision="f.schema.type === 'integer' ? 0 : undefined"
                        clearable
                        @update:value="(v: number | null) => set(f.key, v)"
                        style="max-width: 240px;" />
              <n-input v-else-if="widget(f) === 'textarea'"
                        :value="strOf(f)" type="textarea"
                        :autosize="{ minRows: 2, maxRows: 6 }"
                        @update:value="(v: string) => set(f.key, v)" />
              <n-dynamic-tags v-else-if="widget(f) === 'tags'"
                        :value="(model[f.key] as string[]) ?? []"
                        @update:value="(v: string[]) => set(f.key, v)" />
              <n-input v-else
                        :value="strOf(f)"
                        @update:value="(v: string) => set(f.key, v)"
                        clearable style="max-width: 420px;" />
              <span v-if="f.ui.help" class="help">{{ f.ui.help }}</span>
            </n-space>
          </n-form-item>
        </template>
      </n-form>
    </template>
  </div>
</template>

<script setup lang="ts">
import {
  NDivider, NDynamicTags, NForm, NFormItem, NInput, NInputNumber,
  NSelect, NSlider, NSpace, NSwitch,
} from 'naive-ui'
import { computed } from 'vue'
import { fieldsOf, isVisible, type FieldDef } from './defaults'

const props = defineProps<{ schema: Record<string, any> | null }>()
const model = defineModel<Record<string, any>>({ required: true })

const fields = computed<FieldDef[]>(() => fieldsOf(props.schema))

const groups = computed(() => {
  const gmap = new Map<string, FieldDef[]>()
  for (const f of fields.value) {
    if (!isVisible(f, model.value)) continue
    const g = f.ui.group ?? '参数'
    if (!gmap.has(g)) gmap.set(g, [])
    gmap.get(g)!.push(f)
  }
  return Array.from(gmap.entries()).map(([title, fs]) => ({ title, fields: fs }))
})

function widget(f: FieldDef): string {
  if (f.ui.widget) return f.ui.widget
  const t = f.schema.type
  if (t === 'boolean') return 'switch'
  if (t === 'integer' || t === 'number') return 'number'
  if (f.schema.enum) return 'select'
  if (t === 'array') return 'tags'
  return 'text'
}

function optionsOf(f: FieldDef) {
  return (f.schema.enum ?? []).map((v: any) => ({ label: String(v), value: v }))
}

function numOf(f: FieldDef): number {
  const v = model.value[f.key]
  if (typeof v === 'number') return v
  return typeof f.schema.default === 'number' ? f.schema.default : 0
}

function strOf(f: FieldDef): string {
  const v = model.value[f.key]
  return typeof v === 'string' ? v : typeof f.schema.default === 'string' ? f.schema.default : ''
}

function set(key: string, v: any) {
  model.value = { ...model.value, [key]: v }
}
</script>
