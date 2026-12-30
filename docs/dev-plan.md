# 反推工作台 · 详细开发计划

> 版本：dev-plan / 2026-12-28
> 基线：v19（`239 passed`，5 个图像反推模型全部跑通，2 个 conda 环境固化，双环境包清单随包）
> 上位设计：`反推工作台-后续演进设计方案.md`（v1）、`-v2`、`-v3`、`-v4`；
> 事实底座：`反推工作台-参数配置调研与动态表单规范.md`、
> `反推工作台-目标模型提示词风格调研.md`、`反推工作台-HF镜像与下载源清单.md`
> 本文件是**编码执行依据**：把 WP1–WP22 展开成迭代、文件级任务、接口契约、验收与回归口径。

---

## 0. 开发总原则

1. **不改已跑通的东西**：v19 的 5 个模型、KeepAlive、动态批次、静态图填充、队列选择、
   上传分片、条目原图、版本快照、JoyCaption NF4 全量 out_proj 恢复，一律不动。
   新功能通过**新增表/新增模块/新增路由/新增页面**接入。
2. **契约先行**：每轮先写"接口契约 + 回归断言"，再写实现，最后跑全量。
3. **最小补丁**：一轮只做一个迭代批次，出问题能直接定位到该批次。
4. **事实与推测分开**：镜像站、`verified` 状态、未核实模型族全部显式标注，不伪装成官方结论。
5. **异常可见**：所有自动修正都写 SSE 事件并给用户可见提示，不静默改写、不吞异常。
6. **交互性**：任何长任务（下载、生成、LLM 加工）必须有进度/取消/重试/结果回链；
   切页不重置（KeepAlive），刷新才按持久化状态恢复。

---

## 1. 迭代总览

| 迭代 | 对应阶段 | WP | 交付名 | 主题 |
|---|---|---|---|---|
| I1（已完成） | M1 | WP1–WP4、WP18、WP21 | `...-v20.zip` | 基础平台：DB/KeyVault/Provider/翻译/本地服务接管/下载中心 |
| **I2（已完成）** | M2 | WP5–WP7 | `...-v21.zip` | 视频反推 P0：3B 多图帧 |
| **I3（第一批完成）** | M3 | WP8–WP10、WP19 + 用户新增 WP23/WP24 | `...-v22.zip` | 模板体系 + 目标风格模板 + StyleValidator；52 套主题/自定义主题/WSL 本机检测 |
| **I4（已完成）** | M4 | WP11–WP13、WP17、WP20、WP22 | `...-v23.zip` | 条目详情闭环 + 生成 + 双语帮助 + 预设/存储策略 |
| **I5（已完成）** | M5 | WP14–WP16 | `...-v24.zip` | Ollama/llama.cpp 对照评估、降级、隔离实验与基准报告 |

依赖：`I1 → I3 → I4`，`I1 → I2 → I4`；WP18 是 WP14/15 前置；WP21 依赖 WP18；
WP19 依赖 WP8/WP10；WP20 依赖 WP19 与 I2 的视频 normalized；WP22 依赖 WP17/WP11。
I5 可并行做隔离实验，不阻塞前四轮。

**每轮固定动作**（沿用 v2 §7.1）：

```
① 契约回归（新增 test_*.py，先红）→ ② 最小补丁实现 → ③ pytest -q 全绿
→ ④ ruff / lint-imports / py_compile / bash -n / 前端标签与括号一致性
→ ⑤ API 端到端冒烟（干净环境 + 模拟真机变量各一遍）
→ ⑥ 更新 README / docs/env-matrix.md / docs/conda-env-packages.md / docs/dev-plan.md 状态列
→ ⑦ 打包 zip 并交付
```

质量门槛：`pytest -q` 0 failed 0 warnings；新增断言必须锁住本轮契约；
干净环境与"带真机 `HF_HOME` / `CW_CONDA_ENV_*`"两套各跑一遍。

---

## 2. I1 · 基础平台（已完成，交付 v20）

### WP1 · DB 迁移 + settings 扩展 + KeyVault

**目标**：新表落地、配置持久化、云 Key 本机加密落库并启动自动恢复。

| 项 | 内容 |
|---|---|
| 文件 | `server/app/db/migrations/003_platform.sql`（新）<br>`server/app/core/settings.py`（扩展 DEFAULTS）<br>`server/app/core/keyvault.py`（新）<br>`server/app/core/container.py`（装配）<br>`server/tests/test_v20_wp1_platform.py`（新） |
| 表 | `providers`、`provider_secrets`、`local_services`、`param_fields`、`param_presets`、`mirrors`、`download_tasks`、`templates`、`template_versions`、`instructions`、`generations`、`assets`、`item_assets`、`help_registry`；后 7 张本轮建表，由后续 WP 启用 |
| settings | `ui.language`（zh/en/follow-browser）、`generation.storage_policy`、`network.proxy` 扩展 provider 级覆盖字段、`keyvault`（主密钥来源） |
| KeyVault | 主密钥来自 `CW_KEYVAULT_PASSPHRASE` 或 `data_dir()/keyvault.key`（0600）；PBKDF2-HMAC-SHA256 派生；标准库 CTR（HMAC-SHA256 keystream）+ Encrypt-then-MAC，**不新增 pip 依赖**；`enc_value + nonce + tag` 落 `provider_secrets`；API 只回 `****`；导出脱敏；Key 不进日志/事件/SSE/异常 |
| 验收 | 迁移幂等；旧库（001/002）升级后 239 条基线全绿；KeyVault round-trip、篡改 tag 拒绝解密、缺主密钥时降级为「未配置」而非崩溃；启动 `ProviderRegistry.load_all()` 自动恢复，失败标 degraded 不阻塞启动 |

### WP2 · Adapter 框架 + OpenAICompatAdapter + CapabilityProbe

| 项 | 内容 |
|---|---|
| 文件 | `server/app/providers/{__init__,registry,capabilities,adapters,probe}.py`（新）<br>`server/app/providers/adapters/{base,openai_compat,translate,ollama,llama_server}.py`（新） |
| 契约 | `ProviderSpec`（id/name/kind/base_url/model_id/capabilities_json/proxy_override/secret_ref/enabled/created_at/updated_at）；`Adapter.chat/translate/generate_image/generate_video` 统一返回 `ProviderResult`；`CapabilityProbe` 从 `/v1/models`、`/api/show`、`/props` 推 `chat/vision_image/streaming/json_mode/tools/image_gen/video_gen` |
| 关键点 | 规范化语义键 `output_limit` 按后端序列化为 `max_tokens` / `max_completion_tokens` / `num_predict` / `n_predict`；火山方舟明确两键互斥；`supported` 三态（official/community/unsupported）；探测失败退化为「公共层 + 手填扩展字段」，不把未知后端当 OpenAI 全兼容 |
| 验收 | 同一 `output_limit` 在 4 类来源序列化成正确键名；不支持字段被禁用并给原因；`import-linter` 契约（服务层不导入推理库）不破 |

### WP3 · `/api/providers` CRUD + 六层连通性测试 + 导入导出 + 代理覆盖

