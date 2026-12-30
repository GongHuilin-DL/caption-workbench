"""HelpRegistry 双语内容源（I4 / WP17）。

八章结构来自 design-v2 §6.2，另加「目标风格手册」与「镜像与下载」两章。
每条 {key, zh, en, context}，同一 key 的 zh/en 必须齐全（测试静态断言）。
事实点只写调研文档与设计里已确认的口径，不自造。
"""
from __future__ import annotations

import json

SECTIONS = [
    ("quickstart", "快速上手", "Quick start"),
    ("models", "模型与来源", "Models & sources"),
    ("params", "参数手册", "Parameter manual"),
    ("recipes", "场景配方", "Scenario recipes"),
    ("providers", "Provider 与服务管理", "Providers & services"),
    ("vram", "8GB 显存须知", "8GB VRAM notes"),
    ("faq", "FAQ 与异常排查", "FAQ & troubleshooting"),
    ("glossary", "术语表与版本说明", "Glossary & versions"),
    ("style_handbook", "目标风格手册", "Target style handbook"),
    ("mirrors", "镜像与下载", "Mirrors & downloads"),
]

# (key, zh, en, context, section)
_ENTRIES: list[tuple[str, str, str, str, str]] = [
    # 1 快速上手
    ("quickstart.flow", "选图/视频 → 选模型 → 调参数 → 选队列 → 提交 → 在条目详情看版本与生成结果。",
     "Pick image/video → model → params → queue → submit → inspect versions and generations in item detail.",
     "工作台 ① 图片/视频双 tab；② 模型；③ 参数；④ 队列", "quickstart"),
    ("quickstart.repro", "重跑整任务按参数快照复现；单条结果可用「复制」导出。",
     "Rerun replays the task from its parameter snapshot; use Copy for a single result.",
     "任务详情 → 重跑；条目详情 → 重跑整任务（按快照复现）", "quickstart"),
    ("quickstart.recovery", "页面刷新后按 DB 状态恢复；中断任务由启动恢复逻辑标记为 INTERRUPTED。",
     "Refresh restores from DB state; interrupted tasks are marked INTERRUPTED on startup.",
     "AC-10 页面刷新后任务恢复", "quickstart"),
    ("quickstart.versions", "同一条目的每次加工/归并/生成都进 prompt_versions 版本快照，可逐版查看。",
     "Every edit/merge/generation appends a prompt_versions snapshot; browse them by version.",
     "决策 4：结果自动关联回条目", "quickstart"),

    # 2 模型与来源
    ("models.four", "四类来源：本地 Ollama / llama.cpp、集成本地 5 个模型、云端 API、云翻译。",
     "Four source kinds: local Ollama/llama.cpp, five integrated local models, cloud APIs, cloud translation.",
     "§0.2 与 v1 §1.2 模型定位表", "models"),
    ("models.integrated", "集成 5 个模型：Qwen2.5-VL-3B（AWQ/FP16）、Florence-2、JoyCaption、WD14 Tagger。",
     "Five integrated models: Qwen2.5-VL-3B (AWQ/FP16), Florence-2, JoyCaption, WD14 Tagger.",
     "manifest 为环境权威源；不新增 conda 环境", "models"),
    ("models.video", "视频反推 P0 只用 3B 多图帧：FFmpeg 抽帧 → 多图消息 → 文本 LLM 归并。",
     "Video reverse P0 uses 3B multi-frame: FFmpeg sampling → multi-image message → text LLM merge.",
     "8 帧 / 1 FPS / max_pixels=401408 / max_new_tokens=512", "models"),
    ("models.not_vision", "qwen2.5:7b / llama3.1:8b 是纯文本 LLM，只出现在文本加工/翻译/归并选择器。",
     "qwen2.5:7b / llama3.1:8b are text-only LLMs; they appear only in text/translation/merge pickers.",
     "不能出现在 ② 的视觉反推模型列表", "models"),

    # 3 参数手册
    ("params.layers", "六层参数族：connection / startup / request / model_config / model_specific / quant_load。",
     "Six parameter layers: connection / startup / request / model_config / model_specific / quant_load.",
     "前端存 canonical_key，提交时按后端序列化成实际键名", "params"),
    ("params.max_pixels", "max_pixels / min_pixels 是总像素（宽×高），不是宽或高。",
     "max_pixels / min_pixels are total pixels (width×height), not width or height.",
     "调研 §6.3 高频误配", "params"),
    ("params.startup", "llama.cpp 的 -c / -ngl / --mmproj 是启动参数，写进请求体无效。",
     "llama.cpp -c / -ngl / --mmproj are startup flags; putting them in the request body does nothing.",
     "启动层只读展示，需 Win 侧重启生效", "params"),
    ("params.seed", "seed 只承诺「同后端同版本近似复现」，不承诺跨模型跨后端一致。",
     "seed only promises approximate reproduction on the same backend/version, never across models.",
     "调研 §6.3", "params"),
    ("params.tokens", "max_tokens 已被 OpenAI 弃用但国内厂商与本地后端仍以它为主；两键并存且互斥。",
     "max_tokens is deprecated by OpenAI but still primary for domestic/local backends; both keys coexist and conflict.",
     "max_tokens / max_completion_tokens 互斥", "params"),
    ("params.threshold", "WD14 的 character_threshold 通常要高于 general_threshold。",
     "For WD14, character_threshold is usually set higher than general_threshold.",
     "调研 §6.3", "params"),

    # 4 场景配方
    ("recipes.anime", "动漫打标：WD14 Tagger + 动漫微调模板 anime_sdxl_tag，关注评分链与标签密度。",
     "Anime tagging: WD14 Tagger + anime_sdxl_tag template; mind score chain and tag density.",
     "选什么 + 建议参数 + 为什么", "recipes"),
    ("recipes.sd_flux", "SD 标签串 → Flux 自然语言：括号权重语法对 Flux 只是字面文本，改用 strict_template 清洗。",
     "SD tag string → Flux natural language: bracket weights are literal text for Flux; use strict_template cleanup.",
     "跨族括号自动清洗", "recipes"),
    ("recipes.video", "视频反推 → Wan T2V / Wan I2V / Hailuo 方括号运镜 / Seedance @引用，四路分模板渲染。",
     "Video reverse → Wan T2V / Wan I2V / Hailuo bracket camera / Seedance @refs, rendered by four templates.",
     "I2V 丢弃外观与场景字段", "recipes"),
    ("recipes.translate", "英文→中文：无云翻译 Key 时用本地 Ollama 走 LLM 翻译兜底，结果同样进 generations。",
     "EN→ZH: with no cloud translation key, local Ollama does LLM fallback; results also go to generations.",
     "决策 2：取消 LibreTranslate 默认", "recipes"),

    # 5 Provider 与服务管理
    ("providers.six", "连通性六层测试：401/403/429/超时/TLS 证书/代理不可达，全部结构化回报。",
     "Six-layer connectivity test: 401/403/429/timeout/TLS/proxy unreachable, all structured.",
     "网络异常必须覆盖", "providers"),
    ("providers.keyvault", "API Key 由 KeyVault 本机加密落库，启动自动加载；日志/事件/SSE/异常里不出现明文。",
     "API keys are encrypted at rest by KeyVault and auto-loaded at startup; never appear in logs/events/SSE/errors.",
     "决策 3", "providers"),
    ("providers.modes", "本地服务有手动/系统接管双模式；WSL 内无法管理 Windows 进程，启动层只读。",
     "Local services have manual/managed modes; WSL cannot manage Windows processes, startup layer is read-only.",
     "WP18 硬边界", "providers"),
    ("providers.wsl", "v22 起「重新检测」同时探测 Win11 侧 HTTP 端点与 WSL Ubuntu 本机二进制安装态。",
     "Since v22, re-detect probes both Win11 HTTP endpoints and WSL Ubuntu local binary installs.",
     "managed 模式可受控启停 WSL 自身进程", "providers"),

    # 6 8GB 显存须知
    ("vram.linear", "max_pixels / num_beams / max_new_tokens / --parallel / cache_model / keep_alive 线性影响显存。",
     "max_pixels / num_beams / max_new_tokens / --parallel / cache_model / keep_alive affect VRAM linearly.",
     "设置页标橙色提示", "vram"),
    ("vram.oom", "OOM 前兆：视觉 token 暴涨、帧数超 8、分辨率调高；降级顺序 7B → 3B → 集成 AWQ。",
     "OOM precursors: visual token surge, >8 frames, higher resolution; degrade 7B → 3B → integrated AWQ.",
     "1/4/8/16 帧阶梯给出估算边界，真机以 WP15 压测为准", "vram"),
    ("vram.offload", "CPU offload 只解决能否启动，不保证交互延迟；与高帧数/高分辨率/多并发互斥。",
     "CPU offload only makes startup possible, not interactive latency; conflicts with high frames/resolution/concurrency.",
     "offload 互斥提示", "vram"),
    ("vram.max_pixels", "Qwen-VL 图像 token ≈ (W/28)×(H/28)；max_pixels 从默认 16384 token 收到约 1280 token。",
     "Qwen-VL image tokens ≈ (W/28)×(H/28); max_pixels shrinks the default 16384 tokens to about 1280.",
     "8GB 安全阀依据", "vram"),

    # 7 FAQ
    ("faq.401", "401 检查 KeyVault 里的 Key 与 Provider 是否启用；429 需退避重试。",
     "For 401 check the KeyVault key and provider enablement; 429 needs backoff retries.",
     "Provider 六层测试可复现", "faq"),
    ("faq.task_expired", "异步 task_id / 结果 URL 24h 过期；不重复创建任务，轮询间隔 15s。",
     "Async task_id / result URLs expire after 24h; never create duplicate tasks, poll every 15s.",
     "WP12 验收", "faq"),
    ("faq.url_expired", "url_only 策略下到期标 expired；条目详情仍显示关联与版本，可一键立即转存。",
     "Under url_only, expiry is marked expired; item detail still shows relations and versions, with one-click transfer.",
     "WP22 倒计时/过期/立即转存", "faq"),
    ("faq.decode", "视频解码失败先看 ffmpeg / ffprobe 是否安装与路径白名单；结构化错误不吞异常。",
     "For video decode failure check ffmpeg/ffprobe install and path allowlist; failures are structured.",
     "FFMPEG_MISSING / DECODE_FAILED / VIDEO_NOT_FOUND", "faq"),
    ("faq.refresh", "页面刷新后任务按 DB 状态恢复；切页不重置、刷新按持久化恢复。",
     "Refresh restores tasks from DB state; tab switching does not reset, refresh restores persistently.",
     "display-directive=show 保状态", "faq"),

    # 8 术语表
    ("glossary.four", "四层数据模型：raw（反推原文）→ normalized（结构化字段）→ rendered（模板渲染）→ user_edits（用户手改）。",
     "Four layers: raw (reverse output) → normalized (fields) → rendered (template) → user_edits (manual edit).",
     "WP8 / WP19", "glossary"),
    ("glossary.versions", "模板版本、参数 schema 版本、资产引用计数都写进快照，保证旧任务可复现。",
     "Template version, param schema version, asset ref counts all go into snapshots for reproducibility.",
     "版本快照", "glossary"),
    ("glossary.storage", "生成结果存储四态：always_local / url_only / url_then_local / auto；到期标 expired。",
     "Four storage states: always_local / url_only / url_then_local / auto; expiry is marked expired.",
     "WP22 storage_policy", "glossary"),
    ("glossary.item_detail", "条目详情含来源选择器、版本历史、资产画廊与生成任务；切页不重置、刷新按持久化恢复。",
     "Item detail has a source selector, version history, asset gallery and generations; tabs keep state and refresh restores.",
     "WP11 / WP13 条目详情闭环", "glossary"),
    ("glossary.asset", "资产分 local 与 remote_url 两类，角色有 source/frame/generated/translated；引用计数以 item_assets 为准。",
     "Assets are local or remote_url; roles are source/frame/generated/translated; ref counts come from item_assets.",
     "WP13 资产与引用计数", "glossary"),

    # I4 新增事实条目
    ("quickstart.source_selector", "来源选择器可选 raw / normalized / rendered / user_edits 四层，再复制、翻译或 LLM 加工。",
     "The source selector offers raw / normalized / rendered / user_edits layers, then copy, translate or LLM processing.",
     "WP11 来源选择器", "quickstart"),
    ("vram.frames", "视频反推 8 帧上限、1 FPS、max_pixels=401408、max_new_tokens=512 是 8GB 安全阀。",
     "Video reverse caps 8 frames, 1 FPS, max_pixels=401408 and max_new_tokens=512 for the 8GB safety valve.",
     "1/4/8/16 帧阶梯估算", "vram"),
    ("faq.async_poll", "异步任务轮询间隔 15s；同参数未终态任务不会重复提交，task_id 过期后标 expired。",
     "Async polling runs every 15s; unfinished tasks with the same params are never resubmitted; expired task_id is marked expired.",
     "WP12 不重复提交 / 15s 间隔", "faq"),
    ("faq.transfer", "url_only 到期后仍保留条目关联与版本，点「立即转存」可把结果链接换成 本地资产。",
     "After url_only expiry, item relations and versions remain; click Transfer now to turn the result URL into a 本地资产.",
     "WP22 倒计时/过期/立即转存", "faq"),
    ("providers.presets", "参数预设可另存→编辑→应用→快照还原；内置预设只读，改之前先另存。",
     "Param presets support save-as → edit → apply → snapshot restore; builtins are read-only, save-as first.",
     "WP22 预设编辑器", "providers"),
    ("providers.comfy", "万相/即梦走 async_task 适配器（X-DashScope-Async: enable），ComfyUI 走 /prompt 与 /history。",
     "Wan/Jimeng use the async_task adapter (X-DashScope-Async: enable); ComfyUI uses /prompt and /history.",
     "WP12 两类异步适配器", "providers"),
    ("style.four_ways", "同一视频反推可四路渲染 Wan T2V / Wan I2V / Hailuo 方括号运镜 / Seedance @引用。",
     "One video reverse result renders four ways: Wan T2V / Wan I2V / Hailuo bracket camera / Seedance @refs.",
     "WP20 四路渲染", "style_handbook"),
    ("mirrors.storage", "生成结果链接 24h 有效且写入 generations；事件与快照里的 URL 都已脱敏。",
     "Generation result links live 24h and are written to generations; URLs in events and snapshots are redacted.",
     "WP12 / WP22 URL 脱敏", "mirrors"),
    ("models.isolation", "隔离实验只做契约、注入桩与估算：真机压测/回归输出未回填前，报告一律标 draft，不伪装成实测。",
     "Isolation lab ships contracts, injected stubs and estimates only; until real stress tests and regression outputs are backfilled, reports stay draft.",
     "WP14–WP16 实话原则", "models"),
    ("faq.degrade", "视觉模型失败按 7B → 3B → 集成 AWQ 降级；链尾不再降级，需人工介入。",
     "Vision failures degrade 7B → 3B → integrated AWQ; the chain ends there and needs manual attention.",
     "WP15 降级链", "faq"),
    ("glossary.isolation", "隔离候选默认 isolated；只有 §1.5 全部门槛满足、且 Ollama/llama.cpp 明确不支持并证明质量收益才提升默认。",
     "Isolation candidates default to isolated; promotion needs all §1.5 gates plus proven Ollama/llama.cpp unsupported status and regression quality gain.",
     "WP16 决策门槛", "glossary"),
    ("models.four_sources", "② 分四类来源：集成本地（5 份 manifest）、本地 Ollama、本地 llama.cpp、云端 OpenAI 兼容；能力过滤保证纯文本模型不进视觉反推列表。",
     "Step ② has four sources: integrated local (5 manifests), local Ollama, local llama.cpp, and cloud OpenAI-compatible. Ability filtering keeps text-only models out of the vision list.",
     "design-v2 §5.1 / v25", "models"),
    ("params.source_serialization", "③ 存规范化键，提交时按来源序列化：Ollama num_predict、llama.cpp max_tokens、云端 max_completion_tokens；可预览提交契约与手写扩展字段。",
     "Step ③ stores canonical keys serialized per source: Ollama num_predict, llama.cpp max_tokens, cloud max_completion_tokens; preview the submission contract and add custom extension fields.",
     "design-v2 §5.4 / v25", "params"),
    ("faq.api_vision", "图像/视频反推可走云端或本地模型服务 API：FFmpeg 抽帧后按帧顺序组成多图消息；不走本地队列调度器，结果写回 generations 与版本快照。",
     "Image/video captioning can use cloud or local model-service APIs: frames extracted by FFmpeg become ordered multi-image messages; no local queue scheduler, results flow back to generations and version snapshots.",
     "v25 云端/本地 API 反推", "faq"),
    ("providers.apply", "「应用于工作台」把已探测服务/模型注册成 Provider：视觉模型随后出现在 ② 的模型来源里，纯文本模型注册为 llm Provider 只用于文本加工/翻译/归并；重复应用会复用已有 Provider，撤销只删本功能创建的那条。",
     "'Apply to workbench' registers a detected service/model as a Provider: vision models then appear in step ②'s source list, text-only models become llm Providers for text processing/translation/merging only; re-applying reuses the existing Provider and unapply only removes entries created here.",
     "design-v2 §4.3 / v26", "providers"),
    ("faq.source_model_id", "来源清单只认精确 model_id：留空 model_id 的 Provider 不会被当成某模型已注册；请求体的 model 一律以 ② 所选为准，不被 Provider 配置里的别名改写。",
     "Source lists require an exact model_id: a Provider with an empty model_id never counts as registered; the request body model always follows step ②'s selection rather than an alias in the Provider config.",
     "v26 来源与 Provider 一致性", "faq"),
    ("services.runtime_probe", "「重新检测」只查当前运行环境的 PATH：服务端在 Linux（含 WSL Ubuntu）就探 Linux，在 Windows 就探 Windows。把 ollama / llama-server 可执行文件目录加入系统 PATH 后重启本服务即可；装了但服务没起时，上卡片仍显示 installed，端口起来后自动升为 ok。",
     "'Re-detect' checks only the current runtime's PATH: Linux (incl. WSL Ubuntu) when the server runs on Linux, Windows when it runs on Windows. Add the ollama / llama-server directory to PATH and restart the service. Installed-but-not-running services still appear as installed in the upper card and become ok once the port listens.",
     "v27 当前运行环境检测", "providers"),
    ("faq.source_counts", "② 下拉里的数字就是该来源可用条目数：integrated 来自 5 份 manifest 的 input_mode；ollama / llama_cpp 来自 model_capabilities 能力缓存（/api/show、/props 探测）；cloud 来自已启用且声明视觉能力的 Provider。纯文本模型被硬过滤，只用于文本 LLM 加工/归并。",
     "The number next to each source in step ② is its available item count: integrated comes from the 5 manifests' input_mode; ollama / llama_cpp from the model_capabilities cache (/api/show, /props probes); cloud from enabled Providers declaring vision capability. Text-only models are hard-filtered and only used for LLM processing/merging.",
     "v27 ② 计数来源", "faq"),
    ("faq.video_segment_merge", "视频反推先由 FFmpeg 抽帧组成多图消息；长视频可勾选「分段局部描述 + 文本 LLM 归并」，按时间段各生成一条局部描述，再交给文本 LLM（Ollama / llama.cpp / 云 LLM）归并为一段。无 LLM 时降级拼接并标 degraded。视频面板只放行声明 video_frames 的 worker；Ollama 无原生视频输入，llama.cpp 需配套 mmproj。",
     "Video captioning starts with FFmpeg frames as a multi-image message; long videos can enable segmented local descriptions plus text-LLM merging: each time window produces one local description, then a text LLM (Ollama / llama.cpp / cloud) merges them. Without an LLM it degrades to concatenation marked as degraded. The video panel only admits workers declaring video_frames; Ollama has no native video input and llama.cpp needs a matching mmproj.",
     "v27 视频分段归并", "faq"),

    ("faq.service_models", "点「模型列表」报服务未响应，通常不是模块缺失：服务端需要能连上 Ollama 的 /api/tags 或 llama-server 的 /v1/models。装了但没启动时上卡片显示 installed，可在「本机安装检测」受控启动；非标路径/端口在 设置 → 本机服务探测 里补。",
     "If 'Model list' reports the service unavailable, a missing Python module is usually not the cause: the server must reach Ollama /api/tags or llama-server /v1/models. Installed-but-not-running services show as installed in the upper card and can be started under local install detection; add non-standard paths/ports in Settings → local service detection.",
     "v28 模型列表排障", "faq"),
    ("faq.persistence", "设置、队列、主题、模板、预设、Provider（含加密 Key）、生成结果与版本快照都持久化在服务端数据库；工作台 ②/③/④ 与视频抽帧参数作为表单草稿持久化在 settings.ui.drafts，刷新或重启后可恢复，草稿不含任何密钥或图片文件。",
     "Settings, queues, themes, templates, presets, Providers (incl. encrypted keys), generations and version snapshots persist in the server database. Step ②/③/④ selections and frame-extraction parameters are persisted as UI drafts in settings.ui.drafts and restored after refresh/restart; drafts never contain keys or image files.",
     "v28 持久化口径", "faq"),
    ("video.extract_strategies", "三种抽帧策略都由 ffmpeg 滤镜真实执行：固定 FPS 用 fps= 按时间等间隔重采样；关键帧用 select='eq(pict_type,I)' 读码流 I 帧标记，不做像素比对；场景变化用 select='gt(scene,0.4)' 按相邻帧像素差异分数选帧。非固定 FPS 策略从 showinfo 的 pts_time 还原真实帧时间，解析不到才退化为均匀估算并给 warning；选不出任何帧会明确报错而不是静默成功。",
     "All three extraction strategies run real FFmpeg filters: fixed FPS resamples uniformly with fps=; keyframes uses select='eq(pict_type,I)' on bitstream I-frame flags without pixel comparison; scene change uses select='gt(scene,0.4)' on adjacent-frame pixel-difference scores. Non-uniform strategies recover real frame times from showinfo pts_time, falling back to a uniform estimate with a warning only when parsing fails; selecting zero frames is an explicit error, never a silent success.",
     "v28 抽帧策略原理", "faq"),

    ("faq.workbench_tab_draft", "① 的「图片反推 / 视频反推」标签、② 的来源与模型、③ 的参数、④ 的队列，以及视频抽帧/分段参数都会写进 settings.ui.drafts 并持久化；刷新或重启后自动恢复，恢复时会先校验模型、队列与 LLM Provider 是否仍存在。可在 设置 → 界面与策略 关闭「记住表单草稿」。草稿不含密钥、图片或视频文件；切换页面再切回仍由 KeepAlive 保持状态。",
     "Step ①'s image/video tab, step ②'s source and model, ③'s parameters, ④'s queue, and the frame-extraction/segment settings are persisted in settings.ui.drafts and restored after refresh or restart, after validating that the model, queue and LLM Provider still exist. Disable 'Remember form drafts' in Settings → UI and policies. Drafts never contain keys, images or video files; switching pages away and back is still preserved by KeepAlive.",
     "v30 工作台草稿与标签记忆", "faq"),
    ("faq.dropdown_linkage", "② 两个下拉是联动的：切换来源后模型选项会整体刷新，若当前模型不属于新来源则自动清空，避免下拉里出现错配的旧值；选中模型会重新加载该来源的 schema 与提交契约。若模型下拉内容为空或选不中，先点「刷新来源」或到「服务与下载」确认服务已启动。",
     "The two dropdowns in step ② are linked: changing the source refreshes the model options and clears the selection if the current model no longer belongs to the new source, preventing stale mismatched values; selecting a model reloads that source's schema and submit contract. If the model list is empty or cannot be selected, click 'Refresh sources' or verify the service is running under Services & Downloads.",
     "v30 ② 来源与模型联动", "faq"),

    ("faq.catalog_probe_criterion", "「服务与下载 → 重新检测」现在会枚举 /api/tags 或 /v1/models 里的全部模型，逐个用 /api/show（POST）或 /props 探测并写进能力缓存，② 的计数与下拉名随之变化。判定标准是 Capabilities 含 vision 且出现 Projector 才算已挂载视觉通道；只有 completion/tools/insert 的一律按纯文本 LLM 加载，不按模型名里的 vl、vlm 猜测。声明了 vision 却没检出投影器的模型标「视觉待复核」，纯文本模型只用于文本加工/翻译/分段归并。",
     "Services & Downloads → Re-detect now enumerates every model from /api/tags or /v1/models and probes each via /api/show (POST) or /props, writing the capability cache; counts and dropdown names in step ② follow it. A model counts as having a mounted vision channel only when Capabilities includes vision AND a Projector is present; models with only completion/tools/insert are loaded as text-only LLMs, never guessed from vl/vlm in the name. Declared vision without a detected projector is marked 'needs verification'; text-only models are used only for processing, translation and segment merging.",
     "v31 模型能力目录与视觉判定", "faq"),
    ("faq.cloud_caps_edit", "云端 AI API 要用视频抽帧反推，需在「Provider」页点「能力」勾选「多图输入」或「视频描述能力」，再回 ② 点「刷新来源」。只勾「单图视觉」的 Provider 会进入 ② 但不能承载一摞帧，视频反推会返回 MULTI_IMAGE_UNSUPPORTED 并提示回来补能力；本地 Ollama/llama.cpp 的能力由 /api/show、/props 探测决定，不在此处手填。",
     "For cloud AI APIs to accept extracted video frames, open the Provider page, click 'Capabilities' and enable 'Multi-image input' or 'Video description', then click 'Refresh sources' in step ②. A Provider declaring single-image vision only appears in ② but cannot carry a batch of frames; video reverse prompting returns MULTI_IMAGE_UNSUPPORTED with a pointer back here. Local Ollama/llama.cpp capabilities come from /api/show or /props probes, not manual entry.",
     "v31 云端 Provider 能力声明", "faq"),
    ("faq.api_segmented_video", "视频反推走本地 Ollama/llama.cpp/云端 API 时，公共前置都是 FFmpeg 抽帧 → 多帧图像 → 文本，不是把 .mp4 直接喂给服务。每段提示带逐帧编号与 t=…s 时间戳（TimeLens 这类时序定位模型必需）。长视频在视频面板勾「分段局部描述 + 文本 LLM 归并」后点「分段 API 反推 + 归并」：每段独立抽帧推理，再用文本 LLM 归并，避免 8GB 显存一次送太多帧；无可用文本 LLM 时降级拼接并明确标 degraded，无条目时不写版本快照。",
     "On the local Ollama/llama.cpp/cloud API route, the common front end is always FFmpeg frame extraction → multiple images → text; an .mp4 is never fed to the service directly. Each prompt carries per-frame numbering and t=…s timestamps (required by temporal-localization models such as TimeLens). For long videos, enable 'Segment local descriptions + text LLM merge' in the video panel and click 'Segmented API reverse + merge': each segment is extracted and inferred independently, then merged by a text LLM to avoid sending too many frames at once on 8GB VRAM. Without a usable text LLM it falls back to concatenation marked degraded; with no item no version snapshot is written.",
     "v31 API 路线分段反推与逐帧时间戳", "faq"),

    ("faq.llama_server_props_boundary", "llama.cpp 的 /props 是 server 级端点，只证实「当前 llama-server 实际加载的那一个 GGUF 与 --mmproj」。/v1/models 列出的其它模型标「仅列出·未加载 / 待复核」，不套用同一份证据，也不借用 Ollama 同名模型的声明，因此 ② 不会出现没有 mmproj 证据的假 llama_cpp 来源。想让某个 GGUF 成为视觉来源，需用 -m 指向它并带 --mmproj 启动 llama-server，再点「重新检测」。本次未枚举到的模型标「已不在目录」并从 ② 与能力过滤列表移除，但历史 generations / vision_runs 记录保留。",
     "/props on llama.cpp is a server-level endpoint: it only proves the single GGUF and --mmproj currently loaded by llama-server. Other models listed by /v1/models are marked 'listed only / needs verification' and do not inherit that evidence, nor borrow declarations from same-named Ollama models, so step ② never shows a fake llama_cpp source without mmproj evidence. To make a GGUF a vision source, start llama-server with -m pointing to it plus --mmproj, then click Re-detect. Models not enumerated in a refresh are marked 'not in catalog' and removed from ② and capability filters, while historical generations / vision_runs records are kept.",
     "v32 llama.cpp 探测边界与目录增减", "faq"),

    ("faq.video_source_parity", "工作台 ① 视频反推的来源与模型下拉现在与 ② 完全同源：都是 integrated / ollama / llama_cpp / cloud 四类，只是多一层「能否承载视频抽帧的多图消息」过滤（integrated 看 manifest 的 video_frames / video.supported，其余三类看显式 multi_image / vision_video）。选中 integrated 时主提交按钮走本地任务调度器（队列 + manifest），选另外三类则自动走 FFmpeg 抽帧 → 多图消息（逐帧编号与时间戳）→ 视觉模型 API，不再需要额外点「使用 ② 来源反推」按钮。① 与 ② 的选择会双向同步，选择也会随草稿持久化；勾选「分段局部描述 + 文本 LLM 归并」后，两条路线都会按段反推再归并。",
     "In step ① of the workbench, the video reverse-prompt source and model dropdowns are now fully aligned with step ②: the same four kinds (integrated / ollama / llama_cpp / cloud), plus one extra filter for 'can this model carry a multi-image message built from extracted frames' (integrated checks manifest video_frames / video.supported; the other three check explicit multi_image / vision_video). Selecting integrated routes the main submit button to the local task scheduler (queue + manifest); the other three automatically route to FFmpeg extraction → multi-image message (per-frame numbering and timestamps) → vision model API, with no separate 'use step ② source' button needed. Selections in ① and ② sync both ways and are saved with the draft; enabling 'segment local descriptions + text LLM merge' applies to both routes.",
     "v33 视频反推四类来源与自动路由", "faq"),

    ("params.video_final_description", "① 视频反推可勾选「生成最终视频描述（文本 LLM）」：多帧视觉模型先输出按时间戳的帧级/分段描述，再由文本 LLM 整理成一段连贯的最终视频描述。LLM 从已启用的 Provider 中挑选（本地 Ollama、llama.cpp 服务或云端 LLM），支持自定义指令；结果写 generations 并自动关联回条目、参与版本快照，所以条目详情能看到「多帧描述 → 最终描述」的版本链。integrated 调度器任务在完成后自动执行，云端/本地 API 路线随提交自动执行；也可点「生成最终描述」对已有结果单独生成或重试。分段归并已用 LLM 时再勾选本项会做第二次加工，请按需使用；没有可用 LLM 时返回原文并明确标 degraded，不伪装成模型生成。",
     "In step ① of video reverse prompting you can enable 'Generate final video description (text LLM)': the multi-frame vision model first emits timestamped frame-level or per-segment descriptions, then a text LLM turns them into one coherent final video description. The LLM is chosen from enabled providers (local Ollama, a llama.cpp service, or a cloud LLM) and supports a custom instruction; the result is written to generations, linked back to the item and included in the version snapshot, so item details show the 'frame text -> final description' version chain. Integrated scheduler tasks run it automatically after completion, and cloud/local API routes run it with the submission; the 'Generate final description' button can also run or retry it on an existing result. If segmented merging already used an LLM, enabling this adds a second LLM pass, so use it deliberately. With no usable LLM the original text is returned and explicitly marked degraded, never presented as model output.",
     "最终视频描述（文本 LLM）链路", "params"),

    ("params.frame_selection_strategies", "① 的抽帧策略有 5 种并保留旧口径：fixed_fps 按时间轴等间隔重采样；keyframes 读码流 I 帧标记（不解码比对画面）；scene_change 用 FFmpeg scene 滤镜的相邻帧像素差异分数；scene_content 用 PySceneDetect 的 AdaptiveDetector（HSV 三通道差 + 前后窗口滚动比值，抗快速摇镜）并叠加 ThresholdDetector 补淡入淡出；scene_transnet 用 TransNetV2 ONNX 的 100 帧 27×48 缩略图窗口输出逐帧镜头边界概率，能处理渐变转场。前三种无需额外依赖，后两种分别需要 scenedetect + opencv 与 onnxruntime；缺依赖会给 DETECTOR_UNAVAILABLE 并提示换策略，不静默当成功。镜头边界检测不等于为反推模型选帧：检测器只给候选时间戳，最终送进模型的帧由首/中/尾 + 去重 + 跳过转场规则决定。",
     "Step ① offers five frame strategies, with the original three preserved: fixed_fps resamples at equal intervals; keyframes reads stream-level I-frame flags (no pixel comparison); scene_change uses FFmpeg's scene filter adjacent-frame pixel-difference score; scene_content uses PySceneDetect AdaptiveDetector (HSV channel differences plus a rolling window ratio, robust to fast camera motion) together with ThresholdDetector for fades; scene_transnet uses a TransNetV2 ONNX 100-frame window of 27x48 thumbnails to emit per-frame shot-boundary probabilities, handling gradual transitions. The last two need scenedetect + opencv and onnxruntime respectively; missing dependencies yield DETECTOR_UNAVAILABLE with a suggestion to switch strategies, never a silent pass. Shot-boundary detection is not the same as selecting frames for a reverse-prompt model: detectors only supply candidate timestamps, and the frames actually sent are decided by head/middle/tail coverage, deduplication and transition skipping.",
     "5 种抽帧策略与检测器依赖", "params"),

    ("vram.max_frames_choices", "最大帧数是用户在 ① 里选的最终上限，档位为 8/10/12/14/16/18，默认 8。候选帧数不超过该档位时全部保留；超过时按首帧(+50ms)、中间帧(按间隔)、尾帧(-100ms)、最小间隔 150ms 覆盖，并用 32×18 灰度平均绝对差小于 2.0 去重重帧，渐变转场范围内的帧整段跳过，最后选到该档位数量。程序不与模型 manifest 或来源能力上限取 min，也不静默降档。档位调高后若推理发生显存不足或 CPU offload，请自行调低最大帧数；显存阶梯与 offload 提示只作展示，不阻断提交。ORT 执行提供器可选 CPU EP（串行默认）或 GPU EP，CUDA 不可用时给 ORT_EP_FALLBACK 警告并自动回退 CPU。",
     "Maximum frames is the user's final cap chosen in step ①, with choices 8/10/12/14/16/18 (default 8). If the candidate count does not exceed the cap, all candidates are kept; otherwise frames are chosen with head (+50ms), middle (by interval), tail (-100ms) coverage, a 150ms minimum gap, deduplication by 32x18 grayscale mean absolute difference below 2.0, and whole transition ranges skipped, finally reaching the cap. The program does not clamp against manifest or source capability limits and never silently downgrades. If a higher choice causes VRAM exhaustion or CPU offload during inference, lower the cap yourself; the VRAM ladder and offload warnings are informational and never block submission. The ORT execution provider can be CPU EP (serial default) or GPU EP; when CUDA is unavailable an ORT_EP_FALLBACK warning is emitted and CPU is used automatically.",
     "最大帧数档位、选择规则与 ORT EP", "vram"),

    ("mirrors.transnet_v2", "scene_transnet 策略的 TransNetV2 ONNX 权重约 30MB，需先运行 python scripts/download_video_models.py --model transnet_v2 按需下载，可配 --mirror 选择国内镜像；下载后会被规范命名为 data/hub/video_models/transnet_v2/transnet_v2.onnx。服务运行时只查本地文件，不会在线下载；缺权重返回 ORT_WEIGHTS_MISSING 并给出下载命令，可改用其它抽帧策略。镜像逐次传给 huggingface_hub 的 endpoint= 参数，不修改 HF_ENDPOINT、不重启服务。帧选择质量 A/B（同一视频 × 5 策略 × 档位 → 同一 VLM → 信息覆盖 / 冗余 / 时序遗漏打分）已纳入 WP15 回归集，作为隔离报告由 draft 升 measured 的证据之一。",
     "The TransNetV2 ONNX weight for scene_transnet is about 30MB and must be downloaded on demand first with python scripts/download_video_models.py --model transnet_v2 (optional --mirror for a domestic mirror); after download it is normalized to data/hub/video_models/transnet_v2/transnet_v2.onnx. At runtime the service only checks local files and never downloads online; a missing weight returns ORT_WEIGHTS_MISSING with the download command, and other strategies remain available. Mirrors are passed per call to huggingface_hub's endpoint= argument without changing HF_ENDPOINT or restarting the service. Frame-selection quality A/B (same video x 5 strategies x frame caps -> same VLM -> information coverage / redundancy / temporal-omission scoring) is now part of the WP15 regression set and serves as one piece of evidence for promoting the isolation report from draft to measured.",
     "TransNetV2 权重按需下载与 A/B 回归轴", "mirrors"),

    # 9 目标风格手册
    ("style.six", "6 个 grammar_family：tag_sd / nl_sd3_flux / struct_qwen / param_mj / nl_plain / shot_motion。",
     "Six grammar families: tag_sd / nl_sd3_flux / struct_qwen / param_mj / nl_plain / shot_motion.",
     "29 个模板 ID 注册", "style_handbook"),
    ("style.brackets", "SD 的 (word:1.2) / BREAK 送进 Flux/SD3 会被剥离或忽略，建议先转自然语言。",
     "SD (word:1.2) / BREAK sent to Flux/SD3 are stripped or ignored; convert to natural language first.",
     "调研 §6.3", "style_handbook"),
    ("style.negative", "Flux.2 / FLUX 3 没有负向提示词字段，把「不要什么」改写成「要什么」；Z-Image-Turbo 负向无效。",
     "Flux.2 / FLUX 3 have no negative field: rewrite 'what not' as 'what to'; Z-Image-Turbo negatives are ineffective.",
     "negative_mode", "style_handbook"),
    ("style.qwen", "Qwen-Image 正向提示词上限 1300 token、负向 500 字符，超出会截断；画面文字一律加引号。",
     "Qwen-Image caps prompt at 1300 tokens and negative at 500 chars; always quote on-image text.",
     "调研 §6.3 与 §3.5", "style_handbook"),
    ("style.mj", "非 Midjourney 模型里写 --ar / --s / :: 只是字面文本；MJ 参数尾缀由 param_mj 族渲染。",
     "Writing --ar / --s / :: in non-Midjourney models is literal text; param_mj renders MJ parameter suffixes.",
     "weight_syntax", "style_handbook"),
    ("style.references", "引用按族换语法：Wan 用「图n/视频n」、Seedance 用 @Image1/@Video1/@Audio1（最多 12 参考）。",
     "Reference syntax is per family: Wan uses 图n/视频n, Seedance uses @Image1/@Video1/@Audio1 (max 12 refs).",
     "编号按上传顺序而非提示词提及顺序", "style_handbook"),
    ("style.audio", "Wan2.2 等无声模型忽略声音/对白；音画同 pass 族（H3 / Seedance / Wan2.6+ 台词）才输出 audio。",
     "Silent models like Wan2.2 ignore audio/dialogue; only audio-visual families (H3/Seedance/Wan2.6+ dialogue) emit audio.",
     "support_audio 过滤", "style_handbook"),
    ("style.wordbook", "词表直接从官方指南抽取，不自造：Hailuo 15 个方括号命令、Wan2.2 光源/景别/运镜、HunyuanVideo 运镜。",
     "Wordbooks come from official guides, never invented: Hailuo's 15 bracket commands, Wan2.2 lighting/shot/camera, HunyuanVideo motion.",
     "docs/target-style-models.md §2.2", "style_handbook"),

    # 10 镜像与下载
    ("mirrors.probe", "镜像探测失败标 degraded 可换源；自定义镜像校验 https 与非内网，防 SSRF。",
     "Mirror probe failure is marked degraded and switchable; custom mirrors must be https and non-intranet (SSRF-safe).",
     "WP21", "mirrors"),
    ("mirrors.gated", "Gated 模型给申请页与 Token 指引；同步延迟提示换源；支持中断续传与磁盘预估。",
     "Gated models show application/Token guidance; sync delay suggests switching sources; resume and disk estimate supported.",
     "下载中心", "mirrors"),
    ("mirrors.checksum", "ETag/SHA256 校验失败不标可用；结果写入快照的 endpoint 为实际生效的源。",
     "ETag/SHA256 mismatch never marks a file usable; the effective endpoint is written into the snapshot.",
     "下载任务快照", "mirrors"),
]

