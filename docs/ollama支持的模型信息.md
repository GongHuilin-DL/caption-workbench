以下按你提供的 Ollama 官方库列表整理。判定标准与前面保持一致：**`vision` 标记 + 支持多帧/视频输入，才归入“视频/多帧→文本”**；仅有 `vision` 但主要面向单图的，归入“图像→文本”；纯文本 LLM、嵌入模型、决策模型、云模型分开归类。

先给出一个关键前提：**Ollama 官方库中不存在“文生视频 / 图生视频 / 文生图 / 图生图”的生成类模型**。你之前讨论的 Wan、LTX、CogVideoX 都不在这个库中。以下表格中“用途”一列，对生成类任务一律标注为“不支持”。

---

### 一、视频理解 / 视频帧 → 文本（当前 Ollama 路径下你的核心关注区）

| 模型 | 发布时间 | 参数规模 | 类型 | 用途 | 擅长 / 视频能力 | 8GB 本地可行性 |
|---|---|---|---|---|---|---|
| **`minicpm-v4.6`** | 2026-05（OpenBMB） | 1.3B（LLM ~752M + 视觉 ~548M） | 多模态 | **视频帧 / 多图 → 文本** | 单图、多图、**视频理解**；边缘设备优化；视频 token 压缩效率高 | **最稳**；Q4 档约 1 GB 级 |
| **`lfm3-omni`** | 2026-10（Liquid AI） | 2.17B | 多模态（全模态） | **视频（含音轨）+ 音频 → 文本 / 语音** | **同时看和听**视频，2 fps 抽帧 + 音频；32K 上下文；多语言 | **可行**；2.4 GB，8GB 余量充足 |
| **`qwen3-vl`**（2b/4b/8b） | 2025-10（Alibaba） | 2B–235B | 多模态 | **图像 / 视频帧 → 文本** | 长视频理解（2 小时级）、空间感知、视觉识别、thinking | **4b 最稳（3.3 GB）**；8b 边缘（6.2 GB） |
| **`qwen3.5`**（0.8b–9b 等小尺寸） | 2026-02/03（Alibaba） | 0.8B–397B | 多模态（原生） | **图像 / 视频帧 → 文本** | 原生早期融合，无独立 VL 变体；3D 卷积捕捉视频运动 | **0.8b/2b/4b 均可行**；9b 需控上下文 |
| **`gemma4`**（E2B/E4B/12B/26B/31B） | 2026-04（Google） | 2B–31B | 多模态 | **图像 / 视频帧 → 文本**（E2B/E4B 另支持音频） | 全系支持视频输入；OCR、图表理解强；encoder-free 架构 | **E2B/E4B 可行**；12B 需 offload |
| **`qwen3.8`**（27b） | 约 2026-12 | 27B | 多模态 | **图像 / 视频帧 → 文本** | 长程 agentic 任务 + 视觉 | 本地 8GB **不可行**，仅云/大显存 |
| **`qwen3.6`**（27b/35b） | 约 2026-10 | 27B/35B | 多模态 | **图像 / 视频帧 → 文本** | agentic coding + thinking + 视觉 | 本地 8GB **不可行** |
| **`qwen3.8-flash-next`** | 约 2026-11 | 125B-A6B | 多模态 | **图像 / 视频帧 → 文本** | 实验性 Qwen4 架构预览 | **不可行**（120 GB 级） |
| **`minicpm-v4.5`** | 约 2026 中 | 8B | 多模态 | **图像 / 高 FPS 视频 → 文本** | 单图、多图、**高帧率视频理解** | 8B Q4 约 5–6 GB，**边缘可行** |
| **`minicpm-v`**（8b） | 较早 | 8B | 多模态 | **图像 / 视频帧 → 文本** | 视觉语言理解 | 已有 `minicpm-v:8b`，8GB 可行 |
| **`qwen2.5vl`**（3b/7b/32b/72b） | 较早 | 3B–72B | 多模态 | **图像 / 视频帧 → 文本** | 视觉语言旗舰 | 3b 轻量，7b 边缘，32b+ 不可行 |
| **`llava`**（7b/13b/34b） | 较早 | 7B–34B | 多模态 | **图像 → 文本**（多图帧可模拟视频） | 通用视觉理解，非视频原生 | 7b 可行，13b+ 边缘/不可行 |
| **`llava-llama3`**（8b） | 较早 | 8B | 多模态 | **图像 → 文本** | LLaVA on Llama 3，基准提升 | 8GB 边缘可行 |
| **`llava-phi3`**（3.8b） | 较早 | 3.8B | 多模态 | **图像 → 文本** | 轻量 LLaVA | **8GB 轻松** |
| **`bakllava`**（7b） | 较早 | 7B | 多模态 | **图像 → 文本** | Mistral + LLaVA | 8GB 可行 |
| **`moondream`**（1.8b） | 较早 | 1.8B | 多模态 | **图像 → 文本** | 边缘设备高效视觉 | **极轻** |
| **`deepseek-ocr`**（3b） | 较早 | 3B | 多模态 | **图像（文档）→ 文本** | token 高效 OCR【文件】 | **8GB 轻松** |
| **`glm-ocr`** | 约 2026-10 | 未明确 | 多模态 | **图像（文档）→ 文本** | 复杂文档 OCR | 参数未明，需实测 |
| **`granite3.2-vision`**（2b） | 较早 | 2B | 多模态 | **图像（文档/图表）→ 文本** | 表格、图表、信息图提取 | **8GB 轻松** |
| **`qwen3.8-flash-next` / `qwen3.6` / `qwen3.8`** | 2026 末 | 大 | 多模态 | 图像/视频 → 文本 | 同上，但**均需大显存或云** | 本地 8GB 不可行 |

