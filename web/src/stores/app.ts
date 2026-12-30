import { defineStore } from 'pinia'
import { api } from '@/api/client'
import { sse, type SseStatus } from '@/api/sse'

export const useAppStore = defineStore('app', {
  state: () => ({
    sseStatus: 'offline' as SseStatus,
    heartbeatCount: 0,
    lastEventId: 0,
    backendVersion: '',
    health: null as Record<string, any> | null,
    settings: null as Record<string, any> | null,
    recentEvents: [] as Array<{ id: number; topic: string; type: string; ts: number }>,
  }),
  actions: {
    async init() {
      try {
        this.health = (await api.getHealth()) as any
        this.backendVersion = this.health.version
      } catch (e) {
        throw e
      }
      try {
        this.settings = await api.getSettings()
      } catch {
        /* 设置读取失败不阻塞骨架 */
      }
      sse.onStatus = (s) => (this.sseStatus = s)
      sse.onHeartbeat = () => (this.heartbeatCount += 1)
      sse.onEvent = (ev) => {
        this.lastEventId = ev.id
        this.recentEvents.unshift({ id: ev.id, topic: ev.topic, type: ev.type, ts: ev.ts })
        if (this.recentEvents.length > 20) this.recentEvents.pop()
      }
      sse.connect()
    },
    async refreshSettings() {
      this.settings = await api.getSettings()
      if (this.settings?.paths && !Array.isArray(this.settings.paths.allowed_source_dirs)) {
        this.settings.paths.allowed_source_dirs = []
      }
      // v17：旧设置缺 uploads 段时补默认，保证设置页与分片逻辑不崩
      if (this.settings && typeof this.settings.uploads !== 'object') {
        this.settings.uploads = { max_files: 200, max_file_mb: 50 }
      } else if (this.settings?.uploads) {
        if (typeof this.settings.uploads.max_files !== 'number') this.settings.uploads.max_files = 200
        if (typeof this.settings.uploads.max_file_mb !== 'number') this.settings.uploads.max_file_mb = 50
      }
      // v30：设置页要编辑界面与策略，旧数据缺段时补默认避免 v-model 报错
      const ui = (this.settings as any)?.ui
      if (!ui || typeof ui !== 'object') {
        if (this.settings) (this.settings as any).ui = { toast_level: 'info', language: 'zh',
                                                          remember_drafts: true, drafts: {} }
      } else {
        if (!ui.language) ui.language = 'zh'
        if (typeof ui.remember_drafts !== 'boolean') ui.remember_drafts = true
        if (!ui.drafts || typeof ui.drafts !== 'object') ui.drafts = {}
      }
      const gen = (this.settings as any)?.generation
      if (!gen || typeof gen !== 'object') {
        if (this.settings) (this.settings as any).generation = { storage_policy: 'always_local' }
      } else if (!gen.storage_policy) gen.storage_policy = 'always_local'
      // v28：设置页要编辑本机探测配置，旧数据缺段时补默认避免 v-model 报错
      const sv = this.settings?.services as any
      if (!sv || typeof sv !== 'object') {
        if (this.settings) this.settings.services = {
          local_probe: { enabled: true, custom_paths: { ollama: [], llama_cpp: [] } },
          candidate_endpoints: { ollama: ['http://127.0.0.1:11434'], llama_cpp: ['http://127.0.0.1:8080'] },
        }
      } else {
        if (!sv.local_probe || typeof sv.local_probe !== 'object') {
          sv.local_probe = { enabled: true, custom_paths: { ollama: [], llama_cpp: [] } }
        }
        if (!sv.local_probe.custom_paths || typeof sv.local_probe.custom_paths !== 'object') {
          sv.local_probe.custom_paths = { ollama: [], llama_cpp: [] }
        }
        for (const k of ['ollama', 'llama_cpp'] as const) {
          if (!Array.isArray(sv.local_probe.custom_paths[k])) sv.local_probe.custom_paths[k] = []
        }
        if (!sv.candidate_endpoints || typeof sv.candidate_endpoints !== 'object') {
          sv.candidate_endpoints = { ollama: ['http://127.0.0.1:11434'], llama_cpp: ['http://127.0.0.1:8080'] }
        }
        for (const k of ['ollama', 'llama_cpp'] as const) {
          if (!Array.isArray(sv.candidate_endpoints[k])) sv.candidate_endpoints[k] = []
        }
      }
    },
  },
})
