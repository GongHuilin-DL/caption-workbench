# 反推工作台 · 参数配置调研与动态表单规范

> 配套 `反推工作台-后续演进设计方案-v2.md` §5。目标是把「系统集成本地模型 /
> 本地 Ollama / 本地 llama.cpp / 云端」四类来源的参数配置细节查清，给出可落地的
> 字段元数据规范与帮助提示文案库。仅事实与设计依据，不含代码实现。
>
> 口径：默认值写**上游文档声明值**；「模型自带」表示由 `generation_config.json` /
> Modelfile / GGUF 元数据决定，不在前端硬编码。标 `[需真机验证]` 的项在当前环境
> （transformers 5.20.2 / 4.51.3、用户 Ollama 已装版本、llama.cpp 构建日期未知）下
> 未核实，落表单前应先打一次 `/api/show`、`/props`、`/v1/models` 探测。
> 显存相关数字为估算，需 `nvidia-smi` 实测。

---

## 0. 核心结论

1. **参数只需三层（连接 / 启动 / 请求）+ 模型配置层 + 模型专属层 + 量化加载层。**
   复杂度不在字段多，而在**同一语义多种叫法**：
   `num_predict ≈ max_tokens ≈ max_new_tokens ≈ n_predict`；`num_ctx ≈ -c`；
   `repeat_penalty ≈ repetition_penalty`。应存规范化语义键、按后端序列化成不同键名，
   而不是每后端一套表单。
2. `max_tokens` 已被 OpenAI 标 deprecated 让位 `max_completion_tokens`，但国内厂商与
   Ollama / llama.cpp 仍以它为主，火山方舟明确两者互斥 → **表单需两键并存并做互斥提示**。
3. Ollama 三套接口并存：原生 `/api/chat` 的 `options` 约 20 项、OpenAI 兼容
   `/v1/chat/completions` 约 15 字段、模型管理 API 一套。
4. llama.cpp 的**启动参数与请求参数是两层**，启动参数写进请求体无效。
   用户当前的 `qwen2.5-1.5b-instruct-q4_k_m.gguf` 是纯文本 GGUF、无 mmproj，
   **不能当视觉反推后端**。
5. 8GB 显存下 `max_pixels`、`num_beams`、`max_new_tokens`、`--parallel`、
   `cache_model` 是五个显存敏感项，必须标记后果。

---

## 1. OpenAI Chat Completions 兼容层（云端 + 多数本地服务的公共层）

| 规范化键 | 参数名 | 类型 | 官方默认 | 范围 | 可省略 | 冲突 / 依赖 | 适用 |
|---|---|---|---|---|---|---|---|
| model | model | string | — | — | 否 | 云端为模型 ID / 接入点 ID；本地为 tag | 全部 |
| messages | messages | array | — | — | 否 | 视觉需 content 数组 | 全部 |
| temperature | temperature | number | 1.0 | [0,2] | 是 | 官方建议与 top_p 二选一 | 全部 |
| top_p | top_p | number | 1.0 | (0,1] | 是 | 同上 | 全部 |
| output_limit | max_tokens | int | 模型上限 | ≥1 | 是 | **OpenAI 侧已弃用**；与 max_completion_tokens 互斥 | 云端/Ollama/llama.cpp |
| output_limit | max_completion_tokens | int | — | ≥1 | 是 | 与 max_tokens 互斥；o 系列只认这个 | 云端/Ollama |
| frequency_penalty | frequency_penalty | number | 0 | [-2,2] | 是 | 部分新模型不支持 | 云端 |
| presence_penalty | presence_penalty | number | 0 | [-2,2] | 是 | 同上 | 云端 |
| seed | seed | int | 随机 | 整数 | 是 | 「尽最大努力」复现，不保证一致 | 全部 |
| stop | stop | string/array | null | 通常 ≤4 | 是 | 各厂上限 4/5/16/64 | 全部 |
| stream | stream | bool | false | — | 是 | true 时可配 stream_options | 全部 |
| response_format | response_format | object | {type:text} | text/json_object/json_schema | 是 | json_schema 的 strict 各厂不同 | 云端/Ollama/llama.cpp |
| reasoning_effort | reasoning_effort | string | 模型相关 | none/minimal/low/medium/high | 是 | 与 thinking 对象重叠，后者优先 | 云端/Ollama |
| tools / tool_choice | tools, tool_choice | array/string | — | none/auto/required | 是 | n>1 与 tools 常见冲突 | 云端/Ollama |
| n | n | int | 1 | ≥1 | 是 | 思考模式下常被迫为 1；本地多不支持 | 云端 |
| logprobs / top_logprobs | logprobs, top_logprobs | bool/int | false/— | top_logprobs≤20 | 是 | 思考模型常不支持 | 云端/Ollama |
| user / logit_bias / stream_options | — | — | — | — | 是 | 本地后端多为忽略 | 云端 |