**关于 `hy4`**：腾讯 770B MoE（49B 激活），1M 上下文，**支持图像和视频理解**，但 Ollama 标签是 `hy4:cloud`，**仅云、不本地**。它不是 8GB 本地可跑的模型，在你的部署体系中应排除在本地候选之外。

---

### 二、纯文本 LLM（文本 → 文本）

| 模型 | 发布时间 | 参数规模 | 类型 | 用途 | 擅长 |
|---|---|---|---|---|---|
| `llama3.1` | 2024-07 | 8B/70B/405B | 纯 LLM | 文本→文本 | 通用对话、工具调用、长上下文 |
| `llama3.2` | 2024-09 | 1B/3B | 纯 LLM | 文本→文本 | 轻量端侧、工具调用 |
| `llama3` / `llama3.3` | 2024 | 8B–70B | 纯 LLM | 文本→文本 | 通用 |
| `qwen2.5` | 2024 | 0.5B–72B | 纯 LLM | 文本→文本 | 中文、工具调用、长上下文 |
| `qwen3` | 2025 | 0.6B–235B | 纯 LLM（含 thinking） | 文本→文本 | 推理、工具调用、MoE 效率 |
| `deepseek-r1` | 2025 | 1.5B–671B | 纯 LLM（thinking） | 文本→文本 | 数学、推理、思维链 |
| `deepseek-v3` / `v3.1` | 2024–2025 | 671B MoE | 纯 LLM | 文本→文本 | 强推理、通用 |
| `gemma2` / `gemma3` | 2024–2025 | 2B–27B | 纯 LLM（gemma3 部分 vision） | 文本→文本 | 高效通用 |
| `mistral` / `mixtral` | 较早 | 7B / 8×7B / 8×22B | 纯 LLM | 文本→文本 | 通用、MoE |
| `phi3` / `phi4` / `phi4-mini` | 2024–2025 | 3.8B–14B | 纯 LLM | 文本→文本 | 轻量推理、数学、函数调用 |
| `codellama` / `qwen2.5-coder` / `deepseek-coder-v2` / `starcoder2` | 较早 | 7B–236B | 纯 LLM（代码） | 文本→代码 | **编程、代码补全、代码推理** |
| `qwen3-coder` / `qwen3-coder-next` | 2025–2026 | 30B–480B | 纯 LLM（代码） | 文本→代码 | **Agentic coding** |
| `devstral` / `devstral-small-2` | 2025–2026 | 24B | 纯 LLM（部分 vision） | 文本→代码 | **代码库探索、软件工程 Agent** |
| `glm4` / `glm-4.7-flash` | 较早 | 9B / 30B 级 | 纯 LLM | 文本→文本 | 多语言、通用 |
| `command-r` / `command-r-plus` / `command-a` | 2024–2025 | 35B–111B | 纯 LLM | 文本→文本 | 长上下文、RAG、企业场景 |
| `yi` / `yi-coder` | 较早 | 6B–34B | 纯 LLM | 文本→文本 / 代码 | 双语、代码 |
| `internlm2` | 较早 | 1.8B–20B | 纯 LLM | 文本→文本 | 推理 |
| `olmo2` / `olmo-3` | 2025 | 7B–32B | 纯 LLM | 文本→文本 | 完全开放、科研 |
| `falcon3` / `falcon2` | 较早 | 1B–11B | 纯 LLM | 文本→文本 | 科学、数学、编程 |
| `granite3.x` / `granite4.x` | 2025–2026 | 2B–34B | 纯 LLM | 文本→文本 | 企业 RAG、工具调用、结构化 JSON |
| `hermes3` | 较早 | 3B–405B | 纯 LLM | 文本→文本 | 通用、工具调用 |
| `dolphin3` / `dolphin-llama3` / `dolphin-mixtral` | 较早 | 8B–8×22B | 纯 LLM | 文本→文本 | 无审查、通用、编码 |
| `wizardlm2` / `wizardcoder` / `magicoder` | 较早 | 7B–8×22B | 纯 LLM | 文本→文本 / 代码 | 通用 / 编程 |
| `openchat` / `zephyr` / `neural-chat` / `starling-lm` | 较早 | 7B | 纯 LLM | 文本→文本 | 对话 |
| `solar` / `solar-pro` | 较早 | 10.7B / 22B | 纯 LLM | 文本→文本 | 单轮对话 / 通用 |
| `aya` / `aya-expanse` | 较早 | 8B–35B | 纯 LLM | 文本→文本 | **多语言（23 种）** |
| `tinyllama` / `smollm2` / `smollm` | 较早 | 135M–1.7B | 纯 LLM | 文本→文本 | 极轻量端侧 |
| `stablelm2` / `stable-code` | 较早 | 1.6B–12B | 纯 LLM | 文本→文本 / 代码 | 通用 / 代码 |
| `nexusraven` / `firefunction-v2` / `functiongemma` | 较早 | 13B / 70B / 270M | 纯 LLM（工具） | 文本→函数调用 | **函数调用 / 工具使用** |
| `wizard-math` / `mathstral` / `qwen2-math` | 较早 | 7B–72B | 纯 LLM | 文本→数学 | **数学推理** |
| `meditron` / `medllama2` / `medgemma` | 较早–2025 | 7B–70B | 纯 LLM / 多模态（medgemma） | 文本 / 医学图像 → 文本 | **医疗问答、医学图像理解** |
| `llama-guard3` / `shieldgemma` / `granite3-guardian` | 较早 | 1B–27B | 纯 LLM（安全） | 文本→安全分类 | **内容安全分类** |
| `reader-lm` | 较早 | 0.5B–1.5B | 纯 LLM | HTML→Markdown | **内容转换** |
| `sqlcoder` / `duckdb-nsql` | 较早 | 7B / 15B | 纯 LLM | 文本→SQL | **Text-to-SQL** |
| `nuextract` | 较早 | 3.8B | 纯 LLM | 文本→结构化 | **信息抽取** |
| `bespoke-minicheck` | 较早 | 7B | 纯 LLM | 文本→事实核查 | **事实核查** |
| `marco-o1` / `openthinker` / `cogito` / `cogito-2.1` | 2025 | 7B–671B | 纯 LLM（thinking） | 文本→文本 | **推理** |
| `exaone` / `exaone3.5` / `exaone-deep` | 较早 | 2.4B–32B | 纯 LLM | 文本→文本 | 双语、推理、数学 |
| `rnj-1` | 约 2026 | 8B | 纯 LLM | 文本→代码/STEM | **代码与 STEM** |
| `lfm2` / `lfm2.5` / `lfm3` | 2025–2026 | 1.2B–24B | 纯 LLM | 文本→文本 | **端侧、工具调用** |
| `nemotron` / `nemotron-3-nano` / `nemotron-3-super` / `nemotron-3.5-lightning` | 2025–2026 | 4B–120B | 纯 LLM / 部分 vision | 文本→文本 | 通用 / Agentic |
| `granite3.1-moe` / `granite3-moe` | 较早 | 1B–3B MoE | 纯 LLM | 文本→文本 | 低延迟 MoE |
| `falcon` / `falcon2` / `falcon3` | 较早 | 7B–180B | 纯 LLM | 文本→文本 | 通用 |
| `vicuna` / `wizard-vicuna` / `open-orca-platypus2` / `notus` / `notux` / `everythinglm` / `megadolphin` / `goliath` / `alfred` / `samantha-mistral` / `dolphin-mistral` / `dolphin-phi` / `orca-mini` / `orca2` / `stable-beluga` / `wizardlm` / `wizardlm-uncensored` / `codebooga` / `codeup` / `meditron` 等 | 较早 | 1.1B–120B | 纯 LLM / 部分代码 | 文本→文本 | 通用 / 对话 / 代码 / 角色扮演等 |

