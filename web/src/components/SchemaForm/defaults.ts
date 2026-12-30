export interface UiHints {
  widget?: string
  group?: string
  help?: string
  order?: number
  min?: number
  max?: number
  step?: number
  visible_when?: Record<string, unknown>
}

export interface FieldDef {
  key: string
  schema: Record<string, any>
  ui: UiHints
}

export function fieldsOf(schema: Record<string, any> | null | undefined): FieldDef[] {
  const props = schema?.properties ?? {}
  return Object.entries(props).map(([key, s]) => ({
    key,
    schema: s as Record<string, any>,
    ui: ((s as any)['x-ui'] ?? {}) as UiHints,
  }))
}

export function schemaDefaults(schema: Record<string, any> | null | undefined): Record<string, any> {
  const out: Record<string, any> = {}
  for (const f of fieldsOf(schema)) {
    if (f.schema.default !== undefined) out[f.key] = f.schema.default
  }
  return out
}

export function isVisible(f: FieldDef, model: Record<string, any>): boolean {
  const cond = f.ui.visible_when
  if (!cond) return true
  return Object.entries(cond).every(([k, v]) => model[k] === v)
}
