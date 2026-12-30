# 反推工作台 · 后续演进设计方案 v2（决策确认后修订）

> 本版在 v1（2026-12-28 交付）基础上，落地用户 5 条确认决策，并补充
> 「本地服务接管」「动态工作台 ②③」「参数配置调研结论」「帮助提示体系 / 使用指南页」。
> 不含编码实现，代码库保持 v19 不变。参数事实细节见配套文档
> `反推工作台-参数配置调研与动态表单规范.md`。

---

## 0. 决策确认与落地对照

| # | 用户决策 | 方案落地位置 | 具体变化 |
|---|---|---|---|
| 1 | 视频首版接受「3B 多图帧」P0，不上 MiniCPM int4 / SkyCaptioner | §3、M2 / WP5–WP7 | P0 定为 FFmpeg 自管抽帧 + Qwen2.5-VL-3B 多图消息；MiniCPM / SkyCaptioner 全部后移到 M5 隔离评估 |
| 2 | 不在 WSL 内额外安装 llama.cpp、不安装本地 LibreTranslate | §2.5、§4.3、M5 | 翻译默认改为**云翻译 Provider + LLM 翻译兜底**（本地 LLM 走 Ollama）；llama.cpp 只以「已在 Win11 侧存在的服务」形式接入，不部署到 WSL |
| 3 | 云 Provider Key 接受本机加密落库 | §2.4、§4.2 | KeyVault 本机主密钥加密落库定案，启动时自动恢复；导出仍脱敏、Key 不进日志/事件/错误信息 |
| 4 | 生成结果自动关联回原条目并参与版本快照 | §2.3、§6.3 | `generations`/`assets` 写回 `item_assets`；版本快照扩展 `generation_id / asset_id / provider_id / template_version / instruction_key` |
| 5 | WP14 用本地 Ollama 或 llama.cpp 部署；WP15 运行环境同样选 Ollama/llama.cpp；WP16 用默认建议 | §7 M5 | WP14 改为「Ollama / llama.cpp 服务接管与能力探测」；WP15 改为「已装模型的对照评估与降级策略」；WP16 保持默认建议（回归集与基准报告 + SkyCaptioner/InternVL/MiniCPM 隔离评估） |

### 0.1 新增的总策略（用户特别强调）

> **后续部署在本地的模型，优先采用 Ollama 和 llama.cpp；只有当它们不支持时，
> 才考虑集成进项目本体（onnx / transformers 等后端）。**

这条改变的是「新模型入口顺序」，不改变 v19 已跑通的 5 个集成模型：

```
新模型/新能力
  ├─ ① Ollama 能跑？（已有模型或可 pull）        → 走 Ollama Provider
  ├─ ② llama.cpp 能跑？（已有 GGUF + mmproj）     → 走 llama-server Provider
  └─ ③ 都不支持（格式/精度/能力/离线约束）       → 才评估集成进项目
        （onnxruntime-gpu / transformers / AWQ / bitsandbytes，写 manifest + conda 路由）
```

判据：格式支持、多模态能力（mmproj）、显存与上下文可控性、是否需要专属后处理
（如 WD14 阈值族、Florence task prompt、JoyCaption NF4 out_proj 恢复）、
离线可复现性。任何"集成进项目"的新模型都必须给出**为什么 Ollama/llama.cpp 不行**的说明，
并写入 `docs/conda-env-packages.md`。

### 0.2 用户当前可用资产（Win11 侧，WSL 通过 HTTP 调用）

