import { defineStore } from 'pinia'
import { api } from '@/api/client'
import { applyTheme, THEMES, registerCustomThemes, type ThemeMeta } from '@/theme/themes'

const KEY = 'cw-theme'

export const useThemeStore = defineStore('theme', {
  state: () => ({
    current: localStorage.getItem(KEY) || 'dark-default',
    custom: [] as ThemeMeta[],
  }),
  getters: {
    meta(state): ThemeMeta {
      return THEMES[state.current] ?? THEMES['dark-default']
    },
    isDark(): boolean {
      return this.meta.isDark
    },
    customCount(): number {
      return this.custom.length
    },
  },
  actions: {
    init() {
      applyTheme(this.current)
    },
    async loadCustom() {
      try {
        const r = await api.listThemes()
        this.custom = r.items || []
        registerCustomThemes(this.custom)
        applyTheme(this.current)
      } catch {
        // 后端未连接时内置 50 套仍可用
      }
    },
    setTheme(id: string) {
      this.current = id
      localStorage.setItem(KEY, id)
      applyTheme(id)
      // W5 遗留：同步进 settings.general.theme_id，失败不影响本地切换
      api.updateSettings({ general: { theme_id: id } }).catch(() => {})
    },
    dropCurrentIfDeleted(id: string) {
      if (this.current === id) this.setTheme('dark-default')
    },
  },
})