| 项 | 内容 |
|---|---|
| 文件 | `server/app/api/providers.py`（新）、`server/app/main.py`（挂路由）、`web/src/views/ProvidersView.vue`（替换占位页）、`web/src/api/client.ts`（接口） |
| 接口 | `GET/POST /api/providers`、`GET/PUT/DELETE /api/providers/{id}`、`POST /api/providers/{id}/test`、`GET/POST /api/providers/export|import`、`GET /api/providers/presets` |
| 六层测试 | DNS/网络 → TLS → 鉴权 → 模型清单 → 能力探测 → 最小调用（chat 或 translate），逐层回报 `layer/ok/latency_ms/detail`；任一层失败即返回结构化结果，不抛 500 |
| 代理覆盖 | provider 级 `proxy_override`（mode/url/bypass_local）优先于全局 `network.proxy`；bypass_local 对 `127.0.0.1`/`localhost` 生效（Win11 Ollama / llama-server 走直连） |
| 验收 | 导出不含任何 Key 明文；导入含脱敏值不覆盖已有 Key；测试失败返回 200 + 结构化层级结果；Provider 预设覆盖 20+ 云厂商兼容端点 + Ollama/llama-server 本地后端 |

### WP4 · TranslateAdapter + LLM 翻译兜底

| 项 | 内容 |
|---|---|
| 文件 | `server/app/providers/adapters/translate.py`（独立 Adapter）、`server/app/services/translation.py`（新） |
| 契约 | 云翻译预设：DeepL、Google、Azure、有道、百度、腾讯、阿里、彩云、Papago；**不安装本地 LibreTranslate**；无 Key 或离线时走 LLM 翻译指令（可指向本地 Ollama `qwen2.5:7b` / `llama3.1:8b` 或云 LLM） |
| 验收 | 云翻译与 LLM 兜底两条路径都可返回；翻译结果写 `generations` 并进版本快照（决策 4）；指令可自定义 |

### WP18 · LocalServiceManager + `/services` 页

| 项 | 内容 |
|---|---|
| 文件 | `server/app/services/local_services.py`（新）、`server/app/api/services.py`（新）、`web/src/views/ServicesView.vue`（新）、router/client.ts |
| 检测 | Ollama：`/api/version`、`/api/tags`、`/api/ps`、`/api/show`；llama-server：`/health`、`/props`、`/v1/models`；候选地址可配置，**不扫描内网** |
| 双模式 | `manual` 只读展示；`managed` 才启用 `/api/pull` `/api/create` `/api/copy` `/api/delete`，可随时切换 |
| 硬边界 | WSL 无法管理 Windows 进程：不启停 exe、不读 stdout、不代改 Win 侧环境变量；llama.cpp 启动参数只读展示 + 命令模板；界面标注「需 Win 侧重启生效」 |
| 验收 | 检测失败标 degraded 不阻塞启动；纯文本模型不出现在视觉反推候选；`/api/show`/`/props` 的默认值作只读展示，不硬编码 |

### WP21 · 下载中心（进度条 + 镜像选择）

| 项 | 内容 |
|---|---|
| 文件 | `server/app/services/downloads.py`（新）、`server/app/api/downloads.py`（新）、`web/src/views/ServicesView.vue` 下载中心区、`docs/hf-mirrors.md`（随包） |
| Ollama | `POST /api/pull` `stream=true` NDJSON → SSE；`status/digest/total/completed` 逐层；`total` 是当前层不是全模型；取消后续传 |
| HF | `huggingface_hub` 的 `tqdm_class` 自定义进度收集器 → 同一套 SSE；`allow_patterns` 只下必需文件；**用 `endpoint=` 逐次传镜像，不改 `HF_ENDPOINT`、不重启服务** |
| 镜像 | `mirrors` 注册表：官方 / `hf-mirror.com`（推荐）/ `hf-mirror.net` / 需真机验证的 ModelScope-HF 与清华 HF 路径 / 自定义；独立源 ModelScope、GitCode AI、wisemodel；Ollama 加速源（阿里云、硅基流动、腾讯云、CSDN、清华 TUNA）单列只读 |
| 安全 | 自定义镜像仅 https、禁 IP/内网/回环/带凭据 URL；落盘在白名单内；Token 走 KeyVault；URL 脱敏不进日志 |
| 验收 | 双层进度条（层/文件级 + 字节级）；取消→续传→成功；Gated 给明确指引；自定义内网地址被拒；下载记录含 endpoint/revision/ETag；完成后可联动 `check_snapshots.py` |

**I1 完成定义**：`pytest -q` 全绿（基线 239 + I1 新增断言）；`/api/health` 回报 `003` 迁移；
`/api/providers`、`/api/services`、`/api/services/downloads`、`/api/services/mirrors` 端到端冒烟通过；
前端 Provider 页不再是占位页、Services 页可展示检测与下载中心；打包 `...-v20.zip`。

---

## 3. I2 · 视频反推 P0（M2 / WP5–WP7）

| WP | 文件级任务 | 验收 |
|---|---|---|
| WP5 | `server/app/services/ffmpeg_probe.py`、`video_frames.py`；`assets`/`item_assets` 启用；FFmpeg 抽帧固定 FPS/关键帧/场景变化、帧时间戳文本落盘 | 1/4/8/16 帧阶梯压测给出 OOM 边界；长视频分段 |
| WP6 | 5 份 manifest 增 `input_mode=image_multi\|video_frames`、`max_frames=8`、`fps=1.0`、`max_pixels=401408`、`max_new_tokens=512`；`worker_base` 多图消息；`qwen-vl-utils` 已在 vision_models | 3B 多图帧推理出描述；不新增 conda 环境；不引入 MiniCPM/SkyCaptioner |
| WP7 | 两段式长视频归并（可用 Ollama `qwen2.5:7b`）；工作台 ① 扩展视频上传（沿用分片与白名单）；视频任务 UI | offload 与高帧数/高分辨率互斥；归并结果进版本快照 |

**I2 实际落地（v21）**：

| 文件 | 作用 |
|---|---|
| `db/migrations/004_video_frames.sql` | `items.video_extract_json` + `video_segments` 表 |
| `services/ffmpeg_probe.py` | ffprobe 元数据探测，缺 ffmpeg / 解码失败一律结构化，错误原文脱敏去路径 |
| `services/video_frames.py` | 三策略抽帧、帧时间戳文本落盘、帧资产登记、总像素缩放与视觉 token 估算、1/4/8/16 帧显存阶梯、offload 互斥提示、长视频分段 |
| `services/video_merge.py` | 两段式归并，无 LLM 时降级拼接并标 degraded，结果写 `generations` + `prompt_versions` |
| `workers/frame_messages.py` | 多图交错时间戳消息；单图退化为 v19 逐字节相同形态 |
| `workers/worker_base.py` | `messages_for` / `frames_of` / `max_frames` helper |
| `api/videos.py` | 视频上传、探测、抽帧、阶梯、归并、分段查询、视频任务创建（只放行支持 `video_frames` 的模型） |
| `scheduler/scheduler.py` | `video_extract_json` 存在时把 `frames` 附到 `request.inputs` |
| 5 份 `models/*/manifest.yaml` | 增 `input_mode` 与 `video` 节；**仅 Qwen2.5-VL-3B fp16/awq 声明 supported=true**（实话原则） |
| 2 份 qwen worker | 多图消息接入，`capabilities.tasks` 增 `image_multi/video_frames` |
| `web/src/components/VideoTaskPanel.vue`、`WorkbenchView.vue` ① | 视频上传/探测/参数/模型队列/提交/重试/结果回链；① 改为图片·视频双 tab，`display-directive=show` 保状态 |
| `tests/test_v21_m2_video_frames.py` | 24 条 I2 契约锁 |

