# 反推工作台 · 后续演进设计方案（v19 之后）

> 本文档为**设计阶段交付物**，不含编码实现。目标是把 v19 已跑通的单机图像反推工作台，
> 演进为覆盖「图像反推 → 视频反推 → 翻译/LLM 加工 → 目标风格模板 → 文生图/文生视频回环」
> 的完整工作台，同时守住 8GB 显存、双 conda 环境、离线优先这三条硬约束。

---

## 0. 基线与约束

### 0.1 硬件 / 软件环境（用户实测）

| 项 | 配置 |
|---|---|
| CPU | i7-13620H |
| GPU | RTX 4070 Laptop **8GB** |
| 内存 / 硬盘 | DDR5 32GB / NVMe 2TB |
| 系统 | Win11 家庭版 + WSL Ubuntu |
| 运行时 | WSL Ubuntu 内 Anaconda 虚拟环境；模型推理支持 CPU offload |
| 模型缓存 | `/mnt/h/whisper-models/hub`，`CW_OFFLINE=1` 离线优先，两环境共享 |

两个环境的关键事实（详见随包交付的 `docs/conda-env-packages.md`）：

| 环境 | Python | 关键版本 | 承载 |
|---|---|---|---|
| `vision_models` | 3.10 | transformers **5.20.2**、torch 2.6.0+cu124、huggingface_hub 2.6.0、onnxruntime-gpu 1.23.2、bitsandbytes 0.49.2、qwen-vl-utils 0.0.14、av 17.1.0、peft 0.12.0、GPTQModel 5.0.0、timm 1.0.15、uvicorn 0.54.0 | 4 个模型 + 服务端 |
| `cw-awq` | 3.10 | transformers **4.51.3**、torch 2.6.0+cu124、autoawq 0.2.9、autoawq_kernels 0.0.9、huggingface_hub 0.36.2、datasets 5.0.1 | `qwen25-vl-3b-awq` |

两环境 transformers 跨主版本冲突且 AutoAWQ 已停止维护（最后验证组合即 torch 2.6.0 +
transformers 4.51.3），**不可合并、不可互相升级**。v18 起 manifest 已直接写明
`conda_env_name`，直接启动 uvicorn 即可，`CW_CONDA_ENV_*` 仅作临时联调后门。

### 0.2 v19 已交付能力（演进不得破坏）

- 5 个图像反推模型全部加载与推理通过：wd14-vit-tagger-v3(ONNX, max_batch=8)、
  florence-2-large(native 权重)、qwen25-vl-3b-fp16、qwen25-vl-3b-awq、
  joycaption-alpha-two-nf4(NF4 全量 out_proj 恢复)。
- 架构：Vue3 + FastAPI + SQLite(WAL) + worker 子进程隔离；每模型一份
  `manifest.yaml`（`conda_env_name` / 后端 / `max_batch` / schemas）。
- 队列 / 任务 / 条目 / 提示词版本快照 / 重跑 / 失败重试 / 白名单 / SSE 事件 /
  上传自动分片 / 条目原图展示 / KeepAlive 页面状态保持 / 滚动位置记忆。
- 离线快照解析、有效源自动替代、processor 分源、快照健康检查脚本。
- 前端 `/providers`、`/llm-templates` 目前是 PagePlaceholder（标注 P2 交付），
  `/items/:id` 已有原图、复制当前结果、版本历史、重跑整任务。

### 0.3 事实核实说明

用户提供的 8 个 Hugging Face / llama.cpp 链接本轮解析服务均失败，本方案的模型事实
通过独立检索官方模型卡、官方文档与权威镜像核实；凡未取得一手证据的均显式标注
「未核实 / 需真机验证」，不把社区截图或常见路径当作既成事实。核实结果见附录 A。

### 0.4 三条不可动摇的设计约束

1. **8GB 显存的真实约束不是权重体积**，而是 `GPU 余量 × 视觉 token × 上下文 × 并发`。
   4070 Laptop 的 8GB 还要分给桌面、驱动与 CUDA 上下文；官方模型卡数字通常只覆盖
   特定输入长度与精度，且不含多模型同时驻留。
2. **尽量复用现有两个 conda 环境**。新增环境或外部进程必须有明确理由，并写进
   manifest / Provider 配置，不允许"悄悄装到主环境"。
3. **CPU offload 只解决"能不能启动"，不保证交互延迟**。PCIe 传输与 CPU 计算会进入
   关键路径；offload 与高帧数、高分辨率、多并发不得同时开启。

---

## 1. 模型选型推荐方案

### 1.1 核心判断

> **把工程预算投入「3B 多模态视频化 + Provider 能力适配 + 模板版本链路」，
> 而不是同时引入五个新 VLM。**

理由：现有 `Qwen2.5-VL-3B` 的 FP16 与 AWQ 两条权重路径已在真机跑通，是本地
「质量—资源—维护成本」的当前甜点。继续堆模型数量的边际收益，低于统一输出模式、
模板与版本快照的收益。模型扩容应以**隔离实验**为主，只有当质量收益在真实回归集上
超过运维与延迟成本，才提升为默认项。

### 1.2 图像反推推荐

| 优先级 | 模型 / 形态 | 环境 | 推荐理由 | 限制 |
|---|---|---|---|---|
| **P0 基线** | Qwen2.5-VL-3B FP16 / AWQ（已有） | `vision_models` / `cw-awq` | 已跑通、中文直出、指令可控、双路径互相兜底 | FP16 单图接近显存上限，需保留 offload |
| **P0 基线** | WD14 v3（已有） | `vision_models` | 动漫标签确定性最好、ONNX GPU/CPU 回退、可 batch=8 | 仅标签，不构成描述 |
| **P0 基线** | Florence-2-large native（已有） | `vision_models` | 0.77B、写实短描述、task prompt 可控、显存余量大 | 必须 native 转换版权重 |
| **P0 基线** | JoyCaption Alpha Two NF4（已有） | `vision_models` | 英文细节天花板 | 预量化格式专属，不得随 transformers 升级重打包 |
| **P1** | Qwen2-VL-2B-Instruct（AWQ 优先） | `cw-awq` AWQ / `vision_models` FP16 | 更低延迟、更多量化选择、官方支持单图/多图/视频 | 官方基准基于 transformers 4.38.2 与 A100，**与 5.20.2 的兼容性需真机验证**；GPTQ 与 GPTQModel 5.0 的匹配未核实 |
| **P1** | Qwen2.5-VL-7B-AWQ | `cw-awq`（实验槽） | 高质量"对照器"，AWQ 依赖与现有环境同源 | 官方 config 明确 `modules_to_not_convert: ["visual"]`，4bit 只压语言主体；须强制单并发、限制像素与 max_new_tokens、失败降级 3B |
| **P2** | Qwen3-VL 2B/4B | **新验证环境** | 官方稠密 2B/4B、SigLIP-2 + DeepStack、原生 256K 上下文；官方已提供 GGUF 与 mmproj | 新架构 + Qwen3 文本主干，与 5.20.2 / 4.51.3 均不在已验证组合内；8B 不适合 8GB 默认 |
| **P2** | InternVL2.5-8B / MiniCPM-V 2.6 transformers 路径 | 新环境或独立服务 | 通用能力强、多图视频 | 需 `trust_remote_code`、依赖旧于现有环境，污染风险高 |
| **P2** | BLIP / BLIP-2 / CLIP Interrogator / OpenCLIP | 视依赖定 | 短句基线、风格词、相似度辅助 | 与生成式 VLM 不等价，作为评测/标签 baseline，不进主链 |

**对用户表格的四点修正：**

1. `SkyCaptioner-V1` 官方模型卡确认是 **8.29B、基于 Qwen2.5-VL-7B-Instruct 微调**的
   结构化视频字幕模型，不是简单的"7B 视频 captioner"；官方完整流程还要用
   **Qwen2.5-32B-Instruct** 做 caption fusion，生成 T2V 密集描述 / I2V 简洁提示。
   所以"下载一个 GGUF 就等价于官方完整流程"不成立。
2. `MiniCPM-V-2_6-int4` 官方 int4 约 **7GB**，且官方示例测试依赖为
   torch 2.1.2 / transformers 4.40.0 / bitsandbytes 0.43.1 / sentencepiece 0.1.99，
   明显旧于两个环境，**不建议塞进 cw-awq 或 vision_models**；7GB 只说明"能启动"，
   不说明视频帧与上下文有余量。
3. `mradermacher/SkyCaptioner-V1-GGUF` 是社区静态量化，列出 Q2_K～F16 共 12 档
   （IQ4_XS 4.25GB、Q4_K_S 4.46GB、Q4_K_M 4.68GB 等），**本次未核实该仓随附可用的
   mmproj 与视频预处理链**，必须按"降级路径"处理。
4. `Qwen3-VL` 官方 GGUF 仓库明确把语言模型与 `mmproj` 视觉编码器分成两部分
   （官方 4B 的 Q4_K_M 主权重约 2.5GB + mmproj-Q8_0 约 0.45GB），社区镜像也有
   可直接 `llama-server -m ... --mmproj ... --jinja -c 8192 -ngl 99` 的完整组合。
   这比"SkyCaptioner GGUF + 自行验证 mmproj"的路径确定性高得多。

### 1.3 视频反推推荐：三条落地路径对比

| 维度 | A. Transformers 多图帧（**P0 推荐**） | B. llama.cpp GGUF/mtmd（**P1**） | C. 独立服务 vLLM（**P2**） |
|---|---|---|---|
| 复用现有 worker / manifest / 权重 | **完全复用** | 需新增外部进程 Provider | 需新增服务编排 |
| 新增 conda 环境 | 无 | 无（外部二进制） | 通常需要 |
| 官方多模态能力 | Qwen2.5-VL 支持多 `image` 或 `type=video`，`qwen_vl_utils.process_vision_info` 处理 | libmtmd 明确支持 image/audio/video；`llama-server` 以 OpenAI 兼容 `/chat/completions` 暴露 | OpenAI 兼容多模态 Chat Completions，含视频 token 剪枝、媒体限制 |
| 8GB 适配 | 可控：帧数、分辨率、`min_pixels/max_pixels`、`max_new_tokens` 都是安全阀 | Q4 权重小、mmproj 可 `--no-mmproj-offload`、CPU/GPU 分层灵活 | 7B/8B 资源曲线与单机目标冲突 |
| 主要风险 | 抽帧语义损失；32GB 内存在"图像模型 + 视频解码"叠加时可能被峰值吃满 | llama.cpp 迭代快、CLI/ABI 漂移；mmproj 与 commit 必须匹配；第三方量化质量无官方保证 | 把单机工作台变成多服务编排，增加端口/健康检查/版本管理成本 |
| 与两个 conda 环境 | 直接复用 `vision_models`（qwen-vl-utils 已装） | 不污染 | 不污染但运维重 |

**推荐顺序与理由：**

- **P0：自管抽帧 + 现有 Qwen2.5-VL-3B 多图消息。** 把"抽帧"与"模型调用"拆开：
  工作台按固定 FPS / 关键帧 / 场景变化抽帧，附帧时间戳文本，再把帧作为多图消息送入 3B。
  直接传视频路径会让处理器自行解码采样，资源峰值不透明。长视频走两段式：
  每段生成局部描述 → 文本 LLM 归并，不要用无限上下文一次吞完整视频。
  该路径复用 worker、manifest、权重与输出版本快照，是**唯一不新增环境/服务的视频首版**。
