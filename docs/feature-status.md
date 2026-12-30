# 反推工作台 · 功能盘点与后续计划（v37）

> 口径：对照 v19 基线、v2/v3/v4 设计方案、`docs/dev-plan.md` 的 I1–I5，
> 以及用户在 v19–v25 期间的 14 类明确需求。**已完成 = 代码/契约/文档已落地**，
> 不等于"真机跑通"；本文件单列「待真机验证」与「受限制/未实现」，不把契约、
> 注入桩、估算值或 draft 报告包装成实测结论。

## 1. 需求追踪（14 类，全部有落地）

| # | 需求 | 落地版本 | 状态 |
|---|---|---|---|
| 1 | 视频首版 3B 多图帧 P0（不上 MiniCPM int4 / SkyCaptioner） | v21 / I2 | ✅ 已实现，真机抽帧待验证 |
| 2 | 不在 WSL 装 llama.cpp / 本地 LibreTranslate | v20 / I1 | ✅ 云翻译 + LLM 兜底；llama.cpp 仅接入已有服务 |
| 3 | 云 Provider Key 本机加密落库 | v20 / I1 | ✅ KeyVault：启动恢复、API 返 `****`、导出脱敏 |
| 4 | 生成结果自动关联回条目并参与版本快照 | v23 / I4 | ✅ `generations` + `prompt_versions` + `item_assets` |
| 5 | WP14/15 走 Ollama/llama.cpp、WP16 用默认建议；本地优先 Ollama→llama.cpp→集成后端 | v24 / I5 | ✅ 服务接管、对照、降级、隔离门槛 |
| 6 | 工作台 ②③ 按 integrated/ollama/llama_cpp/cloud 动态调整；可选参数勾选配置；参数调研；帮助提示与 `/help` | v20–v23、v25–v27 | ✅ 参数矩阵/帮助体系、② 四类来源与提交契约、§4.3「应用于工作台」一键注册 |
| 7 | 图像反推 → LLM → SD/Flux/zImage 等 T2I/I2I 提示词风格；视频反推 → LLM → Wan/MiniMax H3 等 T2V/I2V 风格 | v22–v23 / I3–I4 | ✅ 约 40 模型族、29 模板、3 种加工模式、15 条校验规则、四路渲染 |
| 8 | `/services` 从 HF / Ollama 库 pull 进度条；HF 镜像可选 + 国内镜像清单 | v20 / WP21 | ✅ NDJSON/tqdm 双路径进度、镜像下拉、取消续传；真机进度待验证 |
| 9 | `/help` 中英双语 | v23 / WP17 | ✅ 10 章 65 条 `{key,zh,en,context}`，切语言不重置页面 |
| 10 | 策略预设（省显存/均衡/高质量/可复现）可编辑保存 | v23 / WP22 | ✅ 另存→编辑→应用→快照还原，内置只读 |
| 11 | 云端生成结果允许「仅存 URL 不转存」 | v23 / WP22 | ✅ 四态策略、倒计时/expired/立即转存 |
| 12 | 主题数十套 + 用户自定义 | v22 | ✅ 52 套内置 + CRUD/导入导出，8 变量白名单 |
| 13 | 「重新检测」同时探 WSL Ubuntu 本机安装态；支持接管 WSL 自身进程 | v22 | ✅ 二进制/版本/端口探测 + 受控启停；Win 侧进程仍只读 |
| 14 | 图像/视频反推支持云端或本地模型服务 API | **v25** | ✅ 四类来源 + 多模态 Chat Completions 反推 + 版本快照回写 |

## 2. 已实现功能清单（按子系统）

### 2.1 推理与模型底座（v19 基线，未破坏）
- 5 个真模型：`qwen25-vl-3b-fp16`、`qwen25-vl-3b-awq`、`wd14-vit-tagger-v3`、
  `florence-2-large`、`joycaption-alpha-two-nf4`；5 份 manifest 即权威源；
  双 conda 环境 `vision_models` / `cw-awq`，Python 3.10，离线优先；
- 队列/调度器、动态批次、KeepAlive、worker 看门狗、SSE 事件流、上传分片 + sha256 去重、
  条目原图、版本快照、路径白名单、导出脱敏；
- 1–8 号幂等迁移，重启恢复，非法状态跃迁拒绝。

