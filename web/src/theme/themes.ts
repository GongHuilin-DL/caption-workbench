export interface ThemeMeta {
  id: string
  name: string
  isDark: boolean
  group: string
  builtin: boolean
  vars: Record<string, string>
}

export const THEME_VARS = [
  '--cw-bg', '--cw-surface', '--cw-text', '--cw-text-muted',
  '--cw-primary', '--cw-border', '--cw-danger', '--cw-warning',
] as const

export type ThemeVar = (typeof THEME_VARS)[number]

/** 只允许这几个变量、且值必须是纯颜色字面量（防 CSS 注入）。 */
export const COLOR_RE = /^(#[0-9a-fA-F]{3,8}|(?:rgb|rgba|hsl|hsla)\(\s*[\d.%\s,]+\))$/

export function validVars(vars: Record<string, string>): string | null {
  if (!vars || typeof vars !== 'object') return 'vars 必须是对象'
  const keys = Object.keys(vars)
  if (keys.length !== THEME_VARS.length) return `必须恰好提供 ${THEME_VARS.length} 个变量`
  for (const k of keys) {
    if (!(THEME_VARS as readonly string[]).includes(k)) return `不支持的变量：${k}`
  }
  for (const [k, v] of Object.entries(vars)) {
    if (typeof v !== 'string' || !COLOR_RE.test(v.trim())) return `${k} 不是合法颜色：${v}`
  }
  return null
}

const hsl = (h: number, s: number, l: number) =>
  `hsl(${h}, ${s}%, ${l}%)`

/** 24 个色系 × 暗/亮两套 = 48 套，再加 2 套默认共 50 套。 */
const PALETTES: Array<{ id: string; name: string; hue: number; sat: number; group: string }> = [
  { id: 'jade', name: '翡翠', hue: 168, sat: 62, group: '绿系' },
  { id: 'emerald', name: '祖母绿', hue: 150, sat: 60, group: '绿系' },
  { id: 'pine', name: '松林', hue: 140, sat: 48, group: '绿系' },
  { id: 'mint', name: '薄荷', hue: 162, sat: 55, group: '绿系' },
  { id: 'sky', name: '天青', hue: 205, sat: 68, group: '蓝系' },
  { id: 'indigo', name: '靛蓝', hue: 225, sat: 65, group: '蓝系' },
  { id: 'slate', name: '石板', hue: 215, sat: 30, group: '蓝系' },
  { id: 'midnight', name: '午夜蓝', hue: 240, sat: 45, group: '蓝系' },
  { id: 'violet', name: '紫罗兰', hue: 265, sat: 62, group: '紫系' },
  { id: 'lavender', name: '薰衣草', hue: 280, sat: 55, group: '紫系' },
  { id: 'magenta', name: '品红', hue: 320, sat: 62, group: '紫系' },
  { id: 'rose', name: '玫瑰', hue: 350, sat: 62, group: '红粉系' },
  { id: 'sakura', name: '樱花', hue: 340, sat: 58, group: '红粉系' },
  { id: 'crimson', name: '朱红', hue: 5, sat: 66, group: '红粉系' },
  { id: 'terracotta', name: '赤陶', hue: 18, sat: 58, group: '橙棕系' },
  { id: 'amber', name: '琥珀', hue: 38, sat: 72, group: '橙棕系' },
  { id: 'gold', name: '鎏金', hue: 48, sat: 68, group: '橙棕系' },
  { id: 'cocoa', name: '可可', hue: 28, sat: 38, group: '橙棕系' },
  { id: 'lemon', name: '柠檬', hue: 70, sat: 65, group: '黄绿系' },
  { id: 'grass', name: '青草', hue: 95, sat: 52, group: '黄绿系' },
  { id: 'olive', name: '橄榄', hue: 80, sat: 42, group: '黄绿系' },
  { id: 'aurora', name: '极光', hue: 178, sat: 70, group: '特色' },
  { id: 'graphite', name: '石墨', hue: 210, sat: 8, group: '特色' },
  { id: 'cyan-grey', name: '青灰', hue: 190, sat: 28, group: '特色' },
]

function darkVars(p: { hue: number; sat: number }): Record<string, string> {
  const h = p.hue
  return {
    '--cw-bg': hsl(h, 12, 6),
    '--cw-surface': hsl(h, 12, 10),
    '--cw-text': hsl(h, 10, 92),
    '--cw-text-muted': hsl(h, 9, 62),
    '--cw-primary': hsl(h, p.sat, 62),
    '--cw-border': hsl(h, 12, 20),
    '--cw-danger': hsl(0, 62, 68),
    '--cw-warning': hsl(38, 70, 70),
  }
}

function lightVars(p: { hue: number; sat: number }): Record<string, string> {
  const h = p.hue
  return {
    '--cw-bg': hsl(h, 24, 97),
    '--cw-surface': '#ffffff',
    '--cw-text': hsl(h, 20, 12),
    '--cw-text-muted': hsl(h, 12, 42),
    '--cw-primary': hsl(h, Math.min(p.sat, 62), 38),
    '--cw-border': hsl(h, 20, 86),
    '--cw-danger': hsl(0, 60, 45),
    '--cw-warning': hsl(35, 75, 40),
  }
}

function build(): Record<string, ThemeMeta> {
  const out: Record<string, ThemeMeta> = {
    'dark-default': {
      id: 'dark-default', name: '暗色 · 默认', isDark: true,
      group: '默认', builtin: true,
      vars: {
        '--cw-bg': '#101014', '--cw-surface': '#18181c', '--cw-text': '#e5e5ea',
        '--cw-text-muted': '#8e8e93', '--cw-primary': '#63e2b7',
        '--cw-border': '#2c2c32', '--cw-danger': '#e88080', '--cw-warning': '#f2c97d',
      },
    },
    'light-default': {
      id: 'light-default', name: '亮色 · 默认', isDark: false,
      group: '默认', builtin: true,
      vars: {
        '--cw-bg': '#f5f5f7', '--cw-surface': '#ffffff', '--cw-text': '#1c1c1e',
        '--cw-text-muted': '#6e6e73', '--cw-primary': '#18a058',
        '--cw-border': '#e2e2e6', '--cw-danger': '#d03050', '--cw-warning': '#f0a020',
      },
    },
  }
  for (const p of PALETTES) {
    out[`dark-${p.id}`] = { id: `dark-${p.id}`, name: `暗色 · ${p.name}`,
                            isDark: true, group: p.group, builtin: true,
                            vars: darkVars(p) }
    out[`light-${p.id}`] = { id: `light-${p.id}`, name: `亮色 · ${p.name}`,
                             isDark: false, group: p.group, builtin: true,
                             vars: lightVars(p) }
  }
  // 两个特殊高对比主题（低饱和 OLED 纯黑 / 纸墨）
  out['dark-oled'] = { id: 'dark-oled', name: '暗色 · OLED 纯黑', isDark: true,
                       group: '特色', builtin: true,
                       vars: { ...darkVars(PALETTES[0]), '--cw-bg': '#000000',
                               '--cw-surface': '#0b0b0b', '--cw-border': '#262626' } }
  out['light-paper'] = { id: 'light-paper', name: '亮色 · 纸墨', isDark: false,
                         group: '特色', builtin: true,
                         vars: { ...lightVars({ hue: 40, sat: 20 }),
                                 '--cw-bg': '#f7f3e9', '--cw-surface': '#fffdf6',
                                 '--cw-border': '#ded7c4' } }
  return out
}

/** 可变字典：内置 50 套 + 用户自定义（启动时从 /api/themes 注入）。 */
export const THEMES: Record<string, ThemeMeta> = build()
export const BUILTIN_THEME_IDS = Object.freeze(Object.keys(THEMES))

export function registerCustomThemes(list: ThemeMeta[]) {
  for (const id of Object.keys(THEMES)) {
    if (!THEMES[id].builtin) delete THEMES[id]
  }
  for (const t of list) THEMES[t.id] = { ...t, builtin: false, group: '自定义' }
}

export function setThemeVars(id: string, vars: Record<string, string>) {
  const root = document.documentElement
  const t = THEMES[id]
  for (const k of THEME_VARS) root.style.removeProperty(k)
  for (const [k, v] of Object.entries(t ? t.vars : vars)) root.style.setProperty(k, v)
}

export function applyTheme(id: string) {
  const t = THEMES[id] ?? THEMES['dark-default']
  setThemeVars(t.id, t.vars)
}

export function themeList(): ThemeMeta[] {
  return Object.values(THEMES)
}