- **验收结果**：`pytest -q` **299 passed, 0 warnings**（275 基线 + 24 条 I2）；
  `ruff` / `lint-imports` / `py_compile` / 前端标签括号检查 / API 端到端冒烟全绿；
  干净环境与带 `CW_OFFLINE=0 HF_HOME CW_CONDA_ENV_MAP` 两套各一遍全绿。
- **未做的真机项**：1/4/8/16 帧阶梯目前是**估算版**，真机 OOM 边界留待 WP15 压测；
  沙盒无 ffmpeg / NVIDIA 权重，抽帧与多图推理用注入式 runner 与消息契约锁住，
  需用户真机复测（见 README 复测段）。

---

## 4. I3 · 模板体系（M3 / WP8–WP10、WP19）

| WP | 文件级任务 | 验收 |
|---|---|---|
| WP8 | `templates`/`template_versions` 启用；四层数据模型 raw → normalized → rendered → user_edits；`TemplateEngine` | 模板记录目标平台、语言、输入字段、渲染语法、示例、negative、版本号 |
| WP9 | 模板页 diff/回滚/乐观锁；`TemplatesView.vue` | diff 覆盖语法族/任务类型/负向模式/权重语法/截断/LLM 模式/词表 |
| WP10 | 五种指令 polish/condense/expand/enrich/summarize + 自定义；`InstructionRunner` | 指令调用默认走本地 Ollama（无云 Key 时），可覆盖为云 LLM |
| **WP19** | 29 个模板 ID 注册（15 图像 + 14 视频）；6 个 `grammar_family`；`llm_fields` 默认模式与 JSON 字段契约；三模式 `strict_template`/`llm_fields`/`llm_rewrite`；`StyleValidator` 15 条规则；词表从官方指南抽取 | 同一图像 raw 四路渲染（SD 标签串 / Flux 自然语言 / Qwen-Image 结构化中文 / MJ 参数尾缀）；跨族括号自动清洗；截断前置提示；模板 ID 与族规则静态断言锁定 |

---

### 4.1 用户新增需求（v22 已实现，编号 WP23 / WP24）

| 编号 | 需求 | 结论与实现 |
|---|---|---|
| **WP23** | 主题太少（原 2 套），要数十套 + 用户自定义 | **确认**：`web/src/theme/themes.ts` 由 24 色系 × 暗/亮 + 2 默认 + OLED/纸墨 = **52 套**内置；`005_themes_and_installs.sql` 给 themes 加 `is_dark`；`/api/themes` CRUD/导入导出（仅允许 8 个已知变量 + 颜色字面量，防 CSS 注入）；`ThemesView.vue` 分组/搜索/色卡/编辑/复制/预览/删除；`themeStore` 同步 `settings.general.theme_id` 与 localStorage |
| **WP24** | 「重新检测」是否检测 WSL Ubuntu 内是否装了 ollama / llama.cpp | **确认答复：v21 不会**，它只按可配置 HTTP 端点探测（默认 127.0.0.1:11434 / 8080），装了但没起服务就看不到。**v22 已补**：`service_installs` 表 + `local_installs.py` 检测 WSL 本机二进制（which + 常见/自定义路径）、版本、端口监听（仅本机回环、不扫描内网）；`/api/services/probe` 与页面「重新检测」同时跑两套探测；managed 模式可**受控启停 WSL 自身进程**（命令由服务端生成、模型路径过白名单、pid 文件记录），Win11 侧仍严格只读 |

### 4.2 I3 第一批实际落地（v22）

| 文件 | 作用 |
|---|---|
| `services/template_catalog.py` | **29 个模板 ID**（调研清单 28 + `hailuo_director`）、**6 个 grammar_family**、15 条校验规则、8 组官方词表；`seed_templates` 入库并写 v1 版本快照 |
| `services/template_engine.py` | 四层 `raw → normalized → rendered → user_edits`、三模式 `strict_template/llm_fields/llm_rewrite`、分族渲染（含 I2V 丢弃外观/场景、引用语法、text_to_render 加引号、跨族括号清洗）、`StyleValidator` 15 条 |
| `services/instructions.py` | 5 种内置指令 + `InstructionRunner`（默认本地 Ollama，无 Provider 时结构化降级并标 degraded） |
| `api/templates.py` | 模板 CRUD、版本 diff、乐观锁、回滚、渲染/校验、指令运行；`/api/templates/families|wordbooks|rules` |
| `web/src/views/TemplatesView.vue` | 替换占位页：筛选/详情/四层渲染试验/校验结果/diff/回滚/指令/规则与词表 |
| `tests/test_v22_i3_templates.py`、`test_v22_themes_installs.py` | 29 + 18 条契约锁 |

**回归**：`pytest -q` **346 passed, 0 warnings**（317 基线 + 29 条 I3 锁；v22 新增需求锁 18 条）；
`ruff` / `lint-imports` / `py_compile` / 前端标签括号 / API 冒烟全绿。

**口径说明**：计划写「29 个模板 = 15 图像 + 14 视频」，调研清单实际是 14 图像 + 14 视频；
v22 补入有官方 cheat sheet 依据的 `hailuo_director` 后为 **14 图像 + 15 视频 = 29**，
总数一致、分布以本段为准。

---

## 5. I4 · 条目详情闭环（M4 / WP11–WP13、WP17、WP20、WP22）

| WP | 文件级任务 | 验收 |
|---|---|---|
| WP11 | 来源选择器 + 复制/翻译/LLM 加工；`generations` 状态机 | 结果自动关联回条目（决策 4） |
| WP12 | `AsyncTaskAdapter`（万相/即梦）+ `ComfyUIAdapter`；轮询不重复提交、间隔 15s；`task_id`/结果链接 24h 写入 | `X-DashScope-Async: enable`；结果链接有效期入 `generations` |
| WP13 | 资产画廊、预览/播放、引用计数、`prompt_versions` 扩展 | 生成物写回版本快照 |
| **WP20** | 14 个视频模板、`shot_motion` 族字段映射、T2V/I2V 分模板、引用编号与上传顺序校验、音画支持过滤、镜头词表 | 同一视频反推可渲染 Wan T2V / Wan I2V / Hailuo 方括号运镜 / Seedance @引用；I2V 丢弃外观与场景字段 |
| **WP17 / WP22** | `HelpRegistry` 双语 `{key, zh, en, context}`；`/help` 页八章 + 「目标风格手册」「镜像与下载」；`param_presets` 编辑器；`storage_policy` 四态 + 倒计时/过期/立即转存 | 中英切换不重置页面；同一 `help_key` 双列齐全（静态断言）；预设另存→编辑→应用→快照可还原；`url_only` 下条目详情仍显示关联与版本，到期标 expired 且可一键转存 |

