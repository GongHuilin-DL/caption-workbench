import { http } from './http'

export interface HealthInfo {
  ok: boolean
  version: string
  db_ready: boolean
  migrations_applied: number[]
  settings_schema_version: number | null
}

export interface UploadItem {
  hash: string
  filename: string
  size: number
  existed: boolean
  path: string
}

function qs(params: Record<string, any>): string {
  const u = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') u.append(k, String(v))
  }
  return u.toString()
}

export const api = {
  getHealth: () => http.get<HealthInfo>('/health'),
  getSettings: () => http.get<Record<string, any>>('/api/settings'),
  updateSettings: (patch: Record<string, any>) =>
    http.putJson<Record<string, any>>('/api/settings', { patch }),   // F9 修复

  listModels: () =>
    http.get<{ models: any[]; manifest_errors: string[] }>('/api/models'),
  getModelSchemas: (id: string) =>
    http.get<{ params: any; decode: any; output: any }>(`/api/models/${id}/schemas`),
  loadModel: (id: string) =>
    http.postJson<{ model_id: string; state: string }>(`/api/models/${id}/load`, {}),
  unloadModel: (id: string) =>
    http.postJson<{ model_id: string; state: string }>(`/api/models/${id}/unload`, {}),
  setModelConfig: (id: string, userParams: Record<string, any>) =>
    http.postJson<any>(`/api/models/${id}/config`, { user_params: userParams }),

  listQueues: () => http.get<any[]>('/api/queues'),
  createQueue: (name: string) => http.postJson<any>('/api/queues', { name }),
  pauseQueue: (id: string, mode: 'gentle' | 'immediate') =>
    http.postJson<any>(`/api/queues/${id}/pause`, { mode }),
  resumeQueue: (id: string) => http.postJson<any>(`/api/queues/${id}/resume`, {}),
  clearQueuePending: (id: string) =>
    http.del<{ cleared: number }>(`/api/queues/${id}/pending`),
  deleteQueue: (id: string) => http.del<any>(`/api/queues/${id}`),
  reorderQueues: (order: string[]) =>
    http.postJson<any>('/api/queues/reorder', { order }),

  listTasks: (params: {
    status?: string
    queue_id?: string
    model_id?: string
    model_like?: string
    sort_by?: string
    sort_order?: string
    offset?: number
    limit?: number
  }) => http.get<{ items: any[]; total: number; offset: number; limit: number }>(
    `/api/tasks?${qs(params)}`),
  getTask: (id: string) => http.get<any>(`/api/tasks/${id}`),
  cancelTask: (id: string) => http.postJson<any>(`/api/tasks/${id}/cancel`, {}),
  topTask: (id: string) => http.postJson<{ priority: number }>(`/api/tasks/${id}/top`, {}),
  rerunTask: (id: string) =>
    http.postJson<{ task_id: string; rerun_of: string; items: number }>(
      `/api/tasks/${id}/rerun`, {}),
  retryFailedItems: (id: string) =>
    http.postJson<{ task_id: string; requeued: number }>(`/api/tasks/${id}/retry-failed`, {}),
  deleteTask: (id: string, deleteFiles: boolean) =>
    http.del<{ task_id: string; files_deleted: string[]; files_retained: string[] }>(
      `/api/tasks/${id}?delete_files=${deleteFiles}`),

  getItem: (id: string) => http.get<any>(`/api/items/${id}`),
  // v17：条目原图 / 缩略图（相对路径，Vite 已代理 /api）
  itemImageUrl: (id: string, thumb = false) =>
    `/api/items/${id}/image${thumb ? '?thumb=1' : ''}`,
  getItemImageStatus: (id: string) =>
    http.get<{ available: boolean; reason?: string; url: string; thumb_url: string;
               filename: string; size_bytes: number | null; media_type: string }>(
      `/api/items/${id}/image-status`),
  getSystemDeps: () => http.get<any>('/api/system/deps'),

  // v17：按后端 uploads.max_files 自动分片，避免一次选 23 张触发 413；
  // 每批不超过 20 张，顺序拼接结果与文件选择顺序一致。
  uploadFiles: async (files: File[]): Promise<UploadItem[]> => {
    let limit = 20
    try {
      const s = await api.getSettings()
      const v = Number(s?.uploads?.max_files)
      if (Number.isFinite(v) && v > 0) limit = Math.min(Math.floor(v), 20)
    } catch {
      // 拿不到设置就按保守的 20 张分片
    }
    const out: UploadItem[] = []
    for (let i = 0; i < files.length; i += limit) {
      const form = new FormData()
      for (const f of files.slice(i, i + limit)) form.append('files', f)
      out.push(...(await http.postForm<UploadItem[]>('/api/uploads', form)))
    }
    return out
  },

  createTask: (body: {
    queue_id: string
    model_id: string
    batch_size?: number
    params?: Record<string, any>
    image_hashes?: string[]
    image_paths?: string[]
    count?: number
  }) => http.postJson<{ task_id: string; items: number; batch_size: number }>(
    '/api/tasks', body),

  // v20 / I1：Provider 配置、翻译、本地服务接管与下载中心
  listProviders: () => http.get<any[]>('/api/providers'),
  getProviderPresets: () => http.get<{ llm: any[]; translate: any[]; count: number }>(
    '/api/providers/presets'),
  createProvider: (body: Record<string, any>) =>
    http.postJson<{ id: string }>('/api/providers', body),
  updateProvider: (id: string, patch: Record<string, any>) =>
    http.putJson<any>(`/api/providers/${id}`, { patch }),
  deleteProvider: (id: string) => http.del<any>(`/api/providers/${id}`),
  testProvider: (id: string) => http.postJson<any>(`/api/providers/${id}/test`, {}),
  exportProviders: () => http.get<any>('/api/providers/export'),
  importProviders: (cfg: Record<string, any>) =>
    http.postJson<any>('/api/providers/import', cfg),
  translateText: (text: string, target_lang = 'zh-CN') =>
    http.postJson<any>('/api/translate', { text, target_lang }),

  listServices: () => http.get<any>('/api/services'),
  probeServices: () => http.postJson<any>('/api/services/probe', {}),
  setServiceMode: (id: string, mode: 'manual' | 'managed') =>
    http.putJson<any>(`/api/services/${id}/mode`, { mode }),
  listServiceModels: (id: string) => http.get<any>(`/api/services/${id}/models`),
  // v26：§4.3「应用于工作台」一键注册 / 撤销
  listAppliedProviders: (service_id?: string) =>
    http.get<any>(`/api/services/applied?${qs({ service_id })}`),
  applyServiceModel: (id: string, model_name: string, name?: string) =>
    http.postJson<any>(`/api/services/${id}/apply`, { model_name, name }),
  unapplyServiceModel: (id: string, provider_id: string) =>
    http.del<any>(`/api/services/${id}/apply/${provider_id}`),
  manageService: (id: string, action: string, body: Record<string, any>) =>
    http.postJson<any>(`/api/services/${id}/manage`, { action, body }),
  listMirrors: (kind?: string) =>
    http.get<any>(`/api/services/mirrors${kind ? `?kind=${encodeURIComponent(kind)}` : ''}`),
  probeMirror: (mirror_id: string) =>
    http.postJson<any>('/api/services/mirrors/probe', { mirror_id }),
  addCustomMirror: (body: { name: string; url: string }) =>
    http.postJson<any>('/api/services/mirrors/custom', body),

  listDownloads: () => http.get<{ items: any[] }>('/api/services/downloads'),
  createDownload: (body: Record<string, any>) =>
    http.postJson<any>('/api/services/downloads', body),
  startDownload: (id: string) => http.postJson<any>(`/api/services/downloads/${id}/start`, {}),
  cancelDownload: (id: string) => http.del<any>(`/api/services/downloads/${id}`),
  resumeDownload: (id: string) =>
    http.postJson<any>(`/api/services/downloads/${id}/resume`, {}),
  downloadEvents: (id: string, since_id = 0) =>
    http.get<{ items: any[] }>(`/api/services/downloads/${id}/events?since_id=${since_id}`),

  // v21 / I2：视频反推 P0（3B 多图帧）
  uploadVideos: (files: File[]) => {
    const form = new FormData()
    for (const f of files) form.append('files', f)
    return http.postForm<any[]>('/api/uploads/video', form)
  },
  // v31：真机模型目录（/api/tags + /api/show 或 /v1/models + /props）
  getServiceCatalog: () => http.get<any>('/api/services/catalog'),
  refreshServiceCatalog: () => http.postJson<any>('/api/services/catalog/refresh', {}),
  getVideoTools: () => http.get<any>('/api/videos/tools'),
  probeVideo: (video_path: string) => http.postJson<any>('/api/videos/probe', { video_path }),
  getVramLadder: (width?: number, height?: number, max_pixels?: number) =>
    http.get<any>(`/api/videos/vram-ladder?${qs({ width, height, max_pixels })}`),
  extractFrames: (body: Record<string, any>) =>
    http.postJson<any>('/api/videos/extract', body),
  mergeSegments: (body: { item_id: string; segments: any[]; provider_id?: string }) =>
    http.postJson<any>('/api/videos/merge', body),
  getVideoSegments: (item_id: string) =>
    http.get<{ items: any[] }>(`/api/videos/segments/${item_id}`),
  createVideoTask: (body: Record<string, any>) =>
    http.postJson<any>('/api/videos/tasks', body),
  // v27：分段局部描述 → 文本 LLM 归并、模型选项说明
  getVideoModelOptions: () => http.get<any>('/api/videos/model-options'),
  getTaskSegments: (task_id: string) =>
    http.get<any>(`/api/videos/task-segments/${task_id}`),
  mergeFromTask: (body: { task_id: string; provider_id?: string }) =>
    http.postJson<any>('/api/videos/merge-from-task', body),
  // v35：多帧推理文本 → 文本 LLM → 最终视频描述
  finalizeDescription: (body: Record<string, any>) =>
    http.postJson<any>('/api/videos/finalize-description', body),

  // v22：自定义主题
  listThemes: () => http.get<{ items: any[]; builtin_count: number }>('/api/themes'),
  createTheme: (body: Record<string, any>) => http.postJson<any>('/api/themes', body),
  updateTheme: (id: string, body: Record<string, any>) =>
    http.putJson<any>(`/api/themes/${id}`, body),
  deleteTheme: (id: string) => http.del<any>(`/api/themes/${id}`),
  importThemes: (cfg: Record<string, any>) =>
    http.postJson<{ created: string[]; skipped: string[] }>('/api/themes/import', cfg),

  // v22：WSL Ubuntu 本机安装探测与受控启停
  listInstalls: () => http.get<any>('/api/services/installs'),
  probeInstalls: () => http.postJson<any>('/api/services/installs/probe', {}),
  startInstall: (id: string, body: { model_path?: string; port?: number } = {}) =>
    http.postJson<any>(`/api/services/installs/${id}/start`, body),
  stopInstall: (id: string) =>
    http.postJson<any>(`/api/services/installs/${id}/stop`, {}),

  // v22 / I3：模板体系与指令
  listTemplates: (params: Record<string, any> = {}) =>
    http.get<any>(`/api/templates?${qs(params)}`),
  getTemplate: (id: string) => http.get<any>(`/api/templates/${id}`),
  templateFamilies: () => http.get<any>('/api/templates/families'),
  templateWordbooks: () => http.get<any>('/api/templates/wordbooks'),
  templateRules: () => http.get<any>('/api/templates/rules'),
  createTemplate: (body: Record<string, any>) =>
    http.postJson<any>('/api/templates', body),
  updateTemplate: (id: string, patch: Record<string, any>, expected_version?: number) =>
    http.putJson<any>(`/api/templates/${id}`, { patch, expected_version }),
  templateDiff: (id: string, frm: number, to: number) =>
    http.get<any>(`/api/templates/${id}/diff?frm=${frm}&to=${to}`),
  rollbackTemplate: (id: string, version: number) =>
    http.postJson<any>(`/api/templates/${id}/rollback`, { version }),
  renderTemplate: (body: Record<string, any>) =>
    http.postJson<any>('/api/templates/render', body),
  validateTemplate: (body: Record<string, any>) =>
    http.postJson<any>('/api/templates/validate', body),
  listInstructions: () => http.get<{ items: any[] }>('/api/instructions'),
  runInstruction: (body: { text: string; instruction_key: string; provider_id?: string }) =>
    http.postJson<any>('/api/instructions/run', body),

  // v23 / I4：双语帮助
  getHelp: (lang = 'zh') => http.get<any>(`/api/help?lang=${lang}`),
  getHelpSections: () => http.get<any>('/api/help/sections'),
  getHelpFields: () => http.get<any>('/api/help/fields'),
  getHelpEntry: (key: string, lang = 'zh') =>
    http.get<any>(`/api/help/${key}?lang=${lang}`),

  // v23 / I4：生成链路
  listGenerations: (params: Record<string, any> = {}) =>
    http.get<any>(`/api/generations?${qs(params)}`),
  getGeneration: (id: string) => http.get<any>(`/api/generations/${id}`),
  generationPolicies: () => http.get<any>('/api/generations/policies'),
  getSources: (item_id: string) => http.get<any>(`/api/items/${item_id}/sources`),
  resolveSource: (item_id: string, layer: string, version_id?: string) =>
    http.get<any>(`/api/items/${item_id}/sources/resolve?${qs({ layer, version_id })}`),
  copyGeneration: (body: Record<string, any>) =>
    http.postJson<any>('/api/generations/copy', body),
  translateGeneration: (body: Record<string, any>) =>
    http.postJson<any>('/api/generations/translate', body),
  llmGeneration: (body: Record<string, any>) =>
    http.postJson<any>('/api/generations/llm', body),
  submitAsync: (body: Record<string, any>) =>
    http.postJson<any>('/api/generations/async', body),
  pollGeneration: (id: string) => http.postJson<any>(`/api/generations/${id}/poll`, {}),
  generationStorage: (id: string) => http.get<any>(`/api/generations/${id}/storage`),
  transferGeneration: (id: string, local_path?: string) =>
    http.postJson<any>(`/api/generations/${id}/transfer`, { local_path }),
  cancelGeneration: (id: string) =>
    http.postJson<any>(`/api/generations/${id}/cancel`, {}),

  // v23 / I4：资产画廊
  getItemAssets: (item_id: string, role?: string) =>
    http.get<any>(`/api/items/${item_id}/assets?${qs({ role })}`),
  assetPreviewUrl: (id: string) => `/api/assets/${id}/preview`,

  // v23 / I4：参数预设编辑器
  listPresets: (params: Record<string, any> = {}) =>
    http.get<any>(`/api/presets?${qs(params)}`),
  getPreset: (id: string) => http.get<any>(`/api/presets/${id}`),
  saveAsPreset: (body: { source_id: string; name: string; description?: string }) =>
    http.postJson<any>('/api/presets/save-as', body),
  editPreset: (id: string, patch: Record<string, any>) =>
    http.putJson<any>(`/api/presets/${id}`, { patch }),
  applyPreset: (id: string, body: { target?: string; model_id?: string } = {}) =>
    http.postJson<any>(`/api/presets/${id}/apply`, body),
  restorePreset: (id: string, version: number) =>
    http.postJson<any>(`/api/presets/${id}/restore`, { version }),

  // v23 / I4：视频目标风格模板（WP20）
  listVideoTemplates: () => http.get<any>('/api/video-templates'),
  videoTemplateWordbooks: () => http.get<any>('/api/video-templates/wordbooks'),
  renderVideoTemplate: (body: Record<string, any>) =>
    http.postJson<any>('/api/video-templates/render', body),
  renderFourWays: (body: Record<string, any>) =>
    http.postJson<any>('/api/video-templates/four-ways', body),
  validateVideoReferences: (body: Record<string, any>) =>
    http.postJson<any>('/api/video-templates/validate-references', body),
  validateVideoBrackets: (body: Record<string, any>) =>
    http.postJson<any>('/api/video-templates/validate-brackets', body),

  // v24 / I5：隔离实验（WP14–WP16）
  isolationOverview: () => http.get<any>('/api/isolation/overview'),
  isolationCapabilities: () => http.get<any>('/api/isolation/capabilities'),
  isolationProbe: (body: Record<string, any>) =>
    http.postJson<any>('/api/isolation/probe', body),
  isolationFilters: () => http.get<any>('/api/isolation/filters'),
  isolationSerialize: (body: Record<string, any>) =>
    http.postJson<any>('/api/isolation/serialize', body),
  isolationAcceptance: (body: Record<string, any>) =>
    http.postJson<any>('/api/isolation/acceptance', body),
  isolationChecks: (model_name?: string) =>
    http.get<any>(`/api/isolation/checks?${qs({ model_name })}`),
  isolationOom: () => http.get<any>('/api/isolation/benchmark/oom'),
  isolationBenchRun: (body: Record<string, any>) =>
    http.postJson<any>('/api/isolation/benchmark/run', body),
  isolationCompare: (run_id: string) =>
    http.get<any>(`/api/isolation/benchmark/compare?${qs({ run_id })}`),
  isolationDegrade: (body: Record<string, any>) =>
    http.postJson<any>('/api/isolation/benchmark/degrade', body),
  isolationEvents: () => http.get<any>('/api/isolation/benchmark/events'),
  isolationCases: (set_kind?: string) =>
    http.get<any>(`/api/isolation/regression/cases?${qs({ set_kind })}`),
  isolationRecord: (body: Record<string, any>) =>
    http.postJson<any>('/api/isolation/regression/record', body),
  isolationResults: (run_id?: string) =>
    http.get<any>(`/api/isolation/regression/results?${qs({ run_id })}`),
  isolationGates: () => http.get<any>('/api/isolation/gates'),
  isolationCandidates: () => http.get<any>('/api/isolation/candidates'),
  isolationPromote: (id: string, evidence: Record<string, any> = {}) =>
    http.postJson<any>(`/api/isolation/candidates/${id}/promote`, { evidence }),
  isolationReport: () => http.postJson<any>('/api/isolation/report', {}),
  isolationReports: () => http.get<any>('/api/isolation/reports'),

  // v25：工作台 ② 四类来源 + 云端/本地 API 图像·视频反推
  listModelSources: () => http.get<any>('/api/model-sources'),
  // v27：② 计数与模型名的来源说明（只读 DB/manifest）
  explainModelSources: () => http.get<any>('/api/model-sources/explain'),
  serializeSourceParams: (body: Record<string, any>) =>
    http.postJson<any>('/api/model-sources/serialize', body),
  runVisionSource: (body: Record<string, any>) =>
    http.postJson<any>('/api/model-sources/vision/run', body),
  // v31：长视频 API 反推的分段局部描述 → 文本 LLM 归并
  runSegmentedVisionSource: (body: Record<string, any>) =>
    http.postJson<any>('/api/model-sources/vision/run-segmented', body),
  visionSourceHistory: (limit?: number) =>
    http.get<any>(`/api/model-sources/vision/history?${qs({ limit })}`),
}