### 1.1 厂商差异（均来自官方文档）

| 厂商 | base_url | 关键差异 |
|---|---|---|
| DeepSeek | `https://api.deepseek.com` | OpenAI / Anthropic 双兼容；`reasoning_effort` 与 `extra_body.thinking` 并存 |
| 阿里云百炼 | `.../compatible-mode/v1` | `presence_penalty` 仅商业版与 qwen1.5+ 开源模型；`n` 仅 qwen-plus 且 tools 时固定 1；seed 支持无符号 64 位 |
| 火山方舟 | `/api/v3` | top_p 默认 **0.7**（非 1.0）；penalty 多模型不支持或固定 0.0；stop 上限按模型 4/5/16/64；`max_completion_tokens` 不可与 `max_tokens` 同设 |
| 智谱 BigModel | `/api/paas/v4` | temperature [0,1]、top_p [0,1]，与 OpenAI 范围不同 |
| 腾讯 | — | 同时给出两键，优先 `max_completion_tokens` |
| Kimi / 硅基流动 / ModelScope | — | `[需真机验证]` 逐字段差异 |

其他可用 base_url 预设（火山引擎域名白名单文档）：MiniMax、百度千帆、腾讯云
TokenHub、阶跃星辰、百川、讯飞星火、小米 MiMo、360 智脑、魔搭 ModelScope、
模力方舟、无问芯穹、PPIO、华为云 MaaS、天翼云、优刻得、白山智算。

---

## 2. Ollama：三套接口、两层参数

**连通口径**：WSL→Win11 优先 `localhost`（NAT 下 `wslrelay.exe` 转发）+ 镜像网络，
避免为暴露端口改 `OLLAMA_HOST=0.0.0.0`（会把未鉴权 API 暴露到局域网）。

### 2.1 OpenAI 兼容层 `/v1/chat/completions`

官方列出：`model`、`messages`、`stream`、`stream_options`、`max_tokens`、`seed`、
`stop`、`temperature`、`top_p`、`frequency_penalty`、`presence_penalty`、
`max_completion_tokens`（正数时优先于 `max_tokens`）、`response_format`、`tools`、
`reasoning_effort`、`reasoning`、`logprobs`、`top_logprobs`。

**未出现**（应标「该后端不支持」而不是静默丢弃）：`n`、`logit_bias`、`user`、
`service_tier`、`tool_choice` 的 `required` 变体。

### 2.2 原生 `/api/chat`、`/api/generate`

| 参数 | 位置 | 默认 | 说明 |
|---|---|---|---|
| model / messages / prompt | 顶层 | — | 必填；messages 项可带 images |
| stream | 顶层 | true | NDJSON 流 |
| format | 顶层 | — | json 或 JSON Schema |
| keep_alive | 顶层 | 5m | 0=立即卸载，-1=常驻；**与显存强相关** |
| think | 顶层 | 模型默认 | 见 `/api/show`；数字不被接受 |
| tools | 顶层 | — | 函数工具 |
| images | message 内 | — | 裸 base64 数组（不含 data URI 前缀） |
| num_predict | options | 128 | -1 无限，-2 填满上下文；对应 max_tokens |
| num_ctx | options | 2048 | 每请求生效、不持久 |
| num_batch | options | 512 | 提示词批处理 |
| num_gpu | options | 平台相关 | 卸载层数；8GB 敏感 |
| num_thread | options | 运行时 CPU 数 | CPU 线程 |
| temperature | options | 0.8 | — |
| top_k / top_p / min_p | options | 40 / 0.9 / 0.0 | min_p 为新版本加入 `[需真机验证]` |
| repeat_penalty | options | 1.1 | llama.cpp 同名参数默认 1.0，**不一致** |
| repeat_last_n | options | 64 | -1=num_ctx |
| seed | options | 0 | — |
| stop | options | — | string/array |
| mirostat / mirostat_eta / mirostat_tau | options | 0 / 0.1 / 5.0 | mirostat 0–2；与 top_k/top_p 思路不同 |
| tfs_z / typical_p | options | 1.0 | 进阶截断 |
| num_keep | options | — | 保留 token |