### 2.2 平台与 Provider（v20 / I1）
- KeyVault 本机加密落库 + 启动自动恢复；`providers` CRUD、六层连通性测试、
  导入导出、代理覆盖；`openai_compat` / `ollama` / `llama_server` / `translate` 适配器；
- 云翻译 Provider + 无 Key 时 LLM 翻译兜底；本地服务 `manual`/`managed` 双模式；
- 下载中心：Ollama `/api/pull` NDJSON 进度、HF `snapshot_download` tqdm 进度、
  镜像注册表（推荐 hf-mirror-com）、取消续传、自定义镜像 https/非内网校验。

### 2.3 视频反推 P0（v21 / I2）
- ffprobe 探测 + 三策略抽帧（固定 FPS / 关键帧 / 场景变化）、帧时间戳文本、
  帧资产登记、1/4/8/16 帧显存估算阶梯；
- `input_mode=image_multi|video_frames` 的 5 份 manifest，仅 2 个 Qwen 形态声明
  `video.supported=true`；交错多图消息构造；长视频分段局部描述 + 文本 LLM 归并；
- `/api/uploads/video`、`/api/videos/*`、`VideoTaskPanel` 完整交互。

### 2.4 模板与提示词工程（v22 / I3、v23 / WP20）
- 四层数据模型 `raw → normalized → rendered → user_edits`、TemplateEngine、
  模板页 diff / 乐观锁 / 回滚、五种指令 + 自定义指令；
- **29 个目标风格模板**（14 图像 + 15 视频）、6 个 `grammar_family`、
  8 组官方口径词表、`negative_mode` 四态、`prompt_extend_policy`；
- `StyleValidator` 15 条规则、`strict_template` / `llm_fields` / `llm_rewrite` 三模式、
  JSON 非法重试降级；四路渲染（Wan T2V / Wan I2V / Hailuo 方括号运镜 / Seedance @引用），
  I2V 丢弃外观与场景、引用按上传顺序、音画过滤。

### 2.5 条目详情闭环与生成（v23 / I4）
- 来源选择器四层、复制/翻译/LLM 加工、`generations` 状态机；
- `AsyncTaskAdapter`（`X-DashScope-Async: enable`）+ `ComfyUIAdapter`、
  不重复提交、15s 轮询守卫、24h 有效期、URL 脱敏；
- 资产画廊（`local`/`remote_url`、引用计数以 `item_assets` 为唯一真相）、
  预览白名单、生成物写回版本快照；
- 存储四态 `always_local` / `url_only` / `url_then_local` / `auto`，倒计时与立即转存；
- 参数预设编辑器（内置只读 + 另存、快照还原）；`/help` 双语 10 章 65 条。

### 2.6 主题与本机服务（v22）
- 52 套内置主题（24 色系 × 暗/亮 + 默认 + OLED/纸墨）+ 自定义主题 CRUD、
  8 变量白名单、色卡预览、JSON 导入导出；
- `service_installs` 本机安装探测（二进制/`--version`/端口监听、只探回环），
  WSL 自身进程受控启停、启动命令模板复制；Win 侧 exe 仍只读。

### 2.7 隔离实验（v24 / I5）
- WP14：5 个已装资产声明、`/api/show` `/props` 能力探测、能力过滤、
  请求层序列化、**单图→多图→短视频**三级递进验收；
- WP15：显存/延迟/质量三轴 × 三候选、单并发强制、8GB OOM 估算阶梯、
  7B→3B→集成 AWQ 降级链、`keep_alive`/`num_gpu` 建议；
- WP16：三组回归集规格 + 8 个协议槽位、§1.5 门槛 16 条、5 个隔离候选、
  `try_promote` 判定、**draft 基准报告**（`docs/benchmark-report-v24.md`）。

### 2.8 四类来源与 API 反推（v25）
- ② 来源两级：`integrated` / `ollama` / `llama_cpp` / `cloud`；能力过滤硬要求
  （纯文本模型不进视觉列表），清单只读 DB/manifest 缓存不触网；
- §5.4 提交契约：`{source_kind, provider_id, model_id, params(canonical_key), extensions,
  capabilities_snapshot, param_schema_version=v25.1}`，后端别名序列化与互斥 warning；
- 图像与视频反推走云端/本地模型服务 API：Ollama 原生 `images` 裸 base64、
  兼容层 `image_url` data URI；视频 FFmpeg 抽帧 → 按帧顺序带时间戳的多图消息；
  结果写 `vision_runs` + `generations` + `prompt_versions`，事件/记录无 Key、base64、URL query；