# 与 param_fields.help_key 关联的字段级条目（避免帮助文案与 schema 漂移）
FIELD_ENTRIES = [
    ("field.max_pixels", "总像素上限（宽×高），对齐 28 的倍数；越小视觉 token 越少。",
     "Total pixel cap (width×height), aligned to 28; smaller means fewer visual tokens.",
     "max_pixels / min_pixels", "params"),
    ("field.max_new_tokens", "生成的最大新 token 数，与显存占用线性相关。",
     "Maximum new tokens; linearly related to VRAM usage.",
     "max_new_tokens", "params"),
    ("field.keep_alive", "模型驻留时长；影响显存常驻，offload 与多并发互斥时需注意。",
     "Model residency duration; affects resident VRAM, mind offload/concurrency conflicts.",
     "keep_alive", "vram"),
    ("field.negative", "负向提示词；部分族（Flux.2 / FLUX 3 / Z-Image-Turbo）不支持或无效。",
     "Negative prompt; unsupported or ineffective on some families (Flux.2 / FLUX 3 / Z-Image-Turbo).",
     "negative_prompt", "style_handbook"),
]


def all_entries() -> list[dict]:
    out = [{"key": k, "zh": z, "en": e, "context": c, "section": s}
           for k, z, e, c, s in _ENTRIES]
    out += [{"key": k, "zh": z, "en": e, "context": c, "section": s}
            for k, z, e, c, s in FIELD_ENTRIES]
    return out


def seed_help(db) -> int:
    n = 0
    for e in all_entries():
        cur = db.execute(
            "INSERT OR IGNORE INTO help_registry(key,zh,en,context,section) "
            "VALUES(?,?,?,?,?)",
            (e["key"], e["zh"], e["en"], e["context"], e["section"]))
        n += cur.rowcount
    return n


def payload(lang: str = "zh") -> dict:
    lang = lang if lang in ("zh", "en") else "zh"
    entries = [{"key": e["key"], "text": e[lang], "context": e["context"],
                "section": e["section"]} for e in all_entries()]
    return {"language": lang,
            "sections": [{"id": i, "title_zh": z, "title_en": e}
                         for i, z, e in SECTIONS],
            "entries": entries, "count": len(entries),
            "field_help_keys": [e[0] for e in FIELD_ENTRIES]}


def field_help_map() -> dict:
    return {e[0]: {"zh": e[1], "en": e[2], "canonical_key": e[3]}
            for e in FIELD_ENTRIES}


def dump_json() -> str:
    return json.dumps(payload(), ensure_ascii=False)