---

### 三、嵌入 / 检索模型（文本或图文 → 向量）

| 模型 | 参数规模 | 类型 | 用途 | 擅长 |
|---|---|---|---|---|
| `nomic-embed-text` / `nomic-embed-text-v2-moe` | 约 137M / MoE | 嵌入 | 文本→向量 | 通用嵌入、多语言检索 |
| `mxbai-embed-large` | 335M | 嵌入 | 文本→向量 | 高性能检索 |
| `bge-m3` / `bge-large` | 567M / 335M | 嵌入 | 文本→向量 | 多语言、多粒度 |
| `all-minilm` | 22M/33M | 嵌入 | 文本→向量 | 极轻量 |
| `snowflake-arctic-embed` / `arctic-embed2` | 22M–568M | 嵌入 | 文本→向量 | 检索优化 |
| `paraphrase-multilingual` | 278M | 嵌入 | 文本→向量 | 语义相似度、聚类 |
| `qwen3-embedding` | 0.6B–8B | 嵌入 | 文本→向量 | 多尺寸嵌入 |
| `embeddinggemma` / `embeddinggemma-2` / `embeddinggemma-biomed` | 270M–740M | 嵌入（多模态/生物医学） | 文本 / 图像 → 向量 | 多模态嵌入、生物医学 |
| `granite-embedding` | 30M/278M | 嵌入 | 文本→向量 | 企业检索 |
| `laya` | 421M | 决策/嵌入 | 文本→决策 | 分类 |