| 资产 | 大小 | 在本体系中的定位 | 限制 |
|---|---|---|---|
| `qwen2.5vl:3b` | 3.2 GB | **视觉反推首选**（Ollama 路径，单图/多图） | Ollama 视觉只吃图像，不提供视频输入 |
| `qwen2.5vl:7b` | 6.0 GB | 高质量视觉对照器 | 8GB 显存下需限制上下文与并发；CPU offload 会拖慢 |
| `qwen2.5:7b` | 4.7 GB | 文本 LLM：润色/精炼/拓展/丰富/摘要、翻译兜底、视频分段归并 | 纯文本，无视觉 |
| `llama3.1:8b` | 4.9 GB | 文本 LLM 备选 / 英文提示词加工 | 同上 |
| `qwen2.5-1.5b-instruct-q4_k_m.gguf` | — | llama.cpp 路径的**轻量文本 LLM** | **纯文本 GGUF，目录无 mmproj → 不能做视觉反推** |

最后一行是当前环境最重要的能力边界：第 ① 步固定选图片，因此这个 GGUF 只能出现在
「文本加工 / 翻译 / 归并」链路，不能出现在 ② 的视觉反推模型列表里；除非后续补下
匹配的 mmproj 或换多模态 GGUF。程序应自动按能力探测结果过滤，而不是让用户手填后踩坑。

---

## 1. 基线与约束（沿用 v1，不重复）

硬件 RTX 4070 Laptop 8GB / 32GB DDR5 / i7-13620H / 2TB NVMe；Win11 + WSL Ubuntu；
`vision_models`（transformers 5.20.2）与 `cw-awq`（transformers 4.51.3 + autoawq 0.2.9）
双环境不可合并；`/mnt/h/whisper-models/hub` 共享缓存、`CW_OFFLINE=1` 离线优先；
v19 的 5 个模型、KeepAlive、动态批次、队列选择、上传分片、条目原图、版本快照均不得破坏。

三条硬约束不变：8GB 的真实限制是 `GPU 余量 × 视觉 token × 上下文 × 并发`；
尽量复用现有环境；CPU offload 只解决"能不能启动"、不保证交互延迟。

---

## 2. 系统架构（v2 增补）

分层沿用 v1 §2.1，新增三块：

```
服务层  + LocalServiceManager   ← 检测/接管 Win11 侧 Ollama & llama.cpp
        + DynamicSchemaResolver  ← 按来源解析 ②③ 的参数 schema
        + HelpRegistry           ← 字段级帮助 / 策略提示 / 指南页内容源
Adapter + OllamaNativeAdapter（模型管理 API）
        + LlamaServerAdapter（/props、/v1/models 能力探测）
Web 层  + /services（本地服务管理页）
        + /help（使用指南页）
```

### 2.1 Provider 分类（不变）

`llm` / `translate` / `vision` / `image_gen` / `video_gen`；
Capability 声明 chat / streaming / json_mode / vision_image / vision_video /
image_gen / video_gen / max_images / max_frames / max_input_tokens / languages。

### 2.2 数据模型增补

在 v1 §2.3 表基础上：

```sql
-- 本地服务（WSL 检测 Win11 侧服务，手动管理 / 系统接管双模式）
local_services(
  id, kind,                    -- ollama | llama_cpp
  endpoint, probe_url, version, capabilities_json,
  manage_mode,                 -- manual | managed（用户可随时切换，策略灵活）
  config_json,                 -- 仅 managed 时有值；manual 时只读展示 Win 侧现状
  detected_at, last_probe_at, health, note
)

-- 参数字段元数据（动态 ③ 的数据源，可随版本更新）
param_fields(
  id, canonical_key, backend_alias_json, layer, type, default_source,
  default_value, range_json, optional, conflicts_with_json, requires_json,
  visibility_when_json, vram_sensitivity, verified, help_key, sort_order
)

-- 条目版本快照扩展（决策 4）
prompt_versions 增加：
  generation_id, asset_ids_json, provider_id, provider_name_snapshot,
  model_id_snapshot, template_id, template_version, instruction_key
```

`generations` 成功后由 `AssetService` 自动写 `item_assets(item_id, asset_id, role='generated')`，
并追加一条 `prompt_versions` 记录，形成「反推 → 加工 → 生成」的完整可复现链；
详情历史里可直接跳到任一版本对应的生成物。

### 2.3 KeyVault（决策 3 定案）