- 工作台 ② 动态表单（来源下拉、模型列表、参数与扩展字段、契约预览）、
  ③ 按来源切换说明、结果与版本快照展示；视频面板「使用 ② 来源反推（API）」按钮；
- 顺带修复：`ServicesView.vue` 重复 `start` 声明、隔离页 `doLadder` 环境推断、
  `probe_model` 的 Ollama POST 探测、`/api/models` 补 `manifest.video` / `input_mode`。

### 2.9 「应用于工作台」注册（v26 / §4.3–§4.4）

- `service_apply.py` + 4 个 API（`/api/services/applied`、POST/DELETE
  `/api/services/{id}/apply[/…]`）：把已探测服务/模型注册成 Provider，
  随后自动出现在 ② 的模型来源里；`/services` 页模型列表每行有
  「应用于工作台 / 移除」按钮与「已应用于工作台 · source_id」状态；
- 能力以 `model_capabilities` 缓存为准（不按名称猜）：视觉模型注册为
  `vision` Provider 并出现在 ②，`qwen2.5:7b` 等纯文本模型注册为 `llm`
  Provider，只用于文本加工/翻译/归并；
- 幂等（同 adapter+endpoint+model_id 复用，不覆盖用户改名）、
  撤销只删带 `applied_from_service=` 归属标记的 Provider，
  保护手工配置；不触网、不启停进程、不新增 conda 环境；
- 顺带修两处一致性：来源清单只认精确 `model_id`（空值不再误标已注册）、
  反推请求体 `model` 一律以 ② 所选为准，不被 Provider 别名悄悄改写；
- `/help` 补 2 条双语（共 **67 条**），说明注册口径与 model_id 一致性。

### 2.10 当前运行环境与视频扩容准备（v27）

- 「重新检测」按当前运行环境 PATH 判定（Windows 探 Windows、Linux/WSL 探 Linux），
  安装态同步到上卡片服务行，装了未启动显示 `installed`；`runtime` / `sync` 字段与
  页面 PATH 提示、降级原因一并给出；修掉用户报的「装了却显示未检测到」；
- ② 计数与模型名说明（`GET /api/model-sources/explain`）、视频面板模型排除原因
  （`GET /api/videos/model-options`）；cloud 单图能力不再冒充多图；
- 分段局部描述 → 文本 LLM 归并闭环：`segmented` 建任务、每段一条 item、
  `task-segments` / `merge-from-task`、scheduler 自动归并钩子、无 LLM 降级拼接；
- 视频模型部署调查矩阵（`docs/video-model-deployment.md`）、一键建 `cw-video`
  环境脚本、视频模型下载脚本、候选 manifest 隔离与启用脚本；
  **候选不进 registry，5 份在用 manifest 与 ② 的 integrated(5) 不变**。

### 2.11 v28 真机反馈四问的最小补丁

- 「模型列表」404 / `ModuleNotFoundError`：`LocalServiceManager` 去掉运行期
  `import httpx`（改标准库 urllib），失败返回 200 + `SERVICE_MODELS_UNAVAILABLE` + hint；
- 设置页补 `services.local_probe.custom_paths`（支持目录或文件全路径）、候选端点、
  启用开关；`_find_binary` 支持目录型路径；
- 持久化盘点：设置/队列/主题/模板/预设/Provider（含加密 Key）/生成结果/版本快照
  全部落库；新增 `settings.ui.drafts.{workbench,video}` 保存 ②③④ 选择与抽帧参数，
  恢复时校验 id 仍存在，不含密钥/图片；Provider 配置与 Key 重启恢复加回归锁；
- 抽帧策略核查：三策略均由 ffmpeg 滤镜真实执行；补 `showinfo` 的 `pts_time`
  还原真实帧时间（原来一律均匀估算）、0 帧明确报错、`strategy_info` 原理说明；
- `/help` 补 3 条双语 → 10 章 **73 条**。

### 2.12 v29 · custom_paths 优先级修正（真机单条回归）

真机 452 条仅 1 条失败：PATH 存在 `/snap/bin/ollama` 时，v28 的 `_find_binary`
先走 `shutil.which()`，用户显式配置被抢先。改为 **显式配置 > PATH > 常见固定路径**，
抽出 `_probe_path` 助手；该用例改为不依赖真机 PATH，并加 5 条优先级契约锁。
`/help` 条目数不变。

### 2.13 v30 · 视频面板渲染修复与前端导入检查

- 修复 v28/v29 的 `watch` 未导入导致 `VideoTaskPanel` setup 抛错、① 视频面板整块空白
  与 ② 下拉异常（v27 正常）；补导入并把草稿状态前置、onMounted 容错；
- ① 的 image/video 标签纳入草稿持久化；② 加 `watch(modelOptions)` 联动清空；
- 新增 `scripts/check_frontend_imports.py`（36 个前端文件的 Vue API 导入一致性）；
- 设置页补帮助语言 / 记住草稿 / 生成结果默认存储策略；`/help` 语言切换持久化；
- `/help` 补 2 条双语 → 10 章 **75 条**；
- 全局核对：0 处导入不一致、0 处悬空 API 调用、0 处未声明 v-model 引用。

### 2.14 v31 · 视频反推本地/云端 API 路线收口

用户确认视频反推走本地 Ollama / llama.cpp / 云端 AI API，判定标准为
「Capabilities 含 vision 且出现 Projector 才算挂载视觉」。排查 v30 发现不完美支持，
6 处缺口全部补齐：

1. `core/http_client.py`：httpx 可选、urllib 兜底出网（真机两环境实测无 httpx）；
2. `service_catalog.py`：「重新检测」枚举 /api/tags 或 /v1/models 并逐模型
   /api/show(POST)、/props 探测，② 计数与下拉随真机变化；
3. `capabilities_from_probe` 改 vision+Projector 双证据，不再按名称猜；
4. Provider 页新增「能力」编辑（云端声明 multi_image / vision_video）；
5. `frame_markers` 逐帧编号 + 时间戳，抽帧数受来源能力与 8 帧安全阀约束；
6. `/api/model-sources/vision/run-segmented` 分段 API 反推 → 文本 LLM 归并，
   无条目不写版本快照、无 LLM 降级拼接。

使用指南补 3 条双语 → 10 章 **78 条**。无新 conda 环境、无新依赖要求。

### 2.15 v32 · 目录/分类/绑定按真机截图核对

用户发来 21 个 ollama 模型与 6 张截图核对。Ollama 侧检测分类完全正确
（12 视觉已挂载 / 2 待复核 / 7 纯文本 → ② ollama(14)，与官方库口径一致）；
发现 ② 的 `llama_cpp(2)` 是假条目：v31 的 `_declared` 跨 service_kind
借了 ollama 同名播种声明，且 `/props` 是 server 级端点却被套到
`/v1/models` 枚举出的每个模型。v32 修 4 处：声明按来源隔离、
/props 只证实当前加载 GGUF、未枚举行软标 stale 且不进 ②、
Provider 能力快照带证据状态。以后新增 ollama 模型全自动检测分类绑定；
llama.cpp 受 llama-server 单模型限制，需带 `--mmproj` 启动后被 /props 证实。
使用指南补 1 条双语 → 10 章 **79 条**。

### 2.16 v33 · ① 视频反推完全对齐 ② 的四类来源

用户反馈 ① 只能选 2 个集成模型、要求完全像 ② 一样。v21 的「① 集成提交 +
另点按钮用 ② 来源走 API」两套入口属交互割裂，v33 统一：
`/api/videos/model-options` 复用 `list_sources` 并加一层「能否承载多图帧」判定
（integrated 看 manifest video_frames，其余看显式 multi_image/vision_video），
① 两级下拉与 ② 同源、选中回写 ②、主提交按钮按 route 自动分发
（scheduler → /api/videos/tasks；api → /api/model-sources/vision/run[ -segmented]），
队列下拉仅 scheduler 显示，来源选择进草稿。v31 多图门槛与 v32 stale 口径继承。
使用指南补 1 条双语 → 10 章 **80 条**。

### 2.17 v34 · 帧检测升级与用户自定义最大帧数

调研明确「镜头边界检测 ≠ 视频反推选帧」，v34 新增候选检测 → 首/中/尾 +
去重 + 跳过转场 → 按时间二次解码这一层。5 策略（旧 3 保留 +
`scene_content` / `scene_transnet`）、档位 `8/10/12/14/16/18` 用户可选、
ORT CPU/GPU EP 可选且 GPU 不可用时结构化回退、三条提交路线统一不按能力上限降档、
`transnet_v2.onnx` 随下载脚本按需下载且运行时不在线下载。
帧选择质量 A/B 纳入 WP15 回归集，报告新增 `frame_ab` 证据字段与第 6 项真机欠账。
`vision_models` 装 `scenedetect` + `opencv-python` 已获授权并登记在
`docs/conda-env-packages.md` §7，**本轮未实际安装、未编造版本**。
使用指南补 3 条双语 → 10 章 **83 条**。

### 2.18 v35 · 最终视频描述链路与抽帧缺陷修复

用户复查确认 v34「多帧文本 → LLM 最终描述」未完美打通（只有分段归并用 LLM，
单段/单次 API 反推直接把 VLM 文本当最终结果）。v35 新增 `video_finalize`
服务与 `/api/videos/finalize-description`，三条提交路线与任务完成后自动执行，
结果写 generations 并关联版本快照；支持自定义指令；无 LLM 时结构化降级。
同时修 v34 五处真 bug：分段窗失效、TransNetV2 100 帧窗口/25fps 硬编码、
灰度去重指纹未接入、真机 runner 解析顺序、`generations.item_id` 空串。
使用指南补 1 条双语 → 10 章 **84 条**。

### 2.19 v36 · 消除回归用例的本机服务在线依赖

用户报告 v35 包在真机上 `pytest` 1 failed（`degraded` 断言）。判定为测试环境
耦合：用例隔离了视觉反推的出网，但最终描述走真实 ollama adapter；真机
ollama 常驻时成功生成最终描述，属期望行为而非 bug。v36 给两条路线增
`finalize_llm_call` 内部注入透传（不进 HTTP body），用例改为确定性注入，
并加 6 条环境无关契约锁。无用户可见功能变化，使用指南仍为 10 章 84 条。
`pytest -q` **534 passed, 0 warnings**，两套环境各一遍。

### 2.20 v37 · 消除「分段归并」用例的本机服务在线依赖

用户报告 v36 包 `1 failed, 533 passed`：最终描述 `raw` 不含「分段描述」。
根因是 v36 只注入了最终描述 LLM，`video_merge.merge_segments` 仍走真实
`adapter.chat`；真机 ollama 在线时归并 LLM 自由生成文本。真机真归并属
期望行为，故不改产品代码，只在用例中固定 `_pick_llm=None`
（concat_fallback）并加 5 条环境无关契约锁。无用户可见功能变化，
使用指南仍为 10 章 84 条。`pytest -q` **539 passed, 0 warnings**，
两套环境各一遍。

## 3. 未实现 / 受限制 / 待真机验证

### 3.1 明确未做（设计上就不做或按策略推迟）
1. **不新增 conda 环境、不集成 onnx/transformers 后端**：§1.5 门槛 0/16，
   WP16 决策 `maintain_isolation`；只有 Ollama/llama.cpp 明确不支持且回归集证明
   质量收益才考虑集成分支。
2. **MiniCPM int4 / SkyCaptioner / InternVL 全部维持隔离**：5 个候选 `isolated`，
   未作为默认模型，未下载权重。
3. **Win11 侧进程管理仍只读**：不启停 exe、不读 stdout、不代改 Win 侧环境变量；
   Ollama 加速源改 `OLLAMA_REGISTRY_MIRROR` 需 Win 侧完全重启。
4. **llama.cpp 视觉来源当前为 0 条**：`qwen2.5-1.5b-instruct-q4_k_m.gguf`
   是纯文本 GGUF、目录无 mmproj，按能力过滤不能做视觉反推；需用户补多模态
   GGUF + mmproj 后重新探测才会出现在 ②。
5. **云端来源清单当前为 0 条**：需用户在 `/providers` 新建 OpenAI 兼容 Provider
   并声明 `vision_image` 能力；程序不预置任何云厂商 Key 或模型清单。
6. **约 20 个 P2 模板族未拿到官方 prompt guide**：占位模板标 `verified=unverified`，
   不伪装成官方已验证；`MiniMax H3` 按 `minimax_h3` + `hailuo02` 双模板并存待用户确认所指。
7. **视频原生输入**：Ollama 视觉只吃图像，不提供视频输入；视频一律走 3B 多图帧，
   `vision_video` 列表为空，这是协议事实而非缺陷。

### 3.2 沙盒环境限制（不影响真机）
- 本轮沙盒 `npm install` 被中断，导致 `web/node_modules` 若干包的 `package.json`
  被删、`esbuild` 二进制损坏，**完整 `vite build` 未能在本沙盒跑完**；
  已用系统同版本 esbuild 0.25.12 恢复，并用 `@vue/compiler-sfc` 对 **24 个 .vue**
  逐一 `parse + compileScript + compileTemplate`（0 错误，正是用户所报
  "Identifier 'start' has already been declared" 的同类检查），
  配合 36 个前端文件的标签/括号静态检查 + 539 条后端用例 + API 冒烟验证。
  用户真机 node_modules 完整（vite dev 已能启动到编译阶段），不受影响；
  交付包按惯例排除 node_modules，需在真机 `npm install` 后启动。
- 前端静态检查仅剩 `SchemaForm.vue` 两处历史 `=>` 属性导致的误报，
  v21–v24 均有记录，非本轮引入。

### 3.3 待用户真机验证与回填（不改变"代码已完成"的事实）
1. v22 主题切换、自定义主题持久化、WSL Ubuntu 本机安装检测与受控启停
   （用户已表示准备在 WSL 装 ollama/llama.cpp）；
2. v21 视频链路：ffmpeg 抽帧、3B 多图推理、8 帧/1FPS/`max_pixels=401408` 的真机
   OOM 边界与两段式归并；
3. v20 下载中心：Ollama `/api/pull` 流式进度、HF 镜像（含 hf-mirror-com）连通性、
   取消续传、Gated 模型 Token 流程；
4. v23 生成闭环：云 Provider 连通性与 Key、异步任务（万相/即梦/ComfyUI）真机提交、
   15s 轮询、24h 结果链接、`url_only` 倒计时与立即转存；
5. v24 隔离实验：单并发压测、连续 20 次无显存增长、batch=1/2 显存峰值、
   真实 OOM 边界、`keep_alive`/`num_gpu` 建议值验证；
6. v24 回归集：100–200 张图片 / 10–20 个 5–60s 视频样本导入、100 条回归输出、
   质量评分与「回归集证明质量收益」证据；报告从 `draft` 升 `measured`/`accepted`；
7. v25 新链路：云 Provider 与本地 Ollama 视觉 API 真机反推、多图与视频抽帧
   多图消息、版本快照回写、`llm_fields` 加工在 1.5B/7B/云 LLM 上的质量差异；
8. v26 新链路：/services 页用真实 WSL/Win11 侧服务做「应用于工作台」→
   刷新工作台 ② 选择来源 → 提交反推 → 移除注册，确认四步闭环；
9. 29 模板中 P2 族的官方 prompt 口径核实与真机输出比对（12 项真机验证清单
   见 `反推工作台-目标模型提示词风格调研.md` §4.2）；
10. v27：WSL PATH 探测、装了未启动的上卡片显示、分段视频任务的局部描述与文本 LLM
    归并真机结果、视频模型下载/环境脚本/候选启用流程；
11. MiniCPM int4 / SkyCaptioner GGUF 的 mmproj、显存峰值与 `cw-video` 的 `pip list`
    （真机跑通后按 `docs/conda-env-packages.md` §6 登记，未实测不写权威清单）；
12. v28：服务启动后「模型列表」真机读模型、非标路径设置生效、工作台/视频草稿
    刷新恢复、Provider 重启后 Key 恢复、关键帧/场景变化的真实帧时间戳与 0 帧提示；
13. v30：① 视频标签内容完整、② 两下拉联动、切标签后刷新恢复、/help 语言切换持久化；
14. v31：重新检测后目录与 ollama show 清单一致、② 计数随真机变化、
    图像/视频 API 反推、分段 API 归并、云端能力勾选后视频抽帧放行；
15. v32：② 的 llama_cpp 从假 (2) 归零、/props 只证实当前加载 GGUF、
    新增 ollama 模型自动进 ②、删除模型标「已不在目录」；
16. v33：① 出现四类来源、选 ollama 视觉模型后主按钮直接走 API 反推、
    ① 与 ② 双向同步、integrated 路线队列下拉保留；
17. v34：5 种抽帧策略可选、档位 12/18 生效且候选覆盖整段、
    ORT GPU EP 不可用时回退 CPU、`frame_ab` A/B 打分回填；
18. v35：勾选「生成最终视频描述」后三路线均出现最终描述卡片与版本链、
    分段窗各段帧时间戳落在各自区间、TransNetV2 非 100 倍数帧数可用。

## 4. 后续开发计划

**总原则**：不再盲目开新迭代；以你 v22–v37 的测试反馈驱动，
先修真机问题、再回填数据、最后才按门槛讨论集成后端。

| 阶段 | 触发条件 | 内容 |
|---|---|---|
| **A. 真机验收与修复** | 用户准备完环境并反馈测试结果 | 按 `README.md` §29.8 / §30.5 / §31.5 / §32.3 / §33.4 / §34.5 / §35.4 / §36.3 / §37.4 / §38.3 / §39.3 / §40.4 / §41.4 / §42.4 复测清单逐项走；对失败项出最小补丁 + 契约锁 + 重新打包；优先处理 WSL 安装接管、视频抽帧、云 Provider、异步生成 |
| **B. 数据回填与报告** | A 阶段通过 | 把压测/回归输出/质量评分回填 `benchmark_runs` / `regression_results`；重写 `docs/benchmark-report-v24.md`，状态 `draft → measured → accepted`；§1.5 门槛逐条判定 |
| **C. 口径核实与体验补齐** | B 阶段有结论 | 核实 P2 模板族官方 prompt 指南；确认「MiniMax H3」所指并合并/改名双模板；模板 `llm_fields` 在各档 LLM 上的实测对比与推荐标注 |
| **D. 集成分支（条件性）** | 仅当 §1.5 全部门槛满足 + Ollama/llama.cpp 明确不支持 + 回归集证明质量收益 | 才评估 onnx / transformers / AWQ / bnb 后端集成，写 "为什么 Ollama/llama.cpp 不行"、登记 `docs/conda-env-packages.md`、必要时新建 conda 环境；否则维持当前 2 环境方案 |

每阶段固定动作沿用 `docs/dev-plan.md` §7.1：`pytest -q` 全绿 + `ruff` +
`lint-imports` + `py_compile` + `bash -n` + 前端 SFC 编译/标签检查 + API 端到端冒烟，
干净环境与"模拟真机缓存/变量"两套各跑一遍，更新 README、env-matrix、
conda-env-packages 与本文件，再打包交付。

## 5. 一句话结论

代码层面：14 类需求与 WP1–WP23、I1–I5 全部有代码/契约/文档落地，
v25 补齐了「图像/视频反推走云端或本地模型服务 API」并修掉你报的前端报错，
v26 补上 §4.3「应用于工作台」一键注册与两处来源/Provider 一致性修正，
v27 补齐当前运行环境检测、分段归并闭环与视频模型扩容准备，
v28 修掉模型列表的可选依赖/404、补设置项与表单草稿持久化、核准三种抽帧策略的真实实现，
v29 修正 custom_paths 被 PATH 里同名二进制抢先的真机问题，
v30 修复 v28 引入的 watch 未导入导致视频面板整块不渲染，并补前端导入一致性检查，
v31 按真机 ollama show 口径完整支持本地 Ollama/llama.cpp/云端 API 视频反推，
v32 按真机 24 模型截图核对并修正 llama.cpp 假视觉来源与目录增减一致性，
v33 把 ① 视频来源完全对齐 ② 的四类来源并按来源自动路由提交，
v34 升级抽帧检测、用户可选最大帧数与 ORT EP，
v35 打通最终视频描述 LLM 链路并修 5 处抽帧缺陷；
运行层面：系统还处在 **draft / simulated** 状态，真机压测、100 条回归输出与
质量收益证据一项都没回填，因此不新增 conda 环境、不提升任何隔离候选为默认。
下一步由你的测试结果决定，不预设新功能。

### 6.1 v34 新增待真机项

- `scenedetect` / `opencv-python-headless` 安装与 `pip list` 回填（§7）；
- `download_video_models.py --model transnet_v2` 权重下载与 `ORT` EP 实测；
- 5 策略 × 档位 × 三指标的帧选择质量 A/B 打分，作为报告由 draft 升 measured 的证据。

### 6.2 v35 新增待真机项

- 用真机 Ollama 文本 LLM（`qwen2.5:7b` / `llama3.1:8b`）验证最终描述质量；
- 分段窗下各段帧时间戳与 `frames.txt` 实测、TransNetV2 ORT 权重与 EP 实测；
- `make_gray_fingerprint` 真机 ffmpeg 输出的 PGM 指纹去重效果。