---

### 四、决策 / 分类模型（文本或图文 → 分类/打分）

| 模型 | 参数规模 | 类型 | 用途 | 擅长 |
|---|---|---|---|---|
| `d3` / `d3.1-nano` | 2B–27B / 2.2B | 多模态决策 | 文本+图像→评分/选择 | 分类、打分、是/否 |
| `tev1` | 0.8B/4B | 决策 | 文本→分类 | 快速分类 |
| `clef` / `clef-flash` / `clef-2` | 9B–27B | 多模态决策 | 文本+图像→决策 | 结构化决策 |
| `d1` / `d1-omni` | 2B–3B / 600M | 决策（多模态） | 文本/图像/音频→决策 | 端侧决策 |
| `nimble` / `nimble-v3` | 9B | 决策 | 文本→分类/打分 | 快速分类 |
| `strands-decider` | 2B | 决策 | 文本→分类 | 路由、分类 |
| `nemotron-3.5-decision` | 8B | 决策 | 文本→选择/概率 | 决策 |
| `pplx-decider` / `pplx-decider-flash` | 27B / 4B | 多模态决策 | 文本+图像→决策 | 决策 |
| `autotrust-jev` | 9B/35B | 多模态决策 | 文本+图像→信任评分 | 信任评估 |
| `kev` | 未明确 | 决策 | 文本→结构化评分 | 单次前向打分 |

---

### 五、云模型 / 仅云（不在 8GB 本地候选内）