本机主密钥由用户口令或环境变量派生，`provider_secrets` 存 `enc_value + iv`；
服务启动 `ProviderRegistry.load_all()` 自动恢复，失败标 degraded 不阻塞启动；
API 返回 `****`，导出配置脱敏，SSE/日志/异常信息一律不含 Key。

### 2.4 翻译口径修订（决策 2）

- 取消「本地 LibreTranslate 作为默认」；
- 云翻译 Provider 预设：DeepL、Google Translate、Azure Translator、有道、百度、
  腾讯、阿里、彩云、Papago（各自独立 Adapter）；
- **LLM 翻译兜底**：无云翻译 Key 或离线时，用已配 LLM（本地 Ollama `qwen2.5:7b` /
  `llama3.1:8b`，或云 LLM）执行「翻译指令」，走 §5 的 InstructionRunner；
- 翻译结果同样进 `generations` 与版本快照。

---

## 3. 视频反推 P0 定案（决策 1）

```
① 选视频/图片（工作台 ① 扩展视频上传，沿用上传分片与白名单）
   → FFmpeg 抽帧（固定 FPS / 关键帧 / 场景变化，附帧时间戳文本）
   → 帧落盘为内部资产（assets + item_assets）
   → 现有 Qwen2.5-VL-3B 多图消息（vision_models，qwen-vl-utils 已装）
   → 分段局部描述 → 文本 LLM 归并（可用 Ollama qwen2.5:7b）
```

- 不新增 conda 环境、不新增服务、不引入 MiniCPM int4 / SkyCaptioner。
- manifest 增加 `input_mode=image_multi|video_frames`、`max_frames=8`、`fps=1.0`、
  `max_pixels=401408`、`max_new_tokens=512`；这些值来自 8GB 安全阀，
  Qwen-VL 图像 token ≈ (W/28)×(H/28)，把 max_pixels 从默认 16384 token 收到约 1280 token
  可把视觉 token 压到约 1/12。
- 验收：1/4/8/16 帧阶梯压测给出明确 OOM 边界；长视频两段式归并；
  offload 与高帧数/高分辨率互斥。

---

## 4. 本地服务接管（新增重点，用户要求"保留、策略灵活"）

### 4.1 检测

`LocalServiceManager` 启动时按可配置候选地址探测（不写死、不扫描内网）：

| 目标 | 探测端点 | 可得信息 |
|---|---|---|
| Ollama（Win11） | `GET /api/version`、`/api/tags`、`/api/ps` | 版本、模型清单（含 size/digest）、已驻留模型与显存 |
| llama-server（Win11） | `GET /health`、`/props`、`/v1/models` | 构建版本、默认采样参数、当前模型与多模态能力 |

**WSL → Win11 的连通口径**：默认 NAT 模式下 `localhost` 由 `wslrelay.exe` 转发，
`http://127.0.0.1:11434` 通常直接可通；不通时取默认网关
（`ip route show default`）访问 `http://<gw>:11434`；Win11 22H2+ 可在
`.wslconfig` 开 `networkingMode=mirrored` 双向互通。
**不建议为方便把 `OLLAMA_HOST` 改成 `0.0.0.0`** —— 那会把未鉴权 API 暴露到局域网；
若用户坚持，界面给出防火墙与 `--api-key` 的明确提示。

### 4.2 手动管理 vs 系统接管（双模式，可随时切换）

| 模式 | 系统能做的 | 系统不做的 |
|---|---|---|
| `manual` | 只读展示：模型列表、参数（`/api/show`）、驻留状态（`/api/ps`）、版本、`/props`；生成调用仍可正常发起 | 不 pull/delete/启停/改环境变量 |
| `managed` | 通过 HTTP 管理模型：`/api/pull`、`/api/create`、`/api/copy`、`/api/delete`、`/api/embed` 按需；可发起带 `keep_alive` 的卸载；可为 llama-server 生成**建议启动命令**（含 `-m/--mmproj/-c/-ngl/--jinja`）供用户确认执行 | 不越界到进程级操作 |