`num_predict` 默认 128、`num_ctx` 默认 2048 等属上游历史口径；当前版本具体默认
建议用 `/api/show` 的 `parameters` 字段核对（`[需真机验证]`）。

### 2.3 模型管理 API（`/services` 页的数据源）

| API | 方法 | 用途 |
|---|---|---|
| `/api/tags` | GET | 本地模型列表（含 size、digest）→ ② 的数据源 |
| `/api/show` | POST | 模型详情、参数、模板、能力 → 决定「思考/工具/视觉」开关 |
| `/api/ps` | GET | 已加载模型与显存占用 → 显示「已驻留/可卸载」 |
| `/api/pull`、`/api/create`、`/api/copy`、`/api/delete` | POST | 模型管理（仅 managed 模式） |
| `/api/embed` | POST | 向量（与反推无关，按需隐藏） |
| `/api/version` | GET | 版本，能力探测前置 |

环境变量（Win 侧「编辑账户环境变量」改、重启 Ollama 生效）：`OLLAMA_HOST`
（默认 127.0.0.1:11434）、`OLLAMA_ORIGINS`、`OLLAMA_KEEP_ALIVE`、`OLLAMA_NUM_PARALLEL`、
`OLLAMA_MAX_LOADED_MODELS`、`OLLAMA_MODELS`、`OLLAMA_FLASH_ATTENTION`、`OLLAMA_DEBUG`。
后四项当前版本是否存在 `[需真机验证]`。Modelfile 的 `PARAMETER num_ctx` 是**持久化**
上下文设置，区别于每请求 `options.num_ctx`。

### 2.4 视觉输入差异

- 原生：`messages[].images` 为**裸 base64** 字符串数组；
- OpenAI 兼容：`content` 数组项 `{"type":"image_url","image_url":{"url":"data:image/jpeg;base64,..."}}`；
- 帮助文案要点：带 `data:image/...` 前缀喂给原生 `images` 会失败（社区高频踩坑，
  官方文档未在兼容层页明说，`[需真机验证]`）。

---

## 3. llama.cpp / llama-server：启动层与请求层

### 3.1 启动参数（改了要重启服务，WSL 侧只读展示）

| 参数 | 默认 | 说明 | 8GB 建议 |
|---|---|---|---|
| `-m, --model` | — | GGUF 路径 | 必填 |
| `-hf` | — | HF 仓库:文件，自动下载 | 可自动带 mmproj |
| `--mmproj` | — | 多模态投射文件 | **视觉必需** |
| `--no-mmproj` | — | 禁用多模态 | — |
| `--no-mmproj-offload` | 默认卸载到 GPU | 关闭投射层 GPU 卸载 | 显存紧时可开 |
| `-c, --ctx-size` | 0（用模型原生） | 上下文 token | 视觉建议 4096–8192 |
| `-ngl, --n-gpu-layers` | 0（部分构建 auto） | GPU 层数 | 可试 20–99，需实测 |
| `-b / -ub` | 2048 / 512 | 物理/微批 | 显存不足可降 |
| `--cache-type-k / -v` | f16 | KV 缓存量化 | q8_0 省显存 |
| `-t, --threads` | 自动 | CPU 线程 | 13620H 可留 2 核给系统 |
| `-np, --parallel` | 1 | 并行槽位 | 显存按 ctx×np 增长 |
| `--flash-attn` | 关 | Flash Attention | 省显存、需构建支持 |
| `--jinja` | 关 | 用 GGUF 内 Jinja 模板 | 聊天模板异常时开 |
| `--host / --port` | 127.0.0.1 / 8080 | 监听 | WSL 访问需 0.0.0.0 或镜像网络 |
| `--api-key` | — | 鉴权 | 暴露到 LAN 时建议设 |
| `--image-min-tokens / --image-max-tokens` | — | 视觉 token 上下限 | 质量/显存权衡 |
| `--video-fps / --mtmd-batch-max-tokens` | — | 视频帧率与批上限 | 视频反推才用 |