### 5.1 I4 实际落地（v23）

| 文件 | 作用 |
|---|---|
| `db/migrations/006_generation_closure.sql` | generations 加 remote_task_id / poll_interval_s / last_poll_at / poll_count / source_version_id / output_text / result_payload_json；assets 加 ref_count / thumb_path / 宽高 / 时长 / origin_generation_id；prompt_versions 加 generation_id / assets_json；新增 param_preset_versions |
| `services/generation_service.py` | WP11 来源选择器四层、复制/翻译/LLM 加工与 generations 状态机（非法跃迁拒绝）；WP12 不重复提交、15s 轮询守卫、24h 过期；WP22 四态存储、倒计时/expired/立即转存、取消 |
| `providers/adapters/async_task.py` | `AsyncTaskAdapter`（`X-DashScope-Async: enable`）+ `ComfyUIAdapter`（/prompt、/history）、URL 脱敏、24h 常量；registry.adapter 支持专用异步适配器 |
| `services/asset_gallery.py` | WP13 资产画廊、引用计数（以 item_assets 为唯一真相）、预览白名单、生成物写回版本快照、立即转存 |
| `services/help_content.py` + `api/help.py` | WP17 十章 **59 条**双语 `{key, zh, en, context}`，字段级 help_key 关联 param_fields |
| `services/preset_editor.py` + `api/presets.py` | WP22 参数预设：另存→编辑→应用→快照还原，内置只读，scope_json 与 29 模板联动 |
| `services/video_templates.py` + `api/video_templates.py` | WP20 **15 个视频模板**、shot_motion 字段映射、T2V/I2V 分模板（I2V 丢弃外观与场景）、引用上传顺序校验、音画过滤、官方镜头词表、四路渲染 |
| `web/src/views/` 新增 5 页 | `GenerationsView.vue`、`PresetsView.vue`、`VideoTemplatesView.vue`、`HelpView.vue`，`ItemDetailView.vue` 增关联生成/资产画廊/立即转存；路由与侧栏可滚动 |
| `tests/test_v23_i4_*.py`（4 个文件 41 条） | 契约锁：双语齐全/8+2 章/字段深链、状态机与四层、异步 15s/24h/去重/脱敏、资产引用计数与白名单、预设快照链路、WP20 四路渲染与引用/词表 |

**回归**：`pytest -q` **387 passed, 0 warnings**（346 基线 + 41 条 I4 锁）；
`ruff` / `lint-imports` / `py_compile` / 前端标签括号 / API 端到端冒烟全绿，
干净环境与"带真机 `HF_HOME` / `CW_CONDA_ENV_*`"两套各跑一遍。
前端检查仅剩 `SchemaForm.vue` 两处历史 `=>` 属性导致的静态检查误报，
与 v21/v22 相同、非本轮引入。

**口径说明**：计划写「14 个视频模板」，v22 已补入有官方 cheat sheet 依据的
`hailuo_director`，v23 按 **15 个视频模板**（14 图像 + 15 视频 = 29 模板）落地，
与 §4.2 口径一致。

---

## 6. I5 · 隔离实验（M5 / WP14–WP16）

| WP | 内容 | 验收 |
|---|---|---|
| WP14 | 本地 Ollama / llama.cpp 部署接入：qwen2.5vl:3b/7b 视觉、qwen2.5:7b/llama3.1:8b/1.5B-q4 文本 LLM、能力探测与过滤 | 单图 → 多图 → 短视频三级验收；纯文本模型不进视觉列表 |
| WP15 | 运行环境仍选 Ollama/llama.cpp：3B vs 7B vs 集成 3B 三轴对照；失败降级 7B → 3B → 集成 AWQ | 单并发压测、8GB OOM 边界、`keep_alive`/`num_gpu` 建议值 |
| WP16 | 三组回归集与基准报告 + SkyCaptioner/InternVL/MiniCPM 隔离评估，仅在 Ollama/llama.cpp 明确不支持且回归集证明质量收益时才进集成分支 | 决策门槛全部满足才提升默认；否则维持隔离状态 |

### 6.1 I5 实际落地（v24）

| 文件 | 作用 |
|---|---|
| `db/migrations/007_isolation_lab.sql` | 8 张新表：model_capabilities、capability_checks、benchmark_runs、degradation_events、regression_cases、regression_results、isolation_candidates、benchmark_reports；记录一律带 `simulated` / `status` 标记 |
| `services/model_capability.py` | WP14 已装 5 个模型声明（design-v2 §0.2）、`/api/show` `/props` 能力探测与 degraded 退化、**能力过滤**（纯文本不进视觉列表）、请求层参数序列化（ollama→num_predict / llama_cpp→max_tokens / integrated→max_new_tokens，启动参数移除并 warning）、**单图→多图→短视频**三级递进验收 |
| `services/benchmark.py` | WP15 三轴（显存/延迟/质量）× 三候选（local_3b / local_7b / integrated_3b）、单并发强制、8GB OOM 估算阶梯、**7B→3B→集成 AWQ 降级链**、keep_alive/num_gpu 建议值 |
| `services/regression.py` | WP16 三组回归集规格 + 8 个 Provider 协议槽位、回归结果登记、**§1.5 门槛 16 条**、5 个隔离候选、提升判定与 **draft 基准报告** |
| `api/isolation.py` + `views/IsolationView.vue` | 全套 API 与 `/isolation` 三 tab 页面（能力探测 / 对照降级 / 回归门槛报告） |
| `tests/test_v24_i5_*.py`（3 个文件 23 条） | 契约锁：纯文本过滤、探测退化、序列化与启动层、三级验收递进、单并发拒绝、OOM 估算不标实测、降级链终端、门槛默认维持隔离、报告 draft 与未做真机项 |

**回归**：`pytest -q` **410 passed, 0 warnings**（387 基线 + 23 条 I5 锁）；
`ruff` / `lint-imports` / `py_compile` / 前端标签括号 / API 端到端冒烟全绿，
干净环境与"带真机 `HF_HOME` / `CW_CONDA_ENV_*`"两套各跑一遍。

**实话原则**：真机环境仍在准备，v24 **未做**单并发压测、连续 20 次无显存增长、
真实 OOM 边界、100–200 张图片 / 10–20 个视频样本导入、100 条回归输出与质量评分；
报告状态 `draft`，门槛 0/16，决策 **maintain_isolation**，5 个候选全部 `isolated`，
未新增 conda 环境、未改 5 份 manifest、未改模型 worker。
基准报告同源文件：`docs/benchmark-report-v24.md`。

### 6.2 v25 · 反馈轮补丁（四类来源 + 缺陷修复）

用户测试 v24 反馈：① 服务与下载页编译报错；② 需求中已说明的
「图像/视频反推支持云端或本地 AI 模型服务 API」需按计划补齐；
③ 自查逻辑 bug；④ 全项目功能盘点与后续计划。

| 文件 | 作用 |
|---|---|
| `db/migrations/008_model_sources.sql` | 新建 `vision_runs`，记录来源/能力快照/参数/扩展/脱敏 URL/状态与 simulated 标记 |
| `services/model_sources.py` | ② 四类来源清单（integrated / ollama / llama_cpp / cloud）、能力过滤、URL 脱敏、§5.4 提交契约序列化（canonical_key → 后端别名 + 互斥 warning） |
| `services/provider_vision.py` | 云端/本地 API 图像·视频反推：图片白名单+base64、Ollama 裸 base64 vs 兼容层 data URI、FFmpeg 抽帧多图消息带时间戳、结果写 generations + 版本快照、结构化错误 |
| `api/model_sources.py` + 工作台/视频面板 | 4 个 API；② 两级来源下拉、参数与扩展字段、契约预览；③ 按来源切换；结果/版本快照展示；视频面板 API 反推按钮 |
| `tests/test_v25_model_sources.py`（9 条） | 四类来源与能力过滤、manifest/cloud 来源、契约序列化、白名单与 MIME、两种消息协议与帧时间戳、成功写回版本、结构化失败、视频帧模式、API 冒烟 |

**修复清单**：`ServicesView.vue` 重复 `start` → `startInstall`/`startDownload`；
`api/models.py` 补 `manifest.video`/`input_mode`（视频模型列表不再为空）；
`IsolationView.doLadder` 按模型推断 `service_kind`；
`model_capability.probe_model` 的 Ollama `/api/show` 改 POST 且真机不标桩；
`VideoTaskPanel` 兼容两种 manifest 字段。

**回归**：`pytest -q` **419 passed, 0 warnings**（410 基线 + 9 条 v25 锁）；
`ruff` / `lint-imports` / `py_compile` / `bash -n` / API 冒烟全绿，两套环境各一遍；
`@vue/compiler-sfc` 对 24 个 `.vue` 做 `parse + compileScript + compileTemplate`
**0 错误**。沙盒 npm 依赖被中断损坏，完整 `vite build` 未在沙盒跑完（真机不受影响，
详见 README §31.5）。

**盘点交付**：`docs/feature-status.md`（14 类需求追踪、已实现/未实现/待真机、
A–D 四阶段条件性后续计划）。`/help` 补 3 条双语 → 10 章 **65 条**。
本轮仍不新增 conda 环境、不改 5 份 manifest、不动 v19 调度器与 worker。

### 6.3 v26 · §4.3「应用于工作台」与一致性修正（按 C 阶段清单继续开发）

`docs/feature-status.md` 的 C 阶段列有「补 `/services`『应用于工作台』一键注册」，
本轮按计划提前补齐；无新 DB 迁移（版本保持 8），仍不新增 conda 环境、
不改 5 份 manifest、不动 v19 调度器与 worker。

| 文件 | 作用 |
|---|---|
| `services/service_apply.py` | 已探测服务/模型 → Provider 注册：能力以 `model_capabilities` 为准、视觉进 ②、纯文本只做 llm；幂等复用、`applied_from_service=` 归属标记、撤销只删本功能创建的条目、KeyVault 落库容错 |
| `api/services.py` + 4 个 API | `/api/services/applied`、`POST /api/services/{id}/apply`、`DELETE …/apply/{provider_id}`；`GET /api/services` 增 `applied` 段 |
| `web/src/views/ServicesView.vue` + `api/client.ts` | 模型列表每行「应用于工作台 / 移除」按钮与「已应用于工作台 · source_id」状态 |
| `services/model_sources.py` / `provider_vision.py` | 只认精确 `model_id`（空值不再误标已注册）；请求体 `model` 一律以 ② 所选为准，两者皆空时 `PROVIDER_MODEL_ID_EMPTY` |
| `tests/test_v26_service_apply.py`（9 条） | 注册进 ②、幂等不覆盖、纯文本只做 llm、llama.cpp `llama_server`、空 model_id 不再误匹配、请求体以 ② 为准、结构化错误与撤销保护、撤销后 `needs_provider` 复原、API 冒烟与 Key 脱敏 |

**回归**：`pytest -q` **428 passed, 0 warnings**（419 基线 + 9 条 v26 锁）；
`ruff` / `lint-imports` / `py_compile` / `bash -n` / API 冒烟全绿，两套环境各一遍；
`@vue/compiler-sfc` 对 24 个 `.vue` 做 `parse + compileScript + compileTemplate`
**0 错误**；`/help` 补 2 条双语 → 10 章 **67 条**。
沙盒 npm 依赖恢复受进程限制，完整 `vite build` 仍未跑完（真机不受影响，
详见 README §32.3）。`docs/feature-status.md` 同步更新到 v26。

### 6.4 v27 · 当前运行环境检测、分段归并闭环、视频模型扩容准备

v26 真机反馈：装了 WSL Ubuntu 的 ollama / llama.cpp 且能读模型信息，
但点「重新检测」仍显示「未检测到本地服务（标 degraded）」；同时要求
后续增加视频反推模型、给出一键建环境脚本与下载脚本。

| 文件 | 作用 |
|---|---|
| `services/runtime_context.py`、`service_sync.py` | 判定当前运行环境（Win/Linux+WSL）；把 `service_installs` 同步成 `local_services` 行，装了没起也显示 installed，不降级已有 ok |
| `api/services.py`、`views/ServicesView.vue` | GET/POST 统一三步探测（安装态→服务行→HTTP）；返回 `runtime`/`sync`；页面显示环境、PATH 提示、降级原因与来源计数 |
| `api/videos.py`、`services/video_frames.py`、`video_merge.py`、`scheduler.py` | `GET /api/videos/model-options`；`segmented` 建任务每段一条 item；`-ss/-t` 分段抽帧与 ts 偏移；`segments_from_task` 从版本快照取局部描述；`task-segments`/`merge-from-task`；scheduler 自动归并钩子 |
| `services/model_sources.py`、`api/model_sources.py`、`views/WorkbenchView.vue` | `explain` 端点解释四类来源计数与模型名；「计数怎么来的」展开；cloud 不再把单图能力当多图；`provider_vision` 多图默认拒绝 |
| `docs/video-model-deployment.md`、`scripts/create_video_env.sh`、`scripts/download_video_models.py`、`scripts/enable_video_model.sh`、`models/video_candidates/*` | Ollama/llama.cpp 部署支持调查矩阵；一键建 `cw-video`；下载清单（endpoint= 逐次传镜像）；候选 manifest 隔离不进 registry |
| `tests/test_v27_runtime_video.py`（13 条） | 运行环境、安装态同步、装了没端点也显示、模型选项、explain 一致性、cloud 多图真实性、分段任务/归并/自动钩子、扩容资产与候选隔离、前端契约 |

**回归**：`pytest -q` **441 passed, 0 warnings**（428 基线 + 13 条 v27 锁）；
`ruff` / `lint-imports` / `py_compile` / `bash -n` / API 冒烟全绿，两套环境各一遍；
24 个 `.vue` 的 SFC 编译 0 错误；`/help` 补 3 条双语 → 10 章 **70 条**。
沙盒 `vite build` 限制同 §6.3（真机 `npm install` 后复核）。
`docs/feature-status.md` 同步更新到 v27。

### 6.5 v28 · 真机反馈四问的最小补丁（模型列表 / 设置 / 持久化 / 抽帧策略）

按 A 阶段「真机验收与修复」处理用户 v27 反馈；不动 5 份在用 manifest、
不改分段任务主干、不新增 conda 环境或 DB 迁移（版本保持 8）。

| 文件 | 作用 |
|---|---|
| `services/local_services.py` | `_get` / `manage` 去掉运行期 `import httpx`，本机回环改标准库 urllib；根因是服务端解释器缺 httpx 时异常类名被透传为 404 detail |
| `api/services.py` | `/api/services/{id}/models` 失败返回 200 + `SERVICE_MODELS_UNAVAILABLE` + hint，不再 404 |
| `web/src/views/ServicesView.vue` | `showModels` 按 `r.ok` 展示原因与提示 |
| `web/src/views/SettingsView.vue`、`stores/app.ts`、`core/settings.py` | 设置页新增本机探测配置（非标路径/目录、候选端点、开关）；store 兜底旧数据；`ui.drafts` / `remember_drafts` 段 |
| `services/local_installs.py` | `_find_binary` 支持目录型 custom path |
| `web/src/views/WorkbenchView.vue`、`components/VideoTaskPanel.vue` | ②③④ 与抽帧/分段参数草稿 400ms 防抖写回、恢复时校验 id 仍存在；不含密钥/文件 |
| `services/ffmpeg_probe.py`、`services/video_frames.py`、`api/videos.py` | `_run` 保留 stderr；三策略统一 `showinfo`；`parse_showinfo_pts` 还原真实 pts；`ts_source` 回报；0 帧 `NO_FRAMES_EXTRACTED`；`strategy_info` 暴露原理 |
| `tests/test_v28_probe_drafts_frames.py`（11 条） | 零 httpx 依赖、结构化失败、custom_paths 生效、草稿互不覆盖、Provider 配置+Key 重启恢复、策略滤镜/showinfo、pts 解析、关键帧真实 pts、0 帧报错、分段偏移、前端契约 |

**抽帧策略核查结论**：三策略均由 ffmpeg 滤镜真实执行（fps / pict_type=I / scene 分数），
但 v27 丢弃 `showinfo` 的 stderr、时间戳一律均匀估算，对非固定 FPS 是假时间；
v28 修为真实 `pts_time`，解析失败才降级估算并显式 warning。

**回归**：`pytest -q` **457 passed, 0 warnings**（441 基线 + 11 条 v28 锁 + 5 条 v29 锁）；
`ruff` / `lint-imports` / `py_compile` / `bash -n` / API 冒烟全绿，两套环境各一遍；
24 个 `.vue` 的 compiler-sfc 编译 0 错误；`/help` 补 3 条双语 → 10 章 **73 条**。
`docs/feature-status.md` 同步到 v28。

---

## 7. 横向要求：异常与交互

| 类别 | 必须覆盖 |
|---|---|
| 网络 | 401/403/429/超时/TLS 证书/代理不可达/DNS 失败；六层测试结构化回报 |
| 能力 | 后端不支持某字段 → 禁用并说明缺哪个能力；探测失败退化公共层 |
| 下载 | 镜像探测失败标 degraded；Gated 给申请 + Token 指引；同步延迟提示换源；中断续传；磁盘预估；ETag/SHA256 校验失败不标可用 |
| 生成 | `task_id`/结果 URL 24h 过期；不重复创建任务；URL 脱敏；`url_only` 倒计时与 expired 态 |
| 显存 | `max_pixels`/`num_beams`/`max_new_tokens`/`--parallel`/`cache_model`/`keep_alive` 标橙色；offload 与高帧数/高分辨率/多并发互斥；GPU 锁沿用 v19 |
| 数据 | 配置缺新字段补默认；迁移幂等；Key 不进日志/事件/SSE/异常；自定义 URL 防 SSRF |
| 交互 | 所有长任务有进度/取消/重试/结果回链；自动修正写事件且可见；切页不重置、刷新按持久化恢复；字段级 `?` 深链帮助章节 |

---

## 8. 交付物与状态跟踪

| 迭代 | WP 状态 | 交付包 |
|---|---|---|
| I1 | 已完成（275 passed） | `反推工作台-P0整合交付-v20.zip` |
| I2 | 已完成（299 passed） | `反推工作台-P0整合交付-v21.zip` |
| I3 | 第一批完成（346 passed） | `反推工作台-P0整合交付-v22.zip` |
| I4 | 已完成（387 passed） | `反推工作台-P0整合交付-v23.zip` |
| I5 | 已完成（410 passed，报告为 draft） | `反推工作台-P0整合交付-v24.zip` |

每次打包纳入：`README.md`、`docs/`、`models/`（5 份 manifest 与 worker）、
`server/`、`web/src/`、`scripts/`、`docs/dev-plan.md` 状态列更新；
文档类上位设计（v1–v4、三份调研、镜像清单）同步进 `docs/`。

---

## 9. 已知限定（不随开发推进而消失）

1. 8GB 显存真实约束是 `GPU 余量 × 视觉 token × 上下文 × 并发`；CPU offload 只解决"能不能启动"，
   不保证交互延迟。
2. WSL 无法管理 Windows 进程；Ollama 加速源与 llama.cpp 启动参数只能在 Win 侧改并重启。
3. 镜像站多为第三方/社区维护，可用性与同步范围随时变化；清单里多项标「需真机验证」。
4. 约 20 个 P2 模型族未取得官方 prompt guide，只能占位并标 `verified=unverified`。
5. 真模型仍受生成环境无 conda/NVIDIA 权重限制；靠 stub 回归、契约对齐与用户真机测试保证。

### 6.6 v29 · custom_paths 优先级修正（真机回归单条失败）

用户真机跑 v28 全量：452 条仅 `test_settings_custom_paths_persist_and_take_effect` 失败，
原因是 PATH 里有 `/snap/bin/ollama`，`_find_binary` 先走 `shutil.which()` 抢先返回，
设置页填的非标目录不生效。这不是测试写错，是实现口径错误：用户显式配置应压过
PATH 里的隐式发现。

- `services/local_installs.py`：抽出 `_probe_path`；查找顺序改为
  **显式 custom_paths > 当前运行环境 PATH > COMMON_PATHS**；
- `tests/test_v28_probe_drafts_frames.py`：该用例 monkeypatch `which` 返回
  `/snap/bin/ollama`，环境无关且固化新口径；
- `tests/test_v29_custom_path_priority.py`（5 条）：显式目录/文件压过 PATH、
  PATH 回退、COMMON 兜底、`_probe_path` 助手。

**回归**：`pytest -q` **457 passed, 0 warnings**，两套环境各一遍；ruff / lint-imports /
py_compile / bash -n / 24 个 `.vue` compiler-sfc 编译 / API 冒烟全绿。

### 6.7 v30 · 视频面板渲染修复、② 下拉联动与前端导入检查（A 阶段真机回归）

用户 v29 全量 pytest 通过，但 v28/v29 视频反推 ① 相对 v27 整块空白、② 两个下拉异常。
根因：v28 给 `VideoTaskPanel.vue` 加了 `watch(...)` 却没导入 `watch`，setup 抛
`ReferenceError` 导致组件不渲染；compiler-sfc、标签检查、后端 pytest 均不校验自由变量。

| 文件 | 作用 |
|---|---|
| `web/src/components/VideoTaskPanel.vue` | 补 `watch` 导入；草稿状态前置；onMounted 容错 |
| `web/src/views/WorkbenchView.vue` | `activeTab` 记忆、草稿写回/恢复、`watch(modelOptions)` 联动清空、草稿 watch `flush:'post'` |
| `web/src/views/SettingsView.vue`、`stores/app.ts`、`views/HelpView.vue` | 设置页补界面与策略 3 项；store 兜底 ui/generation；帮助语言持久化 |
| `scripts/check_frontend_imports.py` | 新增前端 Vue API 导入一致性检查（负向用例锁住本轮根因） |
| `server/app/services/help_content.py` | 补 2 条双语 → 10 章 75 条 |
| `server/tests/test_v30_frontend_runtime_contracts.py`（8 条） | 检查器正负向、面板完整内容、tab/下拉契约、设置与帮助持久化、help registry、API 路径对齐 |

**回归**：`pytest -q` **465 passed, 0 warnings**（457 基线 + 8 条 v30 锁），两套环境各一遍；
ruff / lint-imports / py_compile / bash -n / 24 个 `.vue` 编译 / 36 个前端文件括号与导入检查 /
API 冒烟全绿。全局核对：0 处导入不一致、0 处悬空 API 调用、0 处未声明 v-model 引用。

### 6.8 v31 · 视频反推完整支持本地 Ollama / llama.cpp / 云端 AI API（路线收口）

用户确认：视频反推走本地 Ollama / llama.cpp / 云端 AI API；判定标准是
`Capabilities` 含 `vision` 且出现 `Projector` 才算挂载视觉通道；公共前置是
FFmpeg 抽帧 → 多帧图像 → 文本。排查 v30 得 6 处缺口并全部补齐。

| 文件 | 作用 |
|---|---|
| `server/app/core/http_client.py`（新） | httpx 可选 / urllib 兜底出网；代理与覆盖；本机回环绕过代理 |
| `server/app/providers/adapters/openai_compat.py` | 三个 chat 与 translate 统一 `_post_chat`，移除 DEPENDENCY_MISSING |
| `server/app/providers/probe.py` | connectivity_test 用 HttpTransport，不再要求 httpx |
| `server/app/services/service_catalog.py`（新） | 枚举 /api/tags、/v1/models + 逐模型 /api/show(POST)、/props 刷新能力缓存 |
| `server/app/services/model_capability.py` | vision+Projector 双证据；vision_verified/needs_verification/projector；去名称猜测 |
| `server/app/services/local_services.py` | 模型列表以能力缓存为准，未探测标 unverified |
| `server/app/services/model_sources.py` | 本地来源带验证状态与待复核提示 |
| `server/app/services/provider_vision.py` | 逐帧编号时间戳、视频路径白名单、帧数上限、抽帧告警合并、`run_segmented_vision` |
| `server/app/services/video_merge.py` | 无条目时不强写 FK 表与版本快照 |
| `server/app/api/services.py`、`api/model_sources.py` | `/api/services/catalog*`、`/api/model-sources/vision/run-segmented` |
| `web/src/{api/client.ts,views/ServicesView.vue,views/ProvidersView.vue,components/VideoTaskPanel.vue}` | 目录卡片与刷新、Provider 能力编辑、分段 API 按钮 |
| `server/app/services/help_content.py` | 补 3 条双语 → 10 章 78 条 |
| `server/tests/test_v31_local_cloud_video_route.py`（11 条） | 零 httpx 真 HTTP、能力四态、目录联动、逐帧时间戳、分段归并、白名单、前端契约 |

**回归**：`pytest -q` **476 passed, 0 warnings**（465 基线 + 11 条 v31 锁），两套环境各一遍；
ruff / lint-imports / py_compile / bash -n / 24 个 `.vue` 编译 / 36 前端文件导入检查 /
API 冒烟全绿。无新 conda 环境、无新依赖要求（反而降低）。

### 6.9 v32 · 按真机 24 模型截图核对目录、分类与绑定

用户发来 21 个 ollama 模型清单、Ollama 官方库分类表与 6 张界面截图，
核对「检测/分类、各处绑定显示、以后新增模型能否自动检测」。
结论：Ollama 侧完全正确（12 已挂载 / 2 待复核 / 7 纯文本 → ② ollama(14)），
llama.cpp 侧 `llama_cpp(2)` 是假条目。

| 文件 | v32 处理 |
|---|---|
| `services/model_capability.py` | `_declared(name, service_kind)` 来源隔离，不再跨 kind 借 ollama 同名播种声明；`probe_model(listed_only=True)` 给 /v1/models 未被加载条目标 /v1/models + 待复核；`filtered_lists` 跳过 stale |
| `services/service_catalog.py` | `_props_current_model` 解析 /props 的 model/model_path/model_alias；只取一次 /props 且只给当前加载模型吃 mmproj 证据；refresh 末尾软标 `in_catalog=false` 与恢复；`catalog_row`/`summary` 暴露 in_catalog、listed_only、stale |
| `services/model_sources.py` | `_in_catalog(row)` 正确把 sqlite3.Row 转 dict，② 跳过 stale |
| `services/service_apply.py` | Provider 能力快照带 vision_verified / needs_verification / projector / probe_source |
| `services/help_content.py` | 补 1 条双语 → 10 章 79 条 |
| `web/src/views/ServicesView.vue` | 目录卡片加「已不在目录」计数，明细加「仅列出·未加载」标签 |
| `tests/test_v32_catalog_kind_isolation.py`（7 条） | 跨 kind 隔离、/props server 级边界、真机画像复盘、新增模型自动绑定、删除标 stale |

**回归**：`pytest -q` **483 passed, 0 warnings**（476 基线 + 7 条 v32 锁），两套环境各一遍；
ruff / lint-imports / py_compile / bash -n / 24 个 `.vue` 编译 / 前端导入一致性 / API 冒烟全绿。

### 6.10 v33 · ① 视频反推完全对齐 ② 的四类来源

用户反馈 ① 只能选 2 个集成模型，要求完全像 ② 一样。根因是 v21 把
「① 集成模型提交」与「另点按钮用 ② 来源走 API」做成两套入口，交互割裂。