**必须如实呈现的边界**：WSL 内无法直接管理 Windows 进程 —— 不能启停 `ollama.exe` /
`llama-server.exe`、不能读其 stdout、不能改 Windows 侧环境变量（改完须在 Win 侧重启应用）。
因此 llama.cpp 的**启动参数**在 WSL 侧只能「只读展示 + 给出修改命令/配置模板」，
绝不能当成请求参数提交（这是高频误配）。界面把这层单独标记为「启动层（需 Win 侧重启生效）」。

### 4.3 管理页 `/services`

- 卡片：Ollama / llama.cpp，显示 检测状态、版本、端点、模型数、驻留与显存、
  管理模式开关、最近探测时间；
- Ollama 模型表格：名称 / ID / 大小 / 修改时间 / 能力标签（视觉 / 思考 / 工具，
  来自 `/api/show`）/ 是否已驻留 / 操作（pull·copy·delete·卸载·设为默认）；
- llama.cpp 面板：GGUF 目录清单（只读）、mmproj 匹配检查、`/props` 默认采样值、
  建议启动命令一键复制；
- 「应用于工作台」：把选中服务/模型注册成 Provider，随后自动出现在 ② 的模型来源里。

### 4.4 与总策略的衔接

新模型优先在 `/services` 里用 Ollama（pull）或 llama.cpp（放 GGUF + mmproj）接入；
只有探测确认「不支持」时，才走 §0.1 的第 ③ 分支集成进项目并写 manifest。

---

## 5. 动态工作台 ②③（新增重点）

### 5.1 ②③ 的来源分类

① 选择图片、④ 选择队列保持原样。② 改为「来源 + 模型」两级：

| 来源 | ② 的数据源 | ③ 的参数来源 |
|---|---|---|
| `integrated` 系统集成本地模型 | 5 份 manifest（+ 后续按策略集成的新模型） | manifest schemas + `generation_config.json` + 模型专属族 |
| `ollama` 本地 Ollama | `/api/tags` + `/api/show` 能力过滤 | OpenAI 兼容层字段 + 原生 `options` 族 |
| `llama_cpp` 本地 llama.cpp | `/v1/models` + `/props` | 请求层采样字段（启动层只读展示） |
| `cloud` 云端服务 | `/v1/models` 或预设模型清单 | OpenAI 兼容公共层 + 厂商差异标注 |

**能力过滤是硬要求**：纯文本模型（如 `qwen2.5-1.5b-instruct-q4_k_m.gguf`、`qwen2.5:7b`、
`llama3.1:8b`）不出现在 ② 的视觉反推列表里，但出现在"文本加工/翻译/归并"的 LLM 选择器里。
探测失败时退化为「仅公共层 + 手填扩展字段」，不把未知后端当 OpenAI 全兼容。

### 5.2 参数组织：规范化语义键 + 后端别名

调研结论：复杂度不在字段多，而在**同一语义多种叫法与不同层**：

| 语义 | 别名 |
|---|---|
| 输出长度上限 | `num_predict` ≈ `max_tokens` ≈ `max_new_tokens` ≈ `n_predict` ≈ `max_completion_tokens` |
| 上下文长度 | `num_ctx` ≈ `-c/--ctx-size` |
| 重复惩罚 | `repeat_penalty` ≈ `repetition_penalty` |
| 关闭采样 | `do_sample=False`（transformers）/ `temperature=0`（兼容层） |

因此 ③ 存**规范化键**，提交时按来源序列化成后端实际键名，而不是每个后端一套表单。
`param_fields` 表提供 `canonical_key / backend_alias_json / layer / type / default_source /
range / optional / conflicts_with / requires / visibility_when / vram_sensitivity / verified / help_key`。

### 5.3 六层参数与"可选勾选"交互

| 层 | 内容 | ③ 中的呈现 |
|---|---|---|
| 连接层 | base_url / api_key / model | 来自 Provider 配置，不重复填 |
| 启动层 | `-c`、`-ngl`、`--mmproj`、`--cache-type-k`、`-np`、`OLLAMA_*` | **只读卡片** + 修改指引，不参与提交 |
| 请求层 | temperature / top_p / max_tokens / seed / stop / stream / response_format … | **可选勾选 + 填值**主体 |
| 模型配置层 | generation_config / Modelfile PARAMETER / GGUF 元数据 | 显示"当前默认值来自…"，留空即用默认 |
| 模型专属层 | WD14 阈值族、Florence task prompt、Qwen-VL 像素族、JoyCaption 类型×长度 | 按 model_id 显隐，必填项标红 |
| 量化/加载层 | load_in_4bit / device_map / offload / cache_model | 单独成组，标显存风险 |

交互规则：

- 默认只展示「必要参数 + 常用参数（折叠）」；每个可选参数是一个
  **勾选框 + 值控件**，不勾 = 不发送该字段 = 用后端默认；
- 划线显示"留空使用模型默认值"的语义不变，但值来源改为
  `/api/show`、`/props`、`generation_config.json` 动态拉取，前端不硬编码；
- 三态标注：`官方已验证` / `社区口径` / `该后端不支持`（不支持的直接禁用并说明缺哪个能力）；
- 互斥/依赖实时校验：`max_tokens ⟂ max_completion_tokens`、`temperature` 与 `top_p` 建议二选一、
  `do_sample=False` 时温度无效、`num_beams>1` 与显存、`prompt_extend ⟂ shot_type`、
  `denoise<1` 才是图生图；
- 显存敏感项（`max_pixels`、`num_beams`、`max_new_tokens`、`--parallel`、`cache_model`、
  `keep_alive`、`num_gpu`）带橙色标记与一句后果提示；
- 「策略预设」下拉：省显存 / 均衡 / 高质量 / 可复现，一次性勾选一组参数并可再微调；
- 「高级：自定义扩展字段」允许手填后端专有键（KV 形式），提交前校验不覆盖已有规范化键。

参数矩阵、默认值、取值范围、厂商差异、来源引用与帮助文案库见配套文档
`反推工作台-参数配置调研与动态表单规范.md`。

### 5.4 提交契约

```
{ source_kind, provider_id|manifest_id, model_id,
  params: { <canonical_key>: value },     // 仅用户勾选的字段
  extensions: { <raw_key>: value },       // 高级自定义
  capabilities_snapshot, param_schema_version }
```

`param_schema_version` 与 `capabilities_snapshot` 一起进版本快照，
保证"旧任务重跑"时按当时序列化的键名还原，而不是被新版本 schema 悄悄改写。

---

## 6. 帮助提示体系与「使用帮助 / 使用指南」页

### 6.1 四层帮助

| 层 | 形态 | 内容 |
|---|---|---|
| 字段级 | 输入框旁 `?` tooltip | 参数含义、默认来源、范围、互斥、显存后果（由 `help_key` 从 HelpRegistry 取） |
| 分组级 | 折叠区顶部说明 | 该组何时需要配置、留空会怎样 |
| 策略级 | 向导 / 警示条 | 8GB 显存策略、offload 与高帧数互斥、云 Key 与代理、本地服务 bypass |
| 页面级 | `/help` 使用指南 | 完整流程、术语表、场景配方、FAQ、异常排查 |

### 6.2 `/help` 页结构

1. **快速上手**：从选图到生成结果的 6 步图解，标注每一步对应哪个页面；
2. **模型与来源**：四类来源的区别、什么时候选 Ollama / llama.cpp / 集成本地 / 云端；
   列出用户当前 5 个已装模型与 5 个集成模型的定位表（§0.2 + v1 §1.2）；