支持 `LLAMA_ARG_*` 环境变量形式（如 `LLAMA_ARG_CTX_SIZE`、`LLAMA_ARG_N_GPU_LAYERS`）。

### 3.2 请求参数（`/v1/chat/completions`、`/completion`）

`temperature`(0.8)、`top_p`(0.95)、`top_k`(40)、`min_p`(0.05)、`repeat_penalty`(1.0)、
`repeat_last_n`(64)、`presence_penalty`(0)、`frequency_penalty`(0)、`seed`(-1)、
`n_predict`/`max_tokens`(-1)、`stop`、`grammar`(GBNF)、`logit_bias`、`typical_p`、
`mirostat`(0/1/2)、`dynatemp_range`、`xtc_threshold`/`xtc_probability`、
`dry_multiplier`、`cache_prompt`、`n_keep`、`response_format`。
默认值来自社区速查表的某个修订版口径，用户构建可能不同（`[需真机验证]`）。

### 3.3 能力探测

`/health`（存活）、`/v1/models`（模型列表与能力）、`/props`（**当前构建与默认参数**，
判断 min_p / grammar / 多模态是否支持的最可靠方式）、`/completion`（原生补全）。
建议在 ② 选中模型后自动拉一次 `/props`。

### 3.4 对用户现有资产的判定

`qwen2.5-1.5b-instruct-q4_k_m.gguf` 是纯文本指令模型；目录下若没有
`mmproj-*.gguf`，**不能接图片**。工作台 ① 固定选图片，因此它只能进
「文本润色/翻译/归并」链路，不能进 ② 的视觉反推列表。这是当前环境最重要的能力边界。

---

## 4. Transformers 与 5 个集成模型（系统集成本地来源）

### 4.1 generate / generation_config 通用项

| 参数 | 默认 | 范围 | 备注 |
|---|---|---|---|
| max_new_tokens | 无（历史 20） | ≥1 | **必须显式设**，否则输出被截断 |
| do_sample | false | — | false=贪心；true 才启用 temperature/top_p |
| temperature | 1.0 | ≥0 | 仅 do_sample=True 生效 |
| top_k | 50 | 0=关 | — |
| top_p | 1.0 | (0,1] | — |
| min_p | — | 0–1 | 典型 0.01–0.2 |
| repetition_penalty | 1.0 | ≥1 | 1.0=无惩罚 |
| num_beams | 1 | ≥1 | >1 启用束搜索；显存×beam |
| use_cache | true | — | 关掉显著变慢 |
| stop_strings | — | str/list | 需配合 tokenizer |

### 4.2 Qwen2.5-VL / qwen-vl-utils（qwen25-vl-3b-fp16 / awq）

| 参数 | 默认 | 说明 |
|---|---|---|
| min_pixels | 3136（56×56，4 token） | 总像素下限，**非宽/高** |
| max_pixels | 12845056（3584²，16384 token） | 总像素上限；官方 demo 常用 256*28*28 ~ 1280*28*28 |
| fps | 2.0 | 视频采帧率 |
| max_frames / min_frames | 96 / 16 | 视频帧数上下限 |
| resized_height / resized_width | — | 覆盖缩放 |
| VIDEO_MAX_PIXELS | 32000*28*28*0.9 | 环境变量控制视频 token 上限 |
| attn_implementation | — | `flash_attention_2` 省显存加速 |

图像 token ≈ (W/28)×(H/28)。8GB 卡把 max_pixels 收到 `1280*28*28`（1003520 像素）
可把视觉 token 压到约 1/12，是最有价值的显存安全阀。

### 4.3 Florence-2-large

task prompt 是**任务选择器**，不是普通提示词：`<CAPTION>`、`<DETAILED_CAPTION>`、
`<MORE_DETAILED_CAPTION>`、`<OD>`、`<OCR>`、`<OCR_WITH_REGION>`、
`<DENSE_REGION_CAPTION>`、`<CAPTION_TO_PHRASE_GROUNDING>`、
`<REFERRING_EXPRESSION_SEGMENTATION>`、`<REGION_TO_SEGMENTATION>`、
`<OPEN_VOCABULARY_DETECTION>`、`<REGION_TO_CATEGORY>`、`<REGION_TO_DESCRIPTION>`、
`<REGION_TO_OCR>`、`<REGION_PROPOSAL>`。
官方示例 `max_new_tokens=1024, num_beams=3`；部分部署后端要求 `num_beams=1`
（后端限制而非模型限制）。输出须 `processor.post_process_generation()` 解析。

### 4.4 WD14 tagger（ONNX）

| 参数 | 典型默认 | 说明 |
|---|---|---|
| threshold | 0.35 | 通用标签阈值 |
| character_threshold | 0.85 | 角色标签阈值，**常高于 general** |
| exclude_tags | 空 | 逗号分隔排除标签 |
| apply_sigmoid | 部分实现 true | 取决于具体 ONNX 导出实现 `[需真机验证]` |
| batch_size | 1 | ONNX Runtime 批大小（本项目已支持动态批与静态图填充） |
| model | — | 模型文件选择 |
| trigger_word | 空 | 自动追加触发词 |

默认值来自 ComfyUI 节点与社区 CLI（`[社区]` 口径）。

### 4.5 JoyCaption alpha two（NF4）

关键项是**提示词模板（caption_type）× 长度（caption_length）**联动枚举，不是自由提示词：
类型含 Descriptive、Training Prompt、MidJourney、Booru-tag list、Art Critic、
Product Listing、Social Media Post 等；「越长不一定越好」。
参考生成参数 `max_new_tokens=300, do_sample=True, temperature=0.6, top_p=0.9`。
量化：`BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=bfloat16)`；
视觉塔 `out_proj` 不能动态量化（v19 已全量恢复），是 4bit 加载的常见报错点。
社区封装给出 bf16 ≥19GB、nf4 ≥10GB 的显存参考；用户 8GB 能跑通说明走了
offload / 低显存路径，因此 `cache_model` / `offload` 开关必须暴露且默认偏保守。

### 4.6 量化加载可配置项

- bitsandbytes：`load_in_4bit`、`load_in_8bit`、`bnb_4bit_quant_type`(nf4/fp4)、
  `bnb_4bit_use_double_quant`、`bnb_4bit_compute_dtype`、`llm_int8_threshold`；
  显存估算 FP16≈参数量×2B、INT8≈×1B、INT4≈×0.5B；8GB 卡建议 3B-4bit 或 7B-4bit。
- AWQ：`quant_method=awq`、`bits=4`、`group_size=128`、`zero_point`、`version=gemm`；
  加载时 `dtype` 控制非量化权重精度。AutoAWQ 文档提示会把 transformers 降到 4.47.1，
  与 `cw-awq` 的 4.51.3 存在潜在冲突 `[需真机验证]`（但真实环境已跑通，属文档口径滞后）。

---

## 5. 生成类服务参数（反推 → 生成闭环）

| 服务 | 关键参数 | 默认 / 范围 | 备注 |
|---|---|---|---|
| OpenAI `/v1/images/generations` | prompt, model, n, size, quality, response_format, style | n=1 | 与 chat 无关 |
| ComfyUI KSampler | seed, steps, cfg, sampler_name, scheduler, positive, negative, denoise, latent_image | steps=20, cfg=8.0, denoise=1.0 | seed 上限 0xffffffffffffffff；cfg 0–100；**denoise<1 才是图生图** |
| 万相文生视频 | model, input.prompt/negative_prompt/audio_url, parameters.size/duration/fps/seed/prompt_extend/shot_type/watermark | size 写 `1280*720` 而非比例；duration 按模型 2–15 或固定 5；seed [0,2147483647] | 必须 `X-DashScope-Async: enable`；异步轮询、勿重复提交；`shot_type` 仅 `prompt_extend=true` 生效 |
| 即梦文生视频 3.0 | req_key(t2v_v30_jimeng), prompt, seed, frames, aspect_ratio | seed=-1；frames∈[121,241] 且 =24n+1（5s/10s）；aspect_ratio 六选一 | prompt 建议 ≤400 字，≤800 字 |