- **P1：llama.cpp 外部进程 + GGUF/mtmd Provider。** 优先验证
  **Qwen3-VL-4B 官方 GGUF + 官方 mmproj**（组合明确、文件齐备），再评估
  MiniCPM-V 2.6 GGUF / SkyCaptioner GGUF。外部进程单独管理，
  **禁止与 torch worker 同时常驻**。
- **P2：独立服务 / SkyCaptioner 完整流程。** 仅在"视频任务必须隔离且需长进程"
  且真机验证不与现有 worker 争抢 GPU 时进入。SkyCaptioner 更适合作为
  "视频结构化标签研究模型"，产出镜头/运镜/表情等字段，而非替换 3B 通用反推。

### 1.4 环境兼容性矩阵（选型决策的直接依据）

| 对象 | 位置 | 判定 |
|---|---|---|
| Qwen2.5-VL-3B FP16 / AWQ | `vision_models` / `cw-awq` | **直接复用** |
| Qwen2-VL-2B AWQ | `cw-awq` | 优先复用，需以真实缓存加载验证 |
| Qwen2-VL-2B FP16 / GPTQ | `vision_models` | FP16 可试；GPTQ 与 GPTQModel 5.0 匹配未核实 |
| Qwen2.5-VL-7B-AWQ | `cw-awq` 实验槽 | 可复用但高风险，须单并发压测 |
| JoyCaption NF4 | `vision_models` | 仅沿用已跑通恢复逻辑，不重序列化 |
| 任意 GGUF / mtmd | llama.cpp 外部进程 | **必须外部进程**，不以 torch conda 环境"导入 GGUF" |
| MiniCPM-V 2.6 int4（transformers） | 新环境 | 建议隔离，依赖与两环境冲突 |
| Qwen3-VL / InternVL2.5 | 新验证环境 | 必须新环境，至少先验证 |
| SkyCaptioner 完整流程 | 独立服务 | 必须隔离（官方用 vLLM + 32B 融合模型） |

### 1.5 新增模型的接入规范

manifest 在现有字段基础上增加（向后兼容，缺省即维持现状）：

```yaml
input_mode: single_image | image_multi | video_frames   # 默认 single_image
max_frames: 8
fps: 1.0
max_pixels: 401408
max_new_tokens: 512
offload: true
single_concurrency: false
fallback_model: qwen25-vl-3b-awq
weight_revision: <commit hash>
runtime: conda | external_process
external: { command: "...", health_url: "...", mmproj: "..." }  # runtime=external_process 时
```

**决策门槛（无法复现就不进入默认模型列表）**：模型 revision 或本地路径、环境锁定文件、
预处理参数、manifest 版本、100 条回归输出。GGUF 额外记录 llama.cpp commit、主权重文件、
mmproj 文件与启动参数。只有"能启动"或社区截图不进入 P0。

验收至少覆盖：离线加载成功、单图冷启动、连续 20 次无显存增长、异常图片不崩溃、
最大像素边界、batch=1/2 显存峰值、输出可解析。自定义代码模型还要把 commit hash、
配置/处理器文件与权重一起快照。

---

## 2. 系统总体架构

### 2.1 分层

```
┌─ Web 层（Vue3 + Naive UI + KeepAlive + pagePolling）
│   Provider 页 / 模板页 / 条目详情增强 / 生成资产预览
├─ API 层（FastAPI，新增 /api/providers /api/templates /api/assets /api/generations ...）
│   统一错误体、分页、SSE 进度、脱敏
├─ 服务层
│   ProviderRegistry  CapabilityProbe  ProxyResolver  KeyVault
│   TemplateEngine    InstructionRunner  AssetService  GenerationOrchestrator
├─ Adapter 层（可插拔，按 protocol 分派）
│   OpenAICompatAdapter  TranslateAdapter  AsyncTaskAdapter
│   ComfyUIAdapter  OllamaNativeAdapter  LlamaServerAdapter
├─ 资产层（data/assets，白名单 + 引用计数 + 缩略图/关键帧）
├─ 持久化（SQLite WAL；settings / providers / templates / generations / assets）
└─ 推理层（现有 worker 子进程 + conda 环境；新增 video_frames 输入模式）
```

**关键原则：Agent/Provider 能力差异由 Adapter 吸收，业务层只面对统一 Capability。**
不把"OpenAI 兼容"当能力等价承诺 —— Ollama 官方文档明确说支持的是 OpenAI API 的一个子集。

### 2.2 核心概念

| 概念 | 说明 |
|---|---|
| **Provider** | 一个可配置的服务端点。分 `llm` / `translate` / `vision` / `image_gen` / `video_gen` 五类；记录 protocol、base_url、auth、capabilities、proxy_override、timeouts、limits |
| **Capability** | 能力声明：chat / streaming / json_mode / vision_image / vision_video / image_gen / video_gen / max_images / max_frames / max_input_tokens / languages |
| **Asset** | 工作台内部资产（原图、抽帧、生成图、生成视频、缩略图、关键帧），落盘 + DB 元数据 + 引用计数 |
| **Template** | 目标风格模板：目标平台、语言、输入字段、渲染语法、示例、负向字段、版本号 |
| **Instruction** | 编辑动作：polish / condense / expand / enrich / summarize / custom，带输入/输出契约 |
| **Generation** | 一次生成任务（文生图/文生视频/翻译/LLM 加工）的完整记录与状态机 |

### 2.3 数据模型（新增表，字段级）

```sql
-- Provider 配置（启动自动加载）
providers(
  id, kind, name, protocol, base_url, auth_type, auth_ref,   -- auth_ref 指向 KeyVault
  model_id, capabilities_json, proxy_mode, proxy_url, no_proxy,
  timeout_s, max_retries, headers_json, extra_json,
  enabled, last_test_at, last_test_ok, created_at, updated_at
)

-- 密钥（不进 settings 明文、不进日志/错误信息）
provider_secrets(id, provider_id, enc_value, iv, created_at, updated_at)

-- 模板与版本
templates(id, name, target_platform, language, fields_json, body, negative_body,
          example, current_version, enabled, created_at, updated_at)
template_versions(id, template_id, version_no, body, negative_body, fields_json,
                  note, created_at)                    -- diff 的数据源

-- 指令预设
instructions(id, key, label, system_prompt, user_template, output_schema_json,
             allow_speculation, max_tokens, builtin, enabled)

-- 加工/生成任务
generations(
  id, item_id, kind,             -- translate | llm_edit | image_gen | video_gen
  provider_id, template_id, template_version, instruction_key,
  source_text, source_version_id, source_asset_id, custom_prompt,
  params_json, status, progress, external_task_id,
  result_text, result_asset_ids_json, error_code, error_message,
  started_at, finished_at, duration_ms, cost_hint, created_at
)

-- 资产（统一原图/抽帧/生成物）
assets(id, kind, path, thumb_path, mime, size_bytes, width, height,
       duration_s, frame_count, sha256, ref_count, source_generation_id,
       meta_json, created_at)

-- 条目与资产的关联
item_assets(item_id, asset_id, role, created_at)
```

沿用现有 `events` / SSE 管道，新增 `generation.created / progress / completed / failed`、
`provider.tested`、`template.published` 事件，保持 `since_id` 续传语义与
`system.event_retention` 清理规则。

### 2.4 配置持久化与启动加载

- `app_settings` 保持现有 `SettingsService` 的 deep-merge 与迁移机制，扩展
  `providers`（全局默认、代理、超时、并发上限）、`templates`、`ui` 等节。
- **Provider 与密钥入库**，服务启动时 `ProviderRegistry.load_all()` 读表 → 解析
  `capabilities_json` → 注册 Adapter → 异步做一次轻量能力探测；失败不阻塞启动，
  只在系统页标 `degraded`。
- 密钥落库前加密（本机主密钥由环境变量或用户口令派生），API 返回一律 `****`，
  **Key 不进入 SQLite 明文、日志、SSE 事件与错误信息**。
- 代理解析优先级：Provider 单独覆盖 > 全局 `network.proxy` > 直连；
  `bypass_local` / `no_proxy` 对 `127.0.0.1`、Ollama、llama-server、ComfyUI 生效。

### 2.5 任务编排

生成类任务**不复用推理队列**（推理队列绑 conda worker 与 GPU 锁），独立
`GenerationOrchestrator` 管状态机与并发：

```
created → submitted → (polling / streaming) → succeeded | failed | cancelled
                      ↘ retryable(限流/超时/5xx，指数退避，上限 N)
```

- 云端视频生成普遍是异步"创建任务 → 轮询"（万相文生视频约 1–5 分钟，task_id
  有效期 24h，结果链接同样 24h 有效），必须**立即转存资产**，不能只存 URL。
- 本地 ComfyUI 是 `POST /prompt` → `GET /history/{prompt_id}` → `GET /view` 轮询模型，
  单实例串行队列，同样按外部任务对待。
- 所有外部调用走后端，避免浏览器 CORS 与 Key 泄露；前端通过 SSE 看进度。
- GPU 互斥：新增 `resource_token`，torch worker 与 llama-server / ComfyUI 外部进程
  按配置互斥或分时，8GB 卡默认**不允许同时常驻**。

---

## 3. 功能设计一：Provider 页面

### 3.1 覆盖清单（"广泛覆盖、集成越多越好"的落地方式）

用**内置预设 + 自定义 Provider** 两层实现：预设只填 base_url / 协议 / 能力模板，
用户填 Key 即可；自定义允许任意 OpenAI 兼容端点。

**LLM（OpenAI Chat Completions 兼容最小面）** —— 已核实的可用 base_url 预设：
DeepSeek、阿里云百炼（含 Workspace 专属域名）、火山引擎方舟、智谱 BigModel、
月之暗面 Kimi、MiniMax、百度千帆、腾讯云 TokenHub、硅基流动、阶跃星辰、百川、
讯飞星火、小米 MiMo、360 智脑、魔搭 ModelScope、模力方舟、无问芯穹、PPIO、
华为云 MaaS、天翼云、优刻得、白山智算；以及 OpenAI / Anthropic / Gemini 等
（非原生兼容者走独立 Adapter 或兼容层）。

**本地 LLM / 多模态**：
- Ollama（`http://127.0.0.1:11434/v1`，OpenAI 兼容子集，支持 chat / streaming /
  JSON mode / vision / tools；也保留 `/api/tags`、`/api/show` 原生探测）
- llama.cpp `llama-server`（`-m` + `--mmproj`，`--jinja`，`-c`，`-ngl`；通过
  `/v1/models` 探测 multimodal 能力）
- vLLM OpenAI 兼容服务（P2）
- ComfyUI（本地文生图/文生视频工作流，见 §3.2）

**翻译（独立 Adapter，各自 REST 协议）**：
DeepL（`/v2/translate`，文本数组 + target_lang + 术语表）、Google Translate
（Basic v2 / Advanced v3，凭据不同）、Microsoft Azure Translator、有道 / 百度 /
腾讯 / 阿里 / 彩云 / Papago、LibreTranslate（本地 `/translate`，`q/source/target`，
离线候选）。**翻译不与 LLM Chat Provider 混为一个接口**，但同页管理。

**生成类（需求"云端及本地的文生图、文生视频"）**：
- 云端：OpenAI `/v1/images/generations` 及兼容端点、阿里云万相文生视频
  （`X-DashScope-Async: enable` + `/api/v1/tasks/{task_id}` 轮询）、
  火山即梦（`CVSync2AsyncSubmitTask` 异步提交 + 查询）等。
- 本地：ComfyUI HTTP API（`POST /prompt`、`GET /history/{id}`、`GET /view`、
  `POST /upload/image`、`WS /ws`）；也可接 `comfyui-openai-images-api` 这类把
  本地 ComfyUI 包装成 `/v1/images/generations` 的兼容层。

### 3.2 Adapter 分层

| Adapter | 协议面 | 关键差异 |
|---|---|---|
| `OpenAICompatAdapter` | `/v1/chat/completions`、`/v1/models` | 只做 `/v1` 规范化，不猜厂商专有路径；支持 base64 / data URI 图像 content parts、stream、JSON mode |
| `OllamaNativeAdapter` | `/api/chat`、`/api/tags`、`/api/show` | 补 OpenAI 子集之外的模型信息与视觉 `images` 字段 |
| `LlamaServerAdapter` | OpenAI 兼容 + `/v1/models` | 探测 `multimodal` 能力、mmproj、`--video-fps` 等启动参数记录 |
| `TranslateAdapter` | 各厂商 REST | 文本数组批量、语言对、术语表、鉴权头差异化 |
| `AsyncTaskAdapter` | create → poll | task_id 有效期、轮询间隔、结果 URL 立即转存、状态映射 |
| `ComfyUIAdapter` | 工作流 API | `workflow_api.json` 模板 + 节点 ID 参数注入、输出转存、节点版本校验 |

统一接口：`test() / list_models() / invoke() / capabilities()`。
**能力声明必须由探测结果覆盖，不能只信用户勾选**；HTTP 200 不等于能力支持。

### 3.3 连通性测试（六层，不能只 ping）

1. DNS / TCP 可达（含代理链路）
2. 认证（Key 是否有效、是否通过代理）
3. 模型列表（`/v1/models` 或 `/api/tags`）
4. 最小文本调用
5. 目标模态（单图 / 多图 / 视频 / 流式）
6. 能力摘要回写（延迟、HTTP 状态、模型 ID、支持模态、脱敏错误）

测试由**后端执行**：浏览器直连会受 CORS 影响且暴露 Key。结果只返回延迟、状态码、
能力摘要与脱敏错误。测试超时、限流、429、SSL 证书、代理不可达分别给出可操作提示。

### 3.4 代理覆盖

```
解析顺序：Provider.proxy_mode(override|global|off) → global network.proxy → 直连
字段：mode(http|https|socks5)、url、no_proxy(域名/网段列表)、bypass_local、
      timeout_connect_s、timeout_read_s、ca_bundle、verify_tls
```

本地 Provider（Ollama / llama-server / ComfyUI / LibreTranslate）默认 bypass，
避免"配了全局代理后本地服务连不上"这一高频坑。

### 3.5 交互与异常处理

- 页面分区：LLM / 翻译 / 多模态 / 生成 / 本地服务，卡片展示状态（绿=可用、
  黄=降级、灰=未测、红=失败），支持一键测试、复制配置、导入导出（**导出脱敏**）。
- 新增/编辑用抽屉表单，预设选择后自动填 base_url 与能力模板；保存前可"试测再保存"。
- 删除 Provider 时若有进行中任务或未引用的模板，给出影响清单并阻止/确认。
- 异常矩阵：Key 错误（401/403）、限流（429 + Retry-After）、超时、DNS/代理、
  证书、模型不存在、能力不支持（如给不支持视觉的 Provider 传图）、流式中断、
  响应非 JSON、内容审核拒绝、配额耗尽 —— 每类映射统一 `error_code`、
  用户可读文案、是否可重试、是否自动降级到备用 Provider。

---

## 4. 功能设计二：模板页面

### 4.1 四层数据模型（关键设计）

```
raw            原始模型输出（text_en / tags / 结构化字段，只读，绑定版本快照）
   ↓ 规范化
normalized     subject / action / appearance / scene / style / camera /
               lighting / quality / motion / time / tags / negative
   ↓ 模板渲染
rendered       针对目标平台的最终提示词（SD 标签串 / Flux 自然语言 / ...）
   ↓ 用户编辑
user_edits     增量编辑与批注（不覆盖上面三层）
```

同一张图的反推结果可分别渲染为 SD、Flux、Qwen-Image、Wan 提示词，
**不会为了适配一个目标反复覆盖原始证据**。这正是版本 diff 与可复现的基础。

### 4.2 目标风格与规则

| 目标 | 组织方式 | 特有规则 |
|---|---|---|
| SD / SDXL（WD14） | 质量词 + 主体 + 细节 + 环境 + 风格 + 镜头，逗号标签 | 半角逗号与 `(kw:1.2)` 权重语法；rating / copyright / character / general 标签分组；负向词 |
| Flux | 自然语言短段落，主体/动作/场景/光线/材质 | **不机械套 SD 权重括号**；Flux 系列负向提示词通常留空 |
| Qwen-Image | 结构化中文或自然语言，支持版面与文字内容 | 括号权重会被当文字；中文直出；文字/布局字段 |
| Wan / 视频 | 镜头 + 主体动作 + 时序 + 摄像机运动 + 场景风格 | 必须含动作顺序、motion、时间戳；静态标签直接当视频提示会丢时序 |

社区流传的权重括号、魔咒词不作为"官方事实"硬编码，只作为**用户可编辑模板库**的
初始示例。模板记录 ID、版本、目标平台、语言、输入字段、渲染语法、示例、负向字段、
兼容模型；图像与视频模板共享字段但不共享全部规则。

### 4.3 版本 diff

- 每次发布生成 `template_versions` 一行，页面提供左右对比（按行/按字段）、
  变更高亮、回滚到任意版本、另存为新模板、示例渲染预览。
- 版本快照必须保存 **模型版本 + prompt 版本 + 抽帧参数 + 模板版本**，
  否则同一任务的旧结果不可复现。
- diff 同时展示"用该版本渲染的示例输出"，让用户看到改动的实际效果而非只看文本。

### 4.4 五种编辑指令 + 自定义指令

统一为「指令类型 + 目标模板 + 目标长度 + 保留字段 + 禁止新增事实 + 源文本版本」，
**不同动作是不同的输入/输出契约，不是只换一句指令**：

| 指令 | 契约 |
|---|---|
| 润色 polish | 只改表达，字段集合不变 |
| 精炼 condense | 在不丢关键字段前提下压缩，输出更短 |
| 拓展 expand | 只允许基于已有字段补合理视觉细节；允许推测时必须标记 |
| 丰富 enrich | 增加质感、光线、构图等可编辑属性 |
| 摘要 summarize | 保留主体、动作、场景、关键风格 |
| 自定义 custom | 用户自定义 system/user 指令，可存为预设 |

优先要求 LLM 输出 **JSON 字段**，再渲染成目标字符串；不把格式约束与内容创作
混在自由文本里。调用走 §3 的 Provider 体系，云端或本地 Ollama / llama.cpp 均可。
3B/7B 输出若没有 camera motion 等字段，应留空或标 unknown，**不用 LLM 强行补全后
伪装成模型观察**。

### 4.5 异常处理

模板语法错误（渲染前校验并定位行）、字段缺失（按策略留空/报错，不静默塞默认值）、
循环引用、超长提示词（按目标平台上限截断并提示）、LLM 返回非法 JSON（重试一次后
降级为纯文本并标记）、模板版本被删但有历史结果引用（保留软删除）、并发编辑冲突
（乐观锁 `updated_at`）。

---

## 5. 功能设计三：条目详情页增强

### 5.1 现状与目标

现状（v17/v19）：原图展示 + 缺失提示、复制当前结果、版本历史（含参数快照）、
重跑整任务、刷新。目标是在同一页面形成完整闭环：

```
选来源（原文 / 翻译后 / 某版本 / 用户编辑）
  → 复制 | 翻译 | LLM 加工（润色/精炼/拓展/丰富/摘要/自定义）
  → 选择提示词（原文或加工结果）
  → 送 文生图 / 文生视频（云端或本地）
  → 预览 / 播放 / 持久化 / 关联回条目
```

### 5.2 交互设计

- 顶部保留"推理原图"区（v17 已有），新增**来源选择器**：当前版本 / 翻译结果 /
  加工结果 / 用户编辑，切换时高亮差异，避免误用旧文本。
- 操作区分组：① 复制（含复制到剪贴板、复制为模板渲染结果）；
  ② 翻译（Provider + 目标语言 + 术语表）；③ LLM 加工（指令 + 模板 + 自定义指令）；
  ④ 生成（Provider + 参数 + 目标平台）。
- 每个动作生成一条 `generations` 记录，实时 SSE 进度；异步任务显示预计耗时与
  轮询状态，**不阻塞页面**，切页后靠 KeepAlive 保持状态。
- 结果区：文本结果可对比/采纳/存为新版本；图/视频结果进资产画廊，
  支持缩略图、点击预览、视频播放（含关键帧抽取）、下载、新窗口打开、
  关联回条目、删除（引用计数归零才真删）。
- 一键"用当前提示词再生成"、参数微调后重跑，保留历史生成记录。

### 5.3 资产与持久化

- 生成结果 URL 有效期短（万相结果链接 24h），**成功后立即下载转存**到
  `data/assets/<sha256[:2]>/<sha256>`，写 `assets` 表与 `item_assets` 关联。
- 图片生成缩略图、视频抽关键帧与时长/帧数元数据，沿用 v17 的
  `/api/items/{id}/image` 白名单口径扩展到 `/api/assets/{id}/raw|thumb`。
- 引用计数与"删除任务时是否删除文件"语义保持一致；孤儿资产定期清理。
- 所有外部媒体输入先落盘为内部资产，再按 Provider 能力转成 base64 / data URI /
  本地允许路径 / 文件 ID，**避免大图重复嵌入任务数据库**。

### 5.4 异常处理

翻译/LLM 超时与限流、生成任务排队过久、外部 task_id 过期、结果 URL 失效、
视频解码失败、不支持的 MIME、资产过大（沿用 `uploads.max_file_mb` 口径）、
磁盘不足、取消任务后外部任务仍在跑（记录 orphan 并允许手工回收）、
流式中断续传、页面刷新后任务状态恢复（按 `generation.id` 重连 SSE）、
Provider 被删/禁用时历史记录仍可查看（快照保存 provider 名称与模型 ID）。

---

## 6. 横向课题

### 6.1 交互性与用户友好性

- 全面沿用 KeepAlive + `pagePolling` + 滚动位置记忆；新增页面同样只在激活态轮询。
- 所有耗时操作有进行态、可取消、有结果回执；SSE 进度而非前端假动画。
- 表单脏检查、离开确认、乐观更新 + 失败回滚、快捷键（复制/提交/切换来源）、
  空态引导（未配 Provider 时直接跳到 Provider 页）、批量操作、最近使用置顶。
- 错误信息用户可读且带"下一步"；技术细节收进折叠区，不把 traceback 甩给用户。
- 配置导入导出（脱敏）、Provider 预设一键填充、模板示例渲染预览。

### 6.2 异常与边界总表

| 类别 | 处理 |
|---|---|
| 网络 | 连接/读超时分离、指数退避、最大重试、代理切换、离线友好提示 |
| 认证 | Key 缺失/过期/权限不足分别提示；Key 不进日志/事件/错误信息 |
| 限流/配额 | 429 + Retry-After、并发上限、日配额提示、自动降级备用 Provider |
| 能力不匹配 | 探测优先；不支持时禁用对应操作并说明缺哪个 capability |
| 格式 | 非 JSON 响应、非法 JSON 输出、编码问题、字段名漂移（按版本适配） |
| 资源 | 8GB 显存互斥、32GB 内存峰值、offload 与高帧数互斥、磁盘水位 |
| 任务 | 幂等提交、取消、超时、孤儿外部任务、刷新恢复、task_id 过期 |
| 数据 | 并发编辑乐观锁、软删除、引用计数、迁移向后兼容、事务边界 |
| 安全 | 路径白名单、SSRF 防护（base_url 只允许白名单/显式自定义 + 禁内网探测组合）、CORS、KeyVault、导出脱敏 |

### 6.3 回归与验收

建立三组回归集（比模型跑分优先）：

1. **图片集** 100–200 张：动漫、真人、文字、复杂空间关系、高分辨率；
2. **视频集** 10–20 个 5–60s：静态镜头、快速运动、转场、多主体；
3. **Provider 协议样本**：无图、单图、多图、视频、流式、错误认证、限流、超时。

每次只改变一个变量（模型 / 量化 / 像素 / 帧数 / 模板版本）。
验收线：离线加载、输出可解析、显存不增长、单并发稳定、模板可回滚、
生成任务可取消可恢复、Key 零泄露。

---

## 7. 工作计划与阶段安排

> 每个里程碑都遵守「先补契约与回归，再接真模型 / 真 Provider」；
> 每阶段结束跑 `pytest -q` 全绿 + API 端到端冒烟 + 真机抽样，并**明确列出不改什么**，
> 保护 v19 已跑通的 5 个模型与双环境口径。

### M1 · 基础设施与 Provider 骨架（WP1–WP4）

| WP | 内容 | 交付物 | 验收 |
|---|---|---|---|
| WP1 | DB 迁移（§2.3 全部表）+ settings 扩展 + KeyVault + 启动加载 | 迁移脚本、`ProviderRegistry` | 服务重启后配置自动恢复；Key 在 DB/日志中不可见明文 |
| WP2 | Adapter 框架 + `OpenAICompatAdapter` + `CapabilityProbe` | 统一接口、六层测试 | 预设 Provider 可测出 chat/stream/vision 能力 |
| WP3 | `/api/providers` CRUD、测试、导入导出、代理覆盖 | API + 前端 Provider 页 | 新增/编辑/测试/删除全流程；本地服务 bypass 代理生效 |
| WP4 | `TranslateAdapter` + 本地 LLM（Ollama / llama-server）接入 | 翻译与本地 LLM 可用 | 条目详情可出翻译结果；离线可走本地 LLM |

**不改**：模型 worker、manifest 环境口径、推理队列、现有 5 模型链路。

### M2 · 视频反推 P0（WP5–WP7）

| WP | 内容 | 交付物 | 验收 |
|---|---|---|---|
| WP5 | FFmpeg 抽帧服务（固定 FPS / 关键帧 / 场景变化，帧时间戳）+ 资产表 | `/api/assets`、抽帧策略 | 10–20 个短视频抽帧成功，帧数与像素受 manifest 限制 |
| WP6 | manifest `input_mode=image_multi/video_frames` 扩展 + worker 多图消息路径 | 3B 多图帧推理 | 1/4/8/16 帧阶梯压测，明确 OOM 边界与降级 |
| WP7 | 两段式长视频 + 归并指令 + 视频任务 UI | 视频反推任务流 | 视频集回归通过；offload 与高帧数互斥规则生效 |

**不改**：3B FP16/AWQ 权重与已验证的加载契约；不新增 conda 环境。

### M3 · 模板与提示词工程（WP8–WP10）

| WP | 内容 | 交付物 | 验收 |
|---|---|---|---|
| WP8 | 四层数据模型 + normalized fields 抽取 + `TemplateEngine` | 渲染 API | 同一 raw 可渲染出四种目标风格 |
| WP9 | 模板页：编辑、示例预览、版本 diff、回滚、软删除 | `/llm-templates` 实页 | diff 高亮与回滚正确，乐观锁生效 |
| WP10 | 五种指令 + 自定义指令 + Provider 联动 | `InstructionRunner` | JSON 字段输出契约；非法 JSON 降级路径可用 |

### M4 · 条目详情闭环与生成（WP11–WP13）

| WP | 内容 | 交付物 | 验收 |
|---|---|---|---|
| WP11 | 来源选择器 + 复制/翻译/加工操作区 + `generations` 状态机 | 条目详情增强 | SSE 进度、切页保持、刷新恢复 |
| WP12 | `AsyncTaskAdapter` + `ComfyUIAdapter` + 文生图/文生视频 | 生成链路 | 结果立即转存；task_id/URL 过期有兜底 |
| WP13 | 资产画廊、预览/播放、关键帧、下载、关联、引用计数清理 | 资产 UI 与 API | 白名单外路径不可读；孤儿资产可回收 |

### M5 · 模型扩容与质量提升（WP14–WP16，隔离实验）

| WP | 内容 | 交付物 | 验收 |
|---|---|---|---|
| WP14 | llama.cpp 外部进程 Provider（**先 Qwen3-VL-4B 官方 GGUF + mmproj**） | `external_process` runtime | 单图 → 多图 → 短视频三级验收通过才接入 |
| WP15 | Qwen2-VL-2B AWQ / Qwen2.5-VL-7B-AWQ 对照器（现有环境实验槽） | manifest + 降级策略 | 单并发压测、失败降级 3B |
| WP16 | 回归集与基准报告、SkyCaptioner/InternVL/MiniCPM 隔离评估 | 报告 + 文档更新 | 决策门槛（§1.5）全部满足才提升为默认 |

### 7.1 阶段依赖

```
M1 ──> M3 ──> M4
 └──> M2 ──────┘
M5 依赖 M1 的 Provider/资产框架与 M2 的视频链路；可并行做隔离实验，不阻塞 M1–M4。
```

### 7.2 每阶段固定动作

1. 先写契约测试 / 静态断言（沿用 v5~v19 的回归风格）；
2. 实现最小补丁，不扩散到无关模块；
3. `pytest -q` + `ruff` + `lint-imports` + `py_compile` + `bash -n` + API 端到端冒烟；
4. 干净环境与"模拟真机缓存/变量"两套各跑一遍（v8 起验证过这个做法能挡住真机红）；
5. 更新 `README.md`、`docs/env-matrix.md`、`docs/conda-env-packages.md`（§6 流程），
   重新打包。

### 7.3 建议默认值（如需调整请指出）

- 视频首版：3B 多图帧，8 帧上限、1 FPS、`max_pixels` 401408、`max_new_tokens` 512；
- 生成并发：文生图 1、文生视频 1，云端异步轮询间隔 15s；
- GPU 互斥：torch worker 与 llama-server / ComfyUI 默认不同时常驻；
- 翻译默认：本地 LibreTranslate（离线可用）+ 一个云翻译备用；
- 新环境仅在 WP14/16 的隔离实验确证必要时才创建，并写入文档与 manifest。

---

## 附录 A · 核实来源

| 事实 | 来源 |
|---|---|
| SkyCaptioner-V1：8.29B、基于 Qwen2.5-VL-7B-Instruct 微调、结构化视频字幕、官方用 Qwen2.5-32B-Instruct 做融合、vLLM 批处理脚本 | Skywork/SkyCaptioner-V1 官方模型卡（ModelScope 镜像）、SkyworkAI/SkyReels-V2 |
| mradermacher/SkyCaptioner-V1-GGUF 静态量化档位（Q2_K 3.02GB … IQ4_XS 4.25GB、Q4_K_M 4.68GB、Q8_0 8.1GB、F16 15.2GB），`architecture: qwen2vl` | 该仓 README / 模型卡 |
| MiniCPM-V-2_6-int4：int4 约 7GB；测试依赖 torch 2.1.2 / transformers 4.40.0 / bnb 0.43.1 / sentencepiece 0.1.99；`trust_remote_code=True` | openbmb/MiniCPM-V-2_6-int4 官方模型卡；MiniCPM-V 2.6 部署指南 |
| 官方 int4 约 7G、GGUF 约 6G、AWQ 约 7G；支持 vllm / llama.cpp / Ollama / transformers | MiniCPM-V 2.6 部署指南 |
| llama.cpp libmtmd 支持 image / audio / video；`llama-server` OpenAI 兼容 `/chat/completions`；`-m` + `--mmproj`、`--no-mmproj-offload`、`--video-fps`、`--mtmd-batch-max-tokens`；`/v1/models` 能力探测 | llama.cpp docs/multimodal.md、tools/mtmd README、common/arg.cpp |
| Qwen3-VL 2B/4B/8B/32B + MoE、SigLIP-2 + DeepStack、256K；官方 GGUF 分 LLM 与 mmproj 两部分；Ollama 目前仅图像不含视频 | Qwen3-VL 技术报告、Qwen/Qwen3-VL-4B-Instruct-GGUF、Qwen AI 站点、Ollama vision.md |
| Qwen2.5-VL 3B/7B/72B，理解超 1 小时视频；多图/视频消息 + `qwen_vl_utils.process_vision_info`；AWQ config `modules_to_not_convert: ["visual"]`；建议 flash_attention_2 + min_pixels/max_pixels | Qwen2.5-VL 官方博客、Qwen2.5-VL-7B-Instruct-AWQ 模型卡与 config.json |
| Ollama OpenAI 兼容是子集，支持 chat/streaming/JSON/vision/tools、base64 图像 content parts、`/api/tags`、`/api/show` | Ollama 官方文档 OpenAI compatibility / vision.md |
| 云 LLM OpenAI 兼容 base_url 清单（DeepSeek、百炼、方舟、智谱、Kimi、千帆、硅基流动、ModelScope 等 20+） | 火山引擎域名白名单文档 |
| 翻译 API 差异（DeepL `/v2/translate`、Google Basic v2 / Advanced v3、Azure Translator、LibreTranslate `/translate`） | 各官方 API 文档 |
| 万相文生视频异步：`X-DashScope-Async: enable` → `/api/v1/tasks/{task_id}`，1–5 分钟，task_id 与结果链接 24h | 阿里云百炼万相-文生视频 API 参考 |
| 即梦视频 3.0：`CVSync2AsyncSubmitTask` 异步提交 + 查询 | 火山引擎即梦 AI 接口文档 |
| ComfyUI HTTP API：`POST /prompt`、`GET /history/{id}`、`GET /view`、`POST /upload/image`、`WS /ws`；单实例串行队列 | ComfyUI 官方文档 / Comfy API v2 概览 |
| SD/SDXL 权重括号、Flux 自然语言、Qwen-Image/Wan 中文、负向提示词与括号权重适用差异 | ComfyUI 提示词教程、SD 中文网、Qwen-Image 提示词示例 |

## 附录 B · 待用户确认的决策点

1. 视频首版是否接受"3B 多图帧"作为 P0（而非一上来就 MiniCPM int4 / SkyCaptioner）；
2. 是否允许在 WSL 内额外安装 `llama.cpp`（二进制，非 conda 环境）与本地 LibreTranslate；
3. 云 Provider 的 Key 是否接受本机加密落库（相对每次启动手填）；
4. 生成结果是否需要自动关联回原条目并参与版本快照；
5. M5 新环境创建时机（是否等到回归集给出明确质量收益后再建）。