| 文件 | v33 处理 |
|---|---|
| `server/app/api/videos.py` | `/api/videos/model-options` 复用 `model_sources.list_sources`；返回 sources / by_source / source_kind_options / excluded_sources / route_note / criterion，每项带 route；保留 supported/excluded/note 兼容 |
| `web/src/components/VideoTaskPanel.vue` | 两级来源+模型下拉、videoRoute/effectiveSourceId computed、主按钮按 route 分发、移除两个额外 API 按钮、队列仅 scheduler 显示、来源选择进草稿、syncFromProps 兼容 ② 裸 integrated id、复用 explainModelSources |
| `web/src/views/WorkbenchView.vue` | `:source-id="selectedModel"`、`@pick-source="onVideoPickSource"`、`suppressSourceWatch` 守卫 |
| `server/app/services/help_content.py` | 补 1 条双语 → 10 章 80 条 |
| `server/tests/test_v33_video_source_parity.py`（8 条） | 四类来源与 route、① ⊆ ② 且 capabilities 一致、单图云排除、stale、真机 14 模型、前端接线与 API 对齐 |

**回归**：`pytest -q` **491 passed, 0 warnings**（483 基线 + 8 条 v33 锁），两套环境各一遍；
ruff / lint-imports / py_compile / bash -n / 24 个 `.vue` 编译 / 前端导入一致性 / API 冒烟全绿。

### 6.11 v34 · 帧检测升级与用户自定义最大帧数（WP24–WP26）

用户审核通过清单并裁决两处边界：max_frames 是用户最终上限（候选 ≤ 全取，>
按首/中/尾+去重+跳过转场选到该档位；OOM/offload 由用户调档位）；transnet_v2
权重随下载脚本按需下载、运行时不在线下载。

| WP | 文件 | 内容 |
|---|---|---|
| WP24 | `server/app/services/frame_detection.py`、`video_frames.py`、`api/videos.py`、`api/model_sources.py`、`services/provider_vision.py`、`web/src/components/VideoTaskPanel.vue`、5 份 manifest | 5 策略（旧 3 保留）、候选检测、首/中/尾+去重+跳过转场、档位 8/10/12/14/16/18、三路线不降档、`selection` 可复现快照 |
| WP25 | `frame_detection.resolve_ort_ep`、`scripts/download_video_models.py`、`scripts/install_check.py`、`docs/conda-env-packages.md` §7 | ORT CPU/GPU EP 与结构化回退、transnet_v2 按需下载与权重名规范化、可选依赖探测、环境授权回填口径 |
| WP26 | `services/regression.py`、`services/benchmark.py` 阶梯、`help_content.py`、`docs/feature-status.md` | 帧选择质量 A/B 回归轴与报告 `frame_ab` 证据、帮助 3 条双语、盘点同步 |

**不改什么**：v21~v33 旧策略行为（`selection=False` 路径逐字节兼容）、
5 个反推模型 worker、conda 环境方案、离线镜像口径、WP15 三轴骨架。

**回归**：`pytest -q` **511 passed, 0 warnings**（491 基线 + 20 条 v34 锁），两套环境各一遍；
ruff / lint-imports / py_compile / bash -n / 24 个 `.vue` 编译 / 前端导入一致性 / API 冒烟全绿。

### 6.12 v35 · 最终视频描述链路与抽帧缺陷修复（WP27）

用户复查「视频多帧推理文本 → 文本 LLM → 最终视频描述」是否打通。结论：v34
未打通（只有分段归并用 LLM），且查出 5 处抽帧真 bug。

| WP | 文件 | 内容 |
|---|---|---|
| WP27 | `services/video_finalize.py`（新）、`services/provider_vision.py`、`api/model_sources.py`、`api/videos.py`、`scheduler/scheduler.py`、`web/src/components/VideoTaskPanel.vue`、`api/client.ts`、`services/generation_service.py` | 多帧文本 → 文本 LLM → 最终视频描述；三提交路线 + 任务完成后自动执行 + 手动端点；版本快照关联；状态机补 degraded 终态 |
| WP27-b | `services/frame_detection.py`、`services/video_frames.py`、`services/video_merge.py` | 分段窗、TransNetV2 滑窗/真实 fps、灰度去重指纹生产接入、runner 解析顺序、空 item_id 归一 |

**不改什么**：v34 的 5 策略/档位/ORT EP 口径、5 个反推模型 worker、
conda 环境方案、离线镜像与下载脚本；旧 `selection=False` 路径仍逐字节兼容。

**回归**：`pytest -q` **528 passed, 0 warnings**（511 基线 + 17 条 v35 锁），
两套环境各一遍；ruff / lint-imports / py_compile / bash -n /
24 个 `.vue` 编译 / 前端导入一致性 / API 冒烟全绿。

### 6.13 v36 · 消除回归用例的本机服务在线依赖（WP28）

用户报告 v35 包 `pytest` 1 failed：最终描述断言 `degraded=True` 在真机
（WSL ollama 常驻）变成成功分支。判定为测试环境耦合，非产品缺陷；
真机成功生成最终描述属期望行为。

| WP | 文件 | 内容 |
|---|---|---|
| WP28 | `services/provider_vision.py`、`tests/test_v35_finalize_and_frame_fixes.py`、`tests/test_v36_env_independent_contracts.py`（新） | 两条路线增 `finalize_llm_call` 内部注入透传（不进 API body）；用例改确定性注入；6 条环境无关契约锁 |

**不改什么**：v35 产品行为、API 契约、5 策略/档位/ORT EP、5 个模型 worker、
conda 环境方案、使用指南（无用户可见功能变化，保持 10 章 84 条）。

**回归**：`pytest -q` **534 passed, 0 warnings**（528 + 6），两套环境各一遍；
ruff / lint-imports / py_compile / bash -n / 24 个 `.vue` 编译 /
前端导入一致性 / API 冒烟全绿。

### 6.14 v37 · 消除「分段归并」用例的本机服务在线依赖（WP29）

用户报告 v36 包 `1 failed, 533 passed`：最终描述 `raw` 不含「分段描述」。
判定为 v36 遗留的同类环境耦合——`video_merge.merge_segments` 仍走真实
`adapter.chat`，真机 ollama 在线时归并 LLM 自由生成文本，冲掉 transport
注入的确定性分段文本。真机真归并属期望行为，**不改产品代码**。

| WP | 文件 | 内容 |
|---|---|---|
| WP29 | `tests/test_v35_finalize_and_frame_fixes.py`、`tests/test_v36_env_independent_contracts.py`、`tests/test_v37_merge_step_env_independent.py`（新） | 用例开头 monkeypatch 固定 `_pick_llm=None` 使归并走 concat_fallback；源码契约断言同步；5 条环境无关契约锁 |

**不改什么**：v36 产品行为与 API 契约、v35 最终描述链路与抽帧修复、
5 策略/档位/ORT EP、5 个模型 worker、conda 环境方案、使用指南（10 章 84 条）。

**回归**：`pytest -q` **539 passed, 0 warnings**（534 + 5），两套环境各一遍；
ruff / lint-imports / py_compile / bash -n / 24 个 `.vue` 编译 /
前端导入一致性 / API 冒烟全绿。