**提示词语法帮助要点**：SD1.5/SD2.x/SDXL 支持 Compel 注意力语法
`(word)1.25`、`word+`、`word-`、嵌套与 `.blend()`/`.and()`；
**FLUX、Qwen-Image、CogView4 等新模型族不解析这些符号，会把括号当普通文本**。
负向提示词在 SDXL 时代是标配，在 Flux / Qwen-Image / Wan 这类自然语言模型上
通常应留空或改用正向描述。

---

## 6. 字段元数据规范（`param_fields` 表）

```text
canonical_key        规范化语义键（如 output_limit / temperature / max_pixels）
backend_alias_json   {integrated, ollama, llama_cpp, cloud} → 实际键名
layer                connection | startup | request | model_config | model_specific | quant_load
type                 string | int | number | bool | enum | array | object
default_source       openapi | model_config | env | user | none
default_value        仅当 default_source 允许硬编码时
range_json           min/max/step/enum/pattern
optional             true → ③ 中显示为「勾选框 + 值控件」
conflicts_with_json  互斥键列表
requires_json        依赖键列表
visibility_when_json 来源 / 模型能力 / 其它字段值条件
vram_sensitivity     none | low | medium | high
verified             official | community | unverified | unsupported
help_key             指向 HelpRegistry 的文案键
sort_order           分组内排序
```

### 6.1 六层与"谁决定可用性"

1. **连接层**：base_url / api_key / backend_type → 决定后续字段集合（来自 Provider，不重复填）。
2. **启动层（进程级、不可热改）**：llama.cpp `-c/-ngl/--mmproj/--cache-type-k/-np/--flash-attn`、
   Ollama `OLLAMA_KEEP_ALIVE/NUM_PARALLEL/MAX_LOADED_MODELS` → **只读展示 + 修改指引**，
   不参与请求提交。
3. **请求层**：temperature/top_p/seed/stop/max_tokens 等 → 「可选勾选 + 填值」主体。
4. **模型配置层**：generation_config、Modelfile PARAMETER、GGUF 元数据 →
   默认值来自 `/api/show`、`/props`、`generation_config.json`，前端不硬编码。
5. **模型专属层**：WD14 阈值族、Florence task prompt、Qwen-VL 像素族、
   JoyCaption 类型×长度 → 由 model_id 决定显隐。
6. **量化/加载层**：load_in_4bit / quant_type / device_map / offload / cache_model →
   单独成组、标显存风险。

### 6.2 可见性判定顺序

```
backend_type（来源）
  → 能力探测（视觉 / 思考 / 工具 / 量化 / 多模态）
    → 启动层只读展示
      → 请求层按「官方已验证 / 社区 / 不支持」三态呈现
        → 模型专属层按 model_id 显隐
```

探测失败时退化为「仅公共层 + 手填扩展字段」，**不把未知后端当 OpenAI 全兼容**。

### 6.3 提交契约

```text
{ source_kind, provider_id | manifest_id, model_id,
  params: { <canonical_key>: value },     // 仅用户勾选的字段
  extensions: { <raw_key>: value },       // 高级自定义，不得覆盖已有规范化键
  capabilities_snapshot, param_schema_version }
```

`param_schema_version` 与 `capabilities_snapshot` 进版本快照，保证旧任务重跑时
按当时键名还原，不被新 schema 悄悄改写。

### 6.4 三态标注在 UI 的含义

| 态 | 控件 | 提示 |
|---|---|---|
| `official` | 正常可勾选 | 显示默认来源与范围 |
| `community` | 可勾选 + 灰标 | 「社区口径，建议先小样本验证」 |
| `unsupported` | 禁用 | 「该后端不支持（缺 XXX 能力）」 |
| `unverified` | 可勾选 + 黄标 | 「当前版本未核实，已按兼容键序列化」 |

---

## 7. 帮助提示文案库（可直接用于 tooltip / 指南页）

### 7.1 最易误配

| 参数 | 文案 |
|---|---|
| `max_pixels` / `min_pixels` | 是**总像素（宽×高）**，不是宽或高；默认上限 12845056 对应 16384 视觉 token，单张图就能吃掉大量上下文。8GB 显存建议从 `1280*28*28` 起调 |
| `max_tokens` / `max_completion_tokens` | 同时传会被部分厂商拒绝；OpenAI 已弃用前者，但国内厂商与本地后端仍以前者为主。系统按来源自动序列化成正确键名 |
| `temperature` / `top_p` | 官方建议只调一个；Transformers 侧 `do_sample=False` 时两者完全不生效 |
| `num_beams` | >1 时显存按 beam 数增长；Florence-2 官方示例为 3，某些部署后端强制 1 |
| llama.cpp `-c/-ngl/--mmproj` | **启动参数**，写进请求体无效，需在 Win 侧重启服务生效 |
| Ollama `num_ctx` | 每请求生效但不持久；持久化要写 Modelfile 的 `PARAMETER` |
| WD14 阈值 | `character_threshold` 通常要高于 `general_threshold`（0.85 vs 0.35），同值会让角色标签泛滥或消失 |
| JoyCaption | caption_type 与 caption_length 是联动枚举，不是自由文本；NF4 下视觉塔 out_proj 需恢复为普通 Linear |
| 括号权重 `(word)1.25` | 只对 SD1.5/SD2.x/SDXL 生效，Flux / Qwen-Image / Wan 会当字面文本 |
| Ollama `images` | 原生接口吃裸 base64，带 `data:image/...` 前缀会失败；OpenAI 兼容层才用 `image_url` data URI |
| `seed` | 只承诺「同后端同版本近似复现」，不承诺跨模型/跨后端/跨版本一致 |

### 7.2 互斥 / 依赖速查

| 关系 | 说明 |
|---|---|
| `max_tokens ⟂ max_completion_tokens` | 方舟不可同设；Ollama 兼容层后者优先 |
| `temperature ⟂ top_p` | 建议二选一 |
| `mirostat ⟂ top_k/top_p` | 采样思路冲突 |
| `n>1` 与 tools / 思考模式 | 常被迫为 1 |
| `stop` 与思考模式 | 部分厂商仅关闭思考时支持 |
| `response_format json_schema` 与 strict | 各厂实现不同 |
| `prompt_extend ⟂ shot_type` | 万相 shot_type 仅 prompt_extend=true 生效 |
| `denoise=1.0` 与图生图 | 图生图需 <1.0 |

### 7.3 8GB 显存策略提示

- fp16 的 Qwen2.5-VL-3B（约 6GB 权重）与 JoyCaption NF4（8B 基座）已逼近 8GB 上限，
  叠加 KV cache、`max_pixels` 拉高、并行槽 >1 就会 OOM。
- 风险参数：`max_pixels`（视觉 token 线性增长）、`num_beams`（×beam）、
  `max_new_tokens`（KV cache）、`-np/--parallel`（每槽独立上下文）、
  `-ngl`（层数越高越紧）、`cache_model=true` / `keep_alive=-1`（常驻不释放）。
- 缓释顺序：量化（AWQ/NF4）→ KV cache q8_0 → flash_attention_2 → 限制 max_pixels
  → JoyCaption offload / 低显存模式 → Ollama `keep_alive=0` 用完即卸
  → llama.cpp `--no-mmproj-offload`（投射层留 CPU，宁慢勿崩）。
- CPU offload 只解决「能不能启动」，PCIe 往返会把卸载层变成延迟瓶颈；
  offload 与高帧数、高分辨率、多并发不得同时开启。

### 7.4 策略预设建议（可由用户编辑保存）

| 预设 | 组合要点 |
|---|---|
| 省显存 | `max_pixels=401408`、`max_new_tokens=512`、`num_beams=1`、`keep_alive=0`、单并发 |
| 均衡 | 公共层留空用默认，仅显式设输出长度与像素预算 |
| 高质量 | 7B 对照器单并发、`num_beams=3`（Florence）、放宽 `max_pixels`，失败降级 3B |
| 可复现 | 固定 `seed` + 记录 `param_schema_version` / 模型 revision / 量化形态，注明「同后端同版本近似复现」 |

---

## 8. WSL → Win11 服务边界（管理能力的硬边界）