3. **参数手册**：六层参数族、规范化键 ↔ 后端别名对照、互斥速查、三态标注含义；
4. **场景配方**：动漫打标 / 写实长描述 / 中文直出 / 视频反推 / 英文→中文 /
   SD 标签串 / Flux 自然语言 / Qwen-Image 中文 / Wan 镜头提示 / 反推→文生图→文生视频回环，
   每个配方给出"选什么 + 建议参数 + 为什么"；
5. **Provider 与服务管理**：配置、连通性六层测试、代理覆盖、KeyVault、
   `/services` 手动/接管双模式、WSL→Win11 边界；
6. **8GB 显存须知**：哪些参数线性吃显存、OOM 前兆、降级顺序、CPU offload 的代价；
7. **FAQ 与异常排查**：401/429/超时/证书/能力不支持/模型不存在/task_id 过期/
   结果 URL 失效/视频解码失败/页面刷新后任务恢复；
8. **术语表与版本说明**：raw / normalized / rendered / user_edits、模板版本、
   参数 schema 版本、资产与引用计数。

内容源 `HelpRegistry` 与 `param_fields.help_key` 关联，避免帮助文案与真实 schema 漂移；
指南页可全文搜索，条目详情页与 Provider 页的 `?` 可深链到对应章节。

### 6.3 帮助文案的"实话"原则（调研得出的高频误配）

- `max_pixels/min_pixels` 是**总像素（宽×高）**，不是宽或高；
- llama.cpp 的 `-c/-ngl/--mmproj` 是启动参数，写进请求体无效；
- `seed` 只承诺「同后端同版本近似复现」，不承诺跨模型/跨后端一致；
- `max_tokens` 已被 OpenAI 弃用但国内厂商与本地后端仍以它为主，两键并存且互斥；
- Ollama 原生 `images` 吃裸 base64，OpenAI 兼容层吃 `image_url` data URI；
- SD 括号权重语法对 Flux / Qwen-Image / Wan 只是字面文本；
- WD14 的 `character_threshold` 通常要高于 `general_threshold`。

---

## 7. 工作计划（v2 修订）

> 保持 v1 的 M1–M5 与 WP1–WP16 编号不变（用户已引用 WP14/15/16），
> 新增 WP17、WP18；每阶段仍执行「先契约回归 → 最小补丁 → 全绿 → 更新文档打包」。

### M1 · 基础设施、Provider 骨架与本地服务（WP1–WP4、WP18）

| WP | 内容 | 变化 |
|---|---|---|
| WP1 | DB 迁移 + settings 扩展 + **KeyVault 本机加密落库** + 启动自动加载 | 决策 3 定案 |
| WP2 | Adapter 框架 + `OpenAICompatAdapter` + `CapabilityProbe` | 不变 |
| WP3 | `/api/providers` CRUD / 六层测试 / 导入导出 / 代理覆盖 | 取消 LibreTranslate 默认（决策 2） |
| WP4 | `TranslateAdapter`（云翻译）+ **LLM 翻译兜底** + Ollama 本地 LLM | 决策 2 修订 |
| **WP18（新）** | `LocalServiceManager` + `/services` 页：检测、只读展示、手动/接管双模式、能力过滤、模型管理 API、启动层只读卡片 | 新增（用户第 5 条与总策略） |

### M2 · 视频反推 P0（WP5–WP7）

| WP | 内容 | 变化 |
|---|---|---|
| WP5 | FFmpeg 抽帧服务 + 资产表 | 不变 |
| WP6 | manifest `image_multi/video_frames` + 3B 多图帧推理 | **决策 1 定案为 P0**，不上 MiniCPM/SkyCaptioner |
| WP7 | 两段式长视频归并（可用 Ollama `qwen2.5:7b`）+ 视频任务 UI | 归并 LLM 改走本地服务 |

### M3 · 模板与提示词工程（WP8–WP10）

不变：四层数据模型 + TemplateEngine、模板页 diff/回滚、五种指令 + 自定义指令。
指令调用的 LLM 默认走 Ollama 本地模型（无云 Key 时）或云 LLM。

### M4 · 条目详情闭环、生成与帮助（WP11–WP13、WP17）

| WP | 内容 | 变化 |
|---|---|---|
| WP11 | 来源选择器 + 复制/翻译/LLM 加工 + `generations` 状态机 | 决策 4：结果自动关联回条目 |
| WP12 | `AsyncTaskAdapter` + `ComfyUIAdapter` + 文生图/文生视频 | 不变，结果立即转存 |
| WP13 | 资产画廊、预览/播放、引用计数、**生成物写回版本快照** | 决策 4 定案 |
| **WP17（新）** | `HelpRegistry` + 字段级 tooltip / 策略向导 + `/help` 使用指南页 + 深链 | 新增 |

### M5 · 隔离实验与质量提升（WP14–WP16，按用户决策重写）

| WP | 内容 | 验收 |
|---|---|---|
| **WP14** | **本地 Ollama / llama.cpp 部署接入**：以用户已装服务为准，完成视觉反推（qwen2.5vl:3b/7b 单图多图）、文本 LLM（qwen2.5:7b / llama3.1:8b / llama.cpp 1.5B）、能力探测与过滤器、请求层参数序列化；不新增 WSL 内安装 | 单图 → 多图 → 短视频（3B 多图帧）三级验收；纯文本模型不出现在视觉列表 |
| **WP15** | **运行环境仍选 Ollama / llama.cpp**：已装模型的对照评估（3B vs 7B vs 集成本地 3B），显存/延迟/质量三轴；失败降级策略（7B → 3B → 集成 AWQ） | 单并发压测、8GB 下 OOM 边界、`keep_alive`/`num_gpu` 建议值 |
| **WP16** | **默认建议**：三组回归集与基准报告 + SkyCaptioner / InternVL / MiniCPM 隔离评估（仅在 Ollama / llama.cpp 明确不支持且回归集证明质量收益时才进集成分支） | §1.5 决策门槛全部满足才提升为默认；否则维持隔离实验状态 |

### 7.1 依赖与每阶段固定动作

```
M1 ──> M3 ──> M4
 └──> M2 ──────┘
WP18 属于 M1，是 WP14/WP15 的前置（能力探测与管理接口）
WP17 属于 M4，依赖 WP8/WP11 的真实 schema
M5 可并行做隔离实验，不阻塞 M1–M4
```

每阶段：`pytest -q` 全绿 + `ruff` + `lint-imports` + `py_compile` + `bash -n` +
API 端到端冒烟；干净环境与"模拟真机缓存/变量"两套各跑一遍；
更新 `README.md`、`docs/env-matrix.md`、`docs/conda-env-packages.md`（新模型/服务按 §0.1 策略登记）。

### 7.2 建议默认值（如需调整请指出）

- 视频首版：3B 多图帧，8 帧上限、1 FPS、`max_pixels=401408`、`max_new_tokens=512`；
- 翻译默认：云翻译 Provider（用户自配 Key），无 Key 时 LLM 翻译兜底；
- 本地服务：`manual` 为初始默认，用户显式切换 `managed` 才启用接管；
- GPU 互斥：torch worker 与 Ollama 视觉模型 / ComfyUI 默认不同时常驻，
  `keep_alive=0` 用完即卸作为省显存预设；
- 新环境仅在 WP16 的回归集给出明确质量收益且 Ollama/llama.cpp 不支持时才创建。

---

## 附录 · 待确认的剩余小点（不阻塞开工）

1. `/services` 页是否需要"从 Hugging Face / Ollama 库直接 pull 模型"的进度条（依赖 `/api/pull` 流式响应）；
2. `/help` 是否需要中英双语；
3. 策略预设（省显存/均衡/高质量/可复现）的具体参数组合是否由用户可编辑保存；
4. 云端生成结果是否允许"仅存 URL 不转存"（当前设计默认立即转存，万相/即梦链接仅 24h）。
