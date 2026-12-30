<template>
  <n-card title="设置" bordered>
    <n-spin :show="!store.settings">
      <n-form v-if="store.settings" label-placement="left" :label-width="120">
        <h3>存储</h3>
        <n-form-item label="文件保存模式">
          <n-select
            v-model:value="store.settings.paths.storage_mode"
            :options="storageOptions"
            style="max-width: 240px"
          />
        </n-form-item>
        <n-form-item label="允许的源目录">
          <n-dynamic-tags v-model:value="store.settings.paths.allowed_source_dirs" />
        </n-form-item>
        <p class="muted">白名单外的本地路径提交将被拒绝（data/ 目录始终允许）。</p>

        <h3>上传</h3>
        <n-form-item label="单次上传上限">
          <n-input-number v-model:value="store.settings.uploads.max_files" :min="1"
                          :max="1000" style="max-width: 240px" />
        </n-form-item>
        <n-form-item label="单文件上限 (MB)">
          <n-input-number v-model:value="store.settings.uploads.max_file_mb" :min="1"
                          :max="4096" style="max-width: 240px" />
        </n-form-item>
        <p class="muted">工作台提交时会自动按单次上限分片上传，选图总数不受此限制。</p>

        <h3>网络代理（所有云 API 调用统一走此配置）</h3>
        <n-form-item label="代理模式">
          <n-select
            v-model:value="store.settings.network.proxy.mode"
            :options="proxyModes"
            style="max-width: 240px"
          />
        </n-form-item>
        <n-form-item label="代理地址">
          <n-input
            v-model:value="store.settings.network.proxy.url"
            :disabled="store.settings.network.proxy.mode === 'off'"
            placeholder="http://user:pass@host:port 或 socks5://host:port"
            style="max-width: 420px"
          />
        </n-form-item>
        <n-form-item label="HF 镜像">
          <n-input
            v-model:value="store.settings.network.hf_endpoint"
            placeholder="https://hf-mirror.com（可空）"
            style="max-width: 420px"
          />
        </n-form-item>

        <h3>界面与策略</h3>
        <n-form-item label="帮助语言">
          <n-select v-model:value="store.settings.ui.language" :options="helpLangOptions"
                    style="max-width: 240px" />
        </n-form-item>
        <n-form-item label="记住表单草稿">
          <n-switch v-model:value="store.settings.ui.remember_drafts" />
        </n-form-item>
        <p class="muted">
          工作台 ①②③④ 与视频抽帧参数、当前选中的「图片反推 / 视频反推」标签会写入
          settings.ui.drafts；关闭后不再写回，已有草稿保留。草稿不含密钥与图片文件。
        </p>
        <n-form-item label="生成结果默认存储">
          <n-select v-model:value="store.settings.generation.storage_policy"
                    :options="storagePolicyOptions" style="max-width: 300px" />
        </n-form-item>
        <p class="muted">生成任务提交时仍可单独覆盖；远端结果链接通常仅 24 小时有效。</p>

        <h3>本机服务探测（Ollama / llama.cpp）</h3>
        <n-form-item label="启用安装探测">
          <n-switch v-model:value="store.settings.services.local_probe.enabled" />
        </n-form-item>
        <n-form-item label="Ollama 非标路径">
          <n-dynamic-tags v-model:value="store.settings.services.local_probe.custom_paths.ollama" />
        </n-form-item>
        <n-form-item label="llama.cpp 非标路径">
          <n-dynamic-tags v-model:value="store.settings.services.local_probe.custom_paths.llama_cpp" />
        </n-form-item>
        <p class="muted">
          填可执行文件绝对路径（如 <code>/opt/llama.cpp/build/bin/llama-server</code>）。
          标准做法是把可执行文件目录加入系统 PATH 后重启本服务，点「服务与下载 → 重新检测」即可；
          仅探测当前运行环境的 PATH 与这些补充路径，不扫描内网。
        </p>
        <n-form-item label="Ollama 候选端点">
          <n-dynamic-tags v-model:value="store.settings.services.candidate_endpoints.ollama" />
        </n-form-item>
        <n-form-item label="llama.cpp 候选端点">
          <n-dynamic-tags v-model:value="store.settings.services.candidate_endpoints.llama_cpp" />
        </n-form-item>
        <p class="muted">候选端点用于 HTTP 能力探测；装了但没启动时上卡片仍会显示 installed。</p>

        <n-space>
          <n-button type="primary" @click="save">保存</n-button>
          <n-button @click="reload">重新加载</n-button>
        </n-space>
        <p class="muted">api.bind / api.port 为启动项，修改后需重启服务生效。</p>
      </n-form>
    </n-spin>
  </n-card>
</template>

<script setup lang="ts">
import {
  NButton, NCard, NDynamicTags, NForm, NFormItem, NInput, NInputNumber,
  NSelect, NSpace, NSpin, NSwitch,
} from 'naive-ui'
import { api } from '@/api/client'
import { toast } from '@/api/toast'
import { useAppStore } from '@/stores/app'

const store = useAppStore()

const storageOptions = [
  { label: '复制（默认，hash 去重）', value: 'copy' },
  { label: '硬链接（同卷）', value: 'hardlink' },
  { label: '符号链接', value: 'symlink' },
]
const proxyModes = [
  { label: '关闭', value: 'off' },
  { label: 'HTTP/HTTPS', value: 'http' },
  { label: 'SOCKS5', value: 'socks5' },
]
const helpLangOptions = [
  { label: '中文', value: 'zh' },
  { label: 'English', value: 'en' },
]
const storagePolicyOptions = [
  { label: '始终转存本地（默认）', value: 'always_local' },
  { label: '仅存 URL（不转存）', value: 'url_only' },
  { label: '先存 URL 再后台转存', value: 'url_then_local' },
  { label: '自动判断', value: 'auto' },
]

async function save() {
  const s = store.settings
  if (!s) return
  try {
    await api.updateSettings({
      paths: {
        storage_mode: s.paths.storage_mode,
        allowed_source_dirs: s.paths.allowed_source_dirs ?? [],
      },
      uploads: {
        max_files: s.uploads?.max_files ?? 200,
        max_file_mb: s.uploads?.max_file_mb ?? 50,
      },
      network: {
        proxy: {
          mode: s.network.proxy.mode,
          url: s.network.proxy.url,
          bypass_local: s.network.proxy.bypass_local,
        },
        hf_endpoint: s.network.hf_endpoint,
      },
      ui: {
        language: s.ui?.language ?? 'zh',
        remember_drafts: s.ui?.remember_drafts ?? true,
      },
      generation: {
        storage_policy: s.generation?.storage_policy ?? 'always_local',
      },
      services: {
        local_probe: {
          enabled: s.services?.local_probe?.enabled ?? true,
          custom_paths: {
            ollama: s.services?.local_probe?.custom_paths?.ollama ?? [],
            llama_cpp: s.services?.local_probe?.custom_paths?.llama_cpp ?? [],
          },
        },
        candidate_endpoints: {
          ollama: s.services?.candidate_endpoints?.ollama ?? ['http://127.0.0.1:11434'],
          llama_cpp: s.services?.candidate_endpoints?.llama_cpp ?? ['http://127.0.0.1:8080'],
        },
      },
    })
    await store.refreshSettings()
    toast.success('设置已保存')
  } catch (e: any) {
    toast.error('保存失败', String(e?.message ?? e))
  }
}

async function reload() {
  await store.refreshSettings()
  toast.info('已重新加载')
}
</script>