| 场景 | 做法 | 风险 |
|---|---|---|
| WSL2 默认 NAT | `curl http://127.0.0.1:11434/api/tags` 通常直接通 | localhostForwarding 由 wslrelay 转发 |
| NAT 不通 | 取网关 `ip route show default`，访问 `http://<gw>:11434` | 需 Ollama 监听非回环 |
| 镜像网络（Win11 22H2+） | `.wslconfig` 写 `networkingMode=mirrored` 后 `wsl --shutdown` | 双向 localhost 互通；`firewall=true` 让防火墙继续生效 |
| 暴露到局域网 | `OLLAMA_HOST=0.0.0.0` + 防火墙入站 | **未鉴权 API 暴露，风险高** |

WSL 内可调用 Win 侧 Ollama 的全部 HTTP API（tags/show/ps/version），可读取模型列表、
参数、驻留状态；但**无法直接管理 Windows 进程**（不能启停 `ollama.exe` /
`llama-server.exe`、不能读 stdout、不能改 Windows 侧环境变量）。
因此「启动层」只能展示 + 给出修改命令/配置模板，界面必须写明「需 Win 侧重启生效」。

---

## 9. 真机验证清单（落表单前必须先打探测）

1. 当前 Ollama 版本 `options` 默认值（尤其 `num_predict`、`num_ctx`、`repeat_penalty`、是否支持 `min_p`）：`/api/show` 看 `parameters`。
2. llama.cpp 构建版本与默认采样值：`/props`。
3. Win11 Ollama 监听地址与防火墙规则：`netstat -an | findstr 11434`。
4. WSL 网络模式（NAT / mirrored）：读 `.wslconfig` 与 `ip route show default`。
5. WD14 ONNX 是否暴露 `apply_sigmoid`、`batch_size`，及 `exclude_tags` 匹配规则。
6. JoyCaption NF4 在 8GB 下实际常驻显存与 `cache_model` 行为。
7. Kimi / 硅基流动 / ModelScope 逐字段兼容差异。
8. `qwen2.5vl:7b`（6.0GB）在 8GB 卡上配合 Ollama 的可用上下文与 `num_gpu` 上限。

---

## 10. 来源

| 主题 | 来源 |
|---|---|
| OpenAI Chat Completions 参数与 max_tokens 弃用 | https://platform.openai.com/docs/api-reference/chat/create |
| 火山方舟参数差异 | https://ark.volcengine.com/region:cn-beijing/docs/chat-api 、https://console.volcengine.com/ark/region:cn-beijing/docs/82379/1494384 |
| Ollama OpenAI 兼容层 / chat / FAQ | https://docs.ollama.com/api/openai-chat-completions 、https://docs.ollama.com/api/chat 、https://ollama.readthedocs.io/en/faq |
| 云厂商兼容 base_url 清单 | https://docs.volcengine.com/docs/mem0/domain-allowlist |
| llama.cpp 启动参数 / multimodal / mtmd | https://llama.app/docs/serve 、https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md 、https://github.com/ggml-org/llama.cpp/blob/master/tools/mtmd/README.md |
| Qwen2.5-VL 像素预算与 flash attention | https://qwenlm.github.io/zh/blog/qwen2.5-vl 、https://huggingface.co/Qwen/Qwen2.5-VL-7B-Instruct |
| Florence-2 task prompt 与生成参数 | https://huggingface.co/microsoft/Florence-2-large |
| WD14 阈值 | https://github.com/pythongosssss/ComfyUI-WD14-Tagger |
| JoyCaption / bnb NF4 | https://github.com/fpgaminer/joycaption 、https://huggingface.co/docs/transformers/main_classes/quantization |
| AWQ | https://huggingface.co/docs/transformers/quantization/awq |
| ComfyUI KSampler | https://docs.comfy.ac.cn/built-in-nodes/sampling/ksampler |
| 万相 / 即梦文生视频 | https://help.aliyun.com/zh/document_detail/3030514.html 、https://docs.volcengine.com/docs/6561/1863353 |
| SD 权重语法与新模型差异 | https://invoke-ai.github.io/InvokeAI-7/users-guide/image-generation/advanced-prompt-syntax |
| WSL localhost 与镜像网络 | https://wsl.dev/technical-documentation/localhost |
| Transformers generate | https://huggingface.co/docs/transformers/main_classes/text_generation |