| 模型 | 发布时间 | 参数规模 | 类型 | 用途 | 备注 |
|---|---|---|---|---|---|
| `hy4` | 2026-11 | 770B MoE（49B 激活） | 多模态 | 图像 / 视频 → 文本；编码、办公、科研 | **仅云**，1M 上下文 |
| `glm-5.3` / `glm-5.3-flash` / `glm-5.4` / `glm-5.2` | 2025–2026 | 大 | 多模态 / 纯 LLM | 文本/图像 → 文本 | **仅云** |
| `minimax-m3` / `minimax-m3.1-flash` | 2026 | 大 | 多模态 | 文本/图像 → 文本 | **仅云** |
| `kimi-k2.6` / `kimi-k2.7-code` / `kimi-k3` / `kimi-k3.1-pro` | 2025–2026 | 大 | 多模态 / 代码 | 文本/图像 → 文本 | **仅云** |
| `gpt-oss` / `gpt-oss-safeguard` | 2025 | 20B/120B | 纯 LLM | 文本→文本 | 云 / 大显存 |
| `deepseek-v4-pro` / `v4.1-flash` | 2026 | 大 MoE | 多模态 / 纯 LLM | 文本/图像 → 文本 | **仅云** |
| `mistral-large-4` / `mistral-5-flash` / `mistral-5-nano` / `mistral-medium-3.5` | 2026 | 大 MoE | 多模态 / 纯 LLM | 文本/图像 → 文本 | **仅云** |
| `inkling-2-small` / `inkling-2-mini` / `muse-glimmer` / `muse-glimmer-1.5` / `muse-spark-open` | 2026 | 大 | 多模态 | 文本/图像 → 文本 | **仅云 / 大显存** |
| `nemotron-3-ultra` / `nemotron-3.5-super` | 2026 | 120B | 多模态 | 文本/图像 → 文本 | **仅云 / 大显存** |
| `laguna-s-2.1` / `laguna-xs-2.1` / `laguna-xs.2` / `flint` / `flint-1.1` / `ripple-preview` / `ergo` / `beam` / `north-mini-code-1.0` / `devstral-2` | 2026 | 大 | 纯 LLM / 代码 | 文本→文本 | **云 / 大显存** |
| `mimo-v2.6` / `mimo-v2.6-flash` / `mimo-v2.6-pro` / `hy4` 等 | 2026 | 大 MoE | 多模态 | 图像 / 视频 → 文本 | **云 / 大显存** |

---

### 六、对你 8GB 配置的直接结论

**本地可跑、且真正具备“视频帧 → 文本”能力的 Ollama 模型，按优先级排序：**

1. **`minicpm-v4.6`**（1.3B）：8GB 最稳，Q4 约 1 GB 级，视频理解能力明确。
2. **`lfm3-omni`**（2.17B）：唯一能同时处理**视频 + 音轨**的本地选项，2.4 GB，8GB 余量充足。
3. **`qwen3-vl:4b`**（3.3 GB）：通用视觉理解最强的小尺寸，视频帧推理已验证可用。
4. **`qwen3.5` 小尺寸（0.8b/2b/4b）**：原生多模态，早期融合，视频理解能力随尺寸递增。
5. **`gemma4` E2B/E4B**：全系支持视频输入，E2B/E4B 还支持音频，8GB 可行。
6. **`minicpm-v:8b` / `minicpm-v4.5` / `qwen2.5vl:7b` / `llava:7b` / `InternVL3:8b`**：8B 级，Q4 约 5–6 GB，**边缘可行但需控帧数和上下文**。

**明确排除在本地之外的：** `hy4`（仅云）、所有 27B+ 的 Qwen3.6/3.8、GLM-5.x 云模型、Kimi K3 云模型、MiniMax 云模型、Mistral Large 4 等。它们虽然能力强，但不满足你“8GB 本地可跑”的前提。

**生成类任务（文生视频/文生图）在 Ollama 官方库中目前没有可用模型**，仍然需要走你之前讨论的 llama.cpp + GGUF 扩散模型路径（Wan 2.1 1.3B、LTX-Video 2B 等），不在本表范围内。