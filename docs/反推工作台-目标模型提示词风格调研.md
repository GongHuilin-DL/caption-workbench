# 反推工作台 · 目标模型提示词风格调研（文生图/图生图/文生视频/图生视频）

> 配套 `反推工作台-后续演进设计方案-v3.md`。回答两个补充需求：图像反推提示语再送 LLM，
> 生成主流 T2I/I2I 模型所需提示词风格；视频反推提示语再送 LLM，生成主流 T2V/I2V
> 模型所需提示词风格。本文件是**事实底座**：模型族清单、提示词语言/结构/长度/语法/
> 负向规则/参数耦合、跨族规律、字段映射依据、模板清单建议、帮助文案事实点。
>
> 口径说明：标「官方」= 拿到模型卡 / 官方文档 / 官方仓库口径；标「社区 / 第三方」=
> 社区指南或聚合站，需真机验证；标「未核实」= 本轮未取得一手材料，不给精确默认值。
> 用户点名的 "MiniMax H3" 存在歧义，见 §4.1，方案按「两个模板并存」处理。

---

## 0. 五条决定性结论

1. **三代语法分水岭**：标签串（SD1.5/2.x/SDXL + Pony/Illustrious/NoobAI）、
   自然语言（SD3/3.5、Flux、Z-Image、Kling、Sora）、结构化中文字段
   （Qwen-Image 2.0、Wan2.7 图像侧）。**模板应按语法族分流，不按厂商分流**。
2. **负向提示词正在退出主流**：Flux.2 / FLUX 3 Image 官方明确不支持负向字段；
   Z-Image-Turbo 为 CFG=0 蒸馏、不需要负向；仅 SD 系与 Qwen-Image 保留
   （Qwen-Image negative 上限 500 字符）。模板 `negative` 字段必须**按族可空**。
3. **SD 专属语法跨族是头号误配源**：`(word:1.2)`、`[word]`、`AND`、`BREAK`
   是 A1111/ComfyUI 的 CLIP 层语法；Flux/SD3 的 T5 分支会**剥离 BREAK 并告警**，
   括号权重需后端显式开启且开启后丢弃 negative_prompt。反推 raw 带括号时，
   进 Flux/Qwen/Wan 模板前必须转义或还原成自然语言。
4. **视频公共骨架**：镜头标签 + 主体 + 动作过程 + 场景动态 + 镜头运动（+ 风格）；
   Wan2.2、Kling、HunyuanVideo 1.5 三份官方指南用词不同但字段一致。
   **I2V 只写动态**（首帧已定画面），Wan2.2 建议 ≤100 词。normalized 层必须把
   `camera / motion / time / transition / audio / references` 拆成独立字段。
5. **"MiniMax H3" 不是 Hailuo 简称**：检索到 MiniMax H3 是 2026-07-31 发布的
   通用全模态生成模型（文本/图/视频/音频统一理解，最高 15s 2K），
   Hailuo 01/02 是前两代专用视频模型。方案按 `minimax_h3` 与 `hailuo02` 两个模板
   并存处理，待用户确认具体所指后合并或改名。

---

## 1. 图像侧（T2I / I2I）模型族速查

| 族 / 版本 | 语言 | 典型结构 | 长度 | 特殊语法 | 负向 | 参数耦合 | 核实度 |
|---|---|---|---|---|---|---|---|
| SD 1.5 / 2.x | 英文为主 | 逗号标签串：画质词+主体+细节+环境+光线+镜头 | CLIP 77 token/段，靠 BREAK 分段 | `(w)`≈×1.1、`((w))`≈×1.21、`(w:1.5)`、`[w]`≈÷1.1、AND、BREAK（全大写独立词） | 标配，可加权 | CFG≈7、CLIP skip 1–2、steps 20–30、512×512 | 官方语法 + 社区 |
| SDXL / SDXL-Turbo | 英文 | 同上，双文本编码器 CLIP-L + CLIP-G | 77 token/段，BREAK 双路生效 | 同 SD1.5；pooled 分支不加权 | 标配 | 1024×1024；Turbo 少步 + CFG≈1 | 官方+社区 |
| SD 3 / 3.5 | 英 / 中英 | **自然语言句子**，可引号内写字、可"左猫右狗"定位 | T5 原生长上下文，BREAK 被剥离 | 括号权重作用于 T5 hidden；pooled 不加权 | 仍可用，权重下降 | CFG 较低（3.5 约 3–4，需真机核） | 官方+社区 |
| Flux.1 [dev]/[schnell]/[pro] | 英为主，中文可用 | 自然语言长描述，"说人话、正面写、重要前置" | dev 支持长提示 | **不支持负向**；括号权重仅后端显式开启才解析 | 无（改正向描述） | schnell/pro 走 guidance 蒸馏；dev 可 CFG | 官方+社区 |
| Flux.1 Kontext | 英/中 | **编辑指令句**：动作动词 + 改动目标 + 保留项；文字加引号 | 约 512 token ≈ 350 英文词 | 多图引用按输入顺序；无权重括号惯例 | 无 | 单次单改更稳 | 官方口径+第三方 |
| Flux.2 [pro]/[max]、FLUX 3 Image | 英文 | Subject + Action + Style + Context，**词序即优先级** | 短 10–30 / 中 30–80 / 长 80+ 词 | **无 negative_prompt、无 guidance、无 seed**；bbox 写提示末尾 `name[x1,y1,x2,y2]` | **明确不支持** | 无 CFG 概念 | 官方 |
| Z-Image / Z-Image-Turbo（通义） | **原生中英双语** | 正面自然语言：主体+镜头+光线+引号内文字 | 宣称 3000 字符窗口 | 双引号包目标文字；无权重括号惯例 | **不需要**（Turbo 8 步蒸馏、CFG=0） | CFG 1.0 / Shift 3–6 / 8–10 步（托管站口径） | 官方口径+第三方镜像，需真机核 |
| Qwen-Image / Edit / 2.0 / 3.0 | **中文优先** | 结构化中文 `画面主体:…;姿态:…;场景:…;光线:…;风格:…;文字:…` | text 上限 **1300 token**（超出截断）；negative 500 字符 | 引号包文字；多图按输入顺序引用；**括号权重未证实解析** | 保留但可空 | `prompt_extend` 默认 true | 官方 |
| Midjourney v6/v7/niji | 英文短语 | 短语描述 + **尾部 `--` 参数** | 未核实精确上限 | `--ar --s --c --no --seed --q --iw --sref --cref --oref --style raw --niji`、`word::2` 权重、v7 `::-0.5` 负权重 | 用 `--no` 而非负向框 | 参数即耦合，参数内不含标点 | 官方参数表 |
| Illustrious / Pony V6 / NoobAI（SDXL 动漫微调） | **英文 Danbooru 标签** | 评分词+人数+角色+服装+姿势+场景+风格；**Pony 评分链前置，Illustrious/NoobAI 质量词后置** | 标签串 | score 链、`source_anime`、`rating_safe` 等训练控制标签 | 标签式负向 | 同 SDXL | 社区 |
| Wan 图像（wan2.7 文生图 / 图像编辑） | 中英双语 | 基础式 `主体+情境+风格`；进阶式 `+镜头+氛围+细节`；结构化清单式 | 未核实 | `prompt_extend` 默认 true；支持负向 | 有 | 与视频侧共用词表 | 官方 |
| OmniGen / FLUX.1 Redux | 英文 | Redux 为**无文本**图像变体（仅图 + 比例 + seed） | — | 无 | 无 | 无 | 第三方 |
| DALL·E 3 / GPT Image | 英/中 | 纯自然语言句子 | 未核实 | 无权重语法 | 无 | 无 | 通用认知，未核实 |
| Kolors / HunyuanDiT / HunyuanImage | 中英 | 自然语言，中文友好 | 未核实 | 未核实 | 未核实 | 未核实 | 未核实 |
| CogView3/4、GLM-Image | 中文 | 未核实 | 未核实 | 未核实 | 未核实 | 未核实 | 未核实 |
| PixArt-α/Σ、Playground v2.5、HiDream、Chroma | 英文 | 自然语言 / 混合 | 未核实 | 未核实 | 未核实 | 未核实 | 未核实 |
| Ideogram、Recraft、Imagen、Seedream | 英/多语 | 自然语言 + 引号文字 | 未核实 | 未核实 | 未核实 | 未核实 | 未核实 |
| Nano Banana / Gemini 图像 | 中英 | 对话式自然语言 + 多图引用 | 未核实 | 未核实 | 未核实 | 未核实 | 未核实 |

### 1.1 图像侧语法族

| 族 ID | 成员 | 渲染要点 |
|---|---|---|
| `tag_sd` | SD1.5/2.x/SDXL、动漫 SDXL 微调 | 逗号标签、权重括号、BREAK 分段、负向标配、质量词/LoRA 触发词位置敏感 |
| `nl_sd3_flux` | SD3/3.5、Flux 全系、Z-Image | 通顺自然语言，关键信息前置，词序即优先级，负向改正向 |
| `struct_qwen` | Qwen-Image 2.0/3.0、Wan 图像进阶清单 | 中文「字段:值」结构 + 引号文字 |
| `param_mj` | Midjourney v6/v7/niji | 短语 + 尾部参数，`::` 权重，`--no` 代负向 |
| `nl_plain` | DALL·E/GPT Image、Ideogram、Imagen、Seedream 等 | 纯自然语言、无权重、无负向 |

---

## 2. 视频侧（T2V / I2V）模型族速查

| 族 / 版本 | 语言 | 结构 | 长度 | 镜头/运动语法 | 负向 | 时长/分辨率 | 核实度 |
|---|---|---|---|---|---|---|---|
| Wan2.1（T2V/I2V） | **中英双语**（UMT5 多语编码） | 主体+动作+场景+镜头+光线+风格 | 未核实 | 景别/视角/构图/光源词表 | 支持 negative_prompt | 未核实 | 官方仓库口径+第三方 |
| Wan2.2（T2V/I2V/TI2V-5B） | 英（推荐 60–200 词，上限约 350 词）；I2V ≤100 词 | **≤4 个电影感标签 + 主体(外观/表情/姿势) + 动作(从头到尾) + 背景(有动态元素)** | T2V 60–200 词 | 景别/时段/光源/方向/色调/构图标签；pan/tilt/tracking/orbit（环绕建议 ≤45°）；不支持角色引用、尾帧、@handle | 平台默认附加避免清单（俗艳、过曝、静止、模糊、字幕等） | 无声视频，不写声音 | 官方仓库+第三方指南 |
| Wan2.5 / 2.6 / 2.7 | 中英 | **参考指代 + 动作 + 情境 + 台词(可选) + BGM(可选)**；参考用"图n/视频n" | 未核实 | 台词 `xx说:"xxx"` 锁定；不想要台词写"无台词"；**wan2.7 起废弃 shot_type**，改"产生单镜头 / Generate single shot" | 未核实 | 参考图/视频最多多份 | 官方 |
| MiniMax **H3**（全模态） | 中英 | **自然语言描述参考关系**：点名"参考视频1的镜头运动，让图2人物唱歌，歌声参考音频3" | 未核实 | 支持 V2V Motion Transfer；原生双声道音视频 | 未核实 | 4–15s，768P / 2K（H3 Max 5–15s 最高 1080P 带音频） | 官方博客 |
| Hailuo 01 / 02 / 02 Pro | 中英 | 主体+动作+镜头运动+光线+声音线索 | 未核实 | **方括号运镜指令** `[Push in]` `[Pull out]` `[Pan left]` `[Tracking shot]` `[Static shot]` 等；单括号单动作，同括号内逗号=同时执行 | 未核实 | Hailuo 02 Pro 1080p/6s | 官方产品页 + 官方运镜 cheat sheet |
| 即梦 / Seedance（2.0/2.5） | 中英 | **@ 引用语法**：`@Image1` 首帧、`@Video1` 运动、`@Audio1` 声音；最多 12 参考 | 未核实 | 引用即角色分工；画面与声音同 pass 生成；I2V 运动提示建议 ≤20 词 | 未核实 | 480P–4K，4–15s | 官方产品页 + 官方提示词指南 |
| 可灵 Kling（2.0） | 中英 | `主体 + 主体运动 + 场景 + (镜头语言 + 光线 + 氛围)` | 短提示（<50 词）通常优于长提示 | **镜头语言（景别/景深）与镜头运动控制需区分**；支持多机位分屏写法 | 未核实 | 5s/10s，16:9/9:16/1:1 | 官方 |
| HunyuanVideo / I2V / 1.5 | **中英双语** | T2V `主体+运动+场景+[景别]+[运镜]+[光线]+[风格]+[氛围]`；I2V `主体运动+场景运动+[运镜]` | 未核实 | 运镜词表：上下左右移动、推拉、俯仰、环绕、360°、跟随、静止；引号内渲染中英文字 | 未核实 | 16:9/4:3/1:1/3:4/9:16 | 官方手册 |
| Sora / Sora 2 | 英/中 | 长段落自然语言叙事 | 可到分钟级 | 无显式词表 | 无 | 初版最长约 1 分钟 | 官方页（无 prompt guide） |
| Veo 2 / 3 | 英/中 | 自然语言 + 镜头/音频描述 | 未核实 | 推拉摇移等自然语言描述 | 未核实 | 未核实 | 第三方居多 |
| CogVideoX（智谱） | 中文 | T2V `主体(描述),游走…(环境),表情(氛围)`；I2V `主体(背景)+运动描述` | I2V 6s | "由远到近"等中文镜头语言 | 未核实 | I2V 6s，建议 3:2 PNG/JPEG ≤5MB | 官方 |
| Runway Gen-3/Gen-4、Luma、Pika | 英文 | 自然语言（+ 镜头运动 / 特效指令） | 未核实 | 未核实 | 未核实 | 未核实 | 未核实 |
| LTX-Video、CogVideoX、Mochi-1、AnimateDiff、SVD | 英文为主 | 短动作描述 | 未核实 | 运动模块控制 | 未核实 | 短片段 | 未核实 |
| SkyReels-V2、Vidu、PixVerse、Genmo、Haiper、Step-Video | 未核实 | 未核实 | 未核实 | 未核实 | 未核实 | 未核实 | 未核实 |
| Wan VACE / Wan-Animate | 中英 | 参考图 + 动作/pose 驱动 | 未核实 | 姿态/参考驱动 | 未核实 | 未核实 | 未核实 |

### 2.1 视频侧公共骨架与 I2V 分支

```
T2V: camera_tags + subject(含外观/表情/姿势) + action_process(从头到尾)
     + scene(含动态元素) + camera_motion + lighting/style [+ audio 若模型支持]
I2V: motion_subject + motion_scene + camera_motion + 约束(保持不变的内容)
     —— 丢弃 subject_details / scene（首帧已定），长度压到 T2V 一半以内
```

三份官方指南（Wan2.2、Kling、HunyuanVideo 1.5）用词不同但字段一致；
**动作必须描述过程**，静态标签串当视频提示会输出几乎静止的画面。

### 2.2 镜头运动词表来源

- Hailuo Director 模型官方 cheat sheet：方括号语法，15 个命令
  （Push in / Pull out / Zoom in / Zoom out / Pan left/right / Tilt up/down /
  Truck left/right / Pedestal up/down / Tracking shot / Shake / Static shot）；
  单括号单动作，同括号内逗号表示同时执行。
- Wan2.2 官方：景别/时段/光源/方向/色调/构图标签 + pan/tilt/tracking/orbit，
  环绕 ≤45°；官方教程给出光源类型、光线类型、景别、视角、构图、色调、运镜等
  完整中文词表（日光/人工光/月光/实用光/火光/荧光/阴天光/混合光/晴天光、
  柔光/硬光/高对比度/侧光/底光/低对比度/边缘光/剪影等）。
- HunyuanVideo 1.5 官方手册：上下左右移动、推拉、俯仰、环绕、360°、跟随、静止。
- 通用社区指南：推近/拉远/环绕/侧向/垂直/无运动/手持/航拍 8 类短语。

**模板词表应直接从官方指南抽取，不自造**。

### 2.3 参考引用语法（各厂不同，不能共用）

| 族 | 语法 | 说明 |
|---|---|---|
| Wan2.6/2.7 | "图n" / "视频n" | 按输入顺序编号；台词 `xx说:"xxx"` |
| 即梦 Seedance | `@Image1` / `@Video1` / `@Audio1` | 最多 12 参考；引用即角色分工 |
| MiniMax H3 | 自然语言点名「参考视频1的镜头运动、图2人物、音频3声音」 | 全模态上下文 |
| Flux.1 Kontext / Qwen-Image-Edit | 按输入顺序引用各图 | 图像编辑类 |

---

## 3. 跨族规律与 LLM 加工契约

### 3.1 括号权重解析差异（校验器的直接依据）

| 后端 | `(w:1.2)` | `[w]` | BREAK | 备注 |
|---|---|---|---|---|
| SD1.5/2.1 | 作用于 CLIP-L hidden | ÷1.1 | 分段，每段 77 token | A1111 有归一化，ComfyUI 默认不归一 |
| SDXL | CLIP-L + CLIP-G 双路 | 同 | 双路分段，pooled 取 chunk0 | pooled 不加权 |
| Flux | 仅当 pipeline 开启 prompt_weighting，作用于 T5 hidden | 同 | **剥离并告警** | 开启权重后 negative_prompt 被丢弃 |
| SD3/3.5 | T5 hidden + 双 CLIP | 同 | 剥离并告警 | 同上 |
| Qwen-Image / Wan | 未证实解析 | 未证实 | 未证实 | **视为不解析**，需真机验证 |
| Midjourney | `word::2` 独立语法 | — | — | 参数写在提示末尾 |

### 3.2 负向提示词存废（模板 `negative_mode` 依据）

| 模式 | 族 |
|---|---|
| `required` 必填 | SD1.5/2.x/SDXL、动漫 SDXL 微调 |
| `optional` 保留但可空 | Qwen-Image 系列（negative 上限 500 字符）、Wan 图像 |
| `unsupported` 不支持/忽略 | Flux.1/Flux.2/FLUX 3、Z-Image-Turbo（CFG=0）、
SDXL-Turbo/Flux schnell 类（CFG=1 / guidance 蒸馏时负向无效）、
Kling/Wan2.2/Sora 等新视频模型（部分由服务端附加默认避免清单） |
| `param` 改用参数 | Midjourney 的 `--no` |

### 3.3 长度/截断（模板 `truncation` 依据）

Qwen-Image text 1300 token / negative 500 字符；Flux.1 Kontext 约 512 token
（≈350 英文词）；Z-Image 宣称 3000 字符；SD CLIP 77 token/段（靠 BREAK 扩展）；
Wan2.2 约 350 词上限、推荐 60–200 词、I2V ≤100 词；
Kling 短提示（<50 词）通常更好；即梦/万相 prompt 建议 ≤400 字、≤800 字；
Seedance I2V 运动提示建议 ≤20 词；Qwen-Image-3.0 宣称最高 4.5k tokens。
**超长静默截断是最隐蔽的失败**，校验器必须在提交前提示而非事后。

### 3.4 normalized fields 清单（字段映射的分类依据）

**图像共用**：`subject`、`subject_details`（外观/服装/表情）、`count`（1girl/2girls）、
`action_pose`、`scene`、`environment`、`lighting`、`atmosphere`、`style`、
`medium`（摄影/插画/3D）、`camera_shot`（景别）、`camera_angle`、`lens`、
`composition`、`color_palette`、`quality_tags`、`text_to_render`（引号文字）、
`negative`、`seed`、`aspect_ratio`、`lora_triggers`。

**视频追加**：`motion_subject`（主体动作过程，带"先…再…"时态）、`motion_scene`
（背景动态）、`camera_motion`（运镜）、`time`（时段/时长）、`transition`（转场）、
`audio`（台词/BGM/音效）、`references`（图n/视频n/@Image1 引用）、`first_frame`、
`last_frame`、`duration`、`fps`、`resolution`、`single_shot`。

### 3.5 字段映射规则（事实依据）

1. `quality_tags` / `lora_triggers` → 仅 `tag_sd` 与 `struct_qwen` 输出；
   Flux / Qwen-Image 2.0 归并为正向风格句。
2. `text_to_render` → 一律加**引号**（Flux.2、Qwen-Image、HunyuanVideo 中文引号、
   Wan 台词引号）；否则被当普通描述。
3. `camera_shot/angle/lens` → 标签族前置成逗号标签；自然语言族写成句子
   "low-angle medium shot"；Midjourney 转成 `--ar` 等参数。
4. `motion_subject + motion_scene` → 视频族必填；**I2V 模板只取这两个 +
   `camera_motion` + 约束**，丢弃 `subject_details`/`scene`。
5. `references` → 按族用"图n/视频n"或"@Image1"编号引用，
   编号按**上传顺序**而非提示词提及顺序。
6. `negative` → 按 §3.2 决定输出或置空。
7. `audio` → 仅音画同 pass 族（H3、Seedance、Wan2.6+ 台词）输出；
   Wan2.2 等无声模型忽略，模板应过滤并提示。

### 3.6 官方 prompt_extend 与外部 LLM 加工的关系

- 万相 T2I V2、Qwen-Image 系列提供 `prompt_extend`（**默认 true**），由平台侧
  LLM 扩写正向提示词；Kling、即梦亦有同类"提示词智能体"。
- 官方改写与模型版本、文本编码器强耦合，能用平台内部词表与训练分布；
  外部 LLM 改写可控、可版本化、可跨模型统一，但容易引入不被目标族解析的语法
  （典型：把 SD 括号带进 Flux）。
- 事实层面的取舍：把官方 `prompt_extend` 当作该平台的**默认后处理**，
  外部 LLM 加工定位为**跨模型归一与模板渲染层**；二者叠加时模板须记录
  "是否已 extend"，避免二次扩写导致语义漂移（判断而非官方结论）。

### 3.7 常见误配（可直接做成校验规则）

- 把 `(word:1.2)` / `[word]` / `BREAK` / `AND` 送进 Flux、Qwen-Image、Wan
  → 被剥离或当字面量。
- 把静态标签串当视频提示 → 输出几乎静止。
- 中文提示词送进只吃英文的模型（SD1.5/SDXL、动漫微调、Midjourney）→ 精度下降。
- 超长提示词静默截断（见 §3.3）。
- 在非 Midjourney 模型里写 `--ar` / `--s`。
- 给 Flux.2 / FLUX 3 传 negative_prompt / guidance / seed → 无此字段。
- 视频里写声音/对白但目标是 Wan2.2 这类无声模型 → 被忽略。
- 环绕运镜角度过大导致空间扭曲（Wan2.2 建议 ≤45°）。
- 矛盾风格（"照片级真实"+"卡通风格"）、主体过多、动作模糊、未指定镜头运动
  —— 社区指南列为四大高频错误。
- 图生视频提示词重新描述源图每个物体 → 冗余且易产生不一致；应只写运动与约束。

### 3.8 生态既有做法可借鉴

- **ComfyUI 工作流模板**：提示词与采样器/CFG/步数/LoRA 绑成工作流，即
  "模板 + 参数耦合"实践；可借鉴按族分工作流。
- **官方 prompt guide**：BFL（Flux.2/FLUX 3）、阿里云（Wan T2I/T2V）、
  Kling、HunyuanVideo、Midjourney 参数表、Hailuo 运镜 cheat sheet、
  Seedance 提示词指南是最权威词表来源。
- **LoRA 触发词 / 动漫评分链**：Civitai 卡片假设 `(word:1.2)`、`BREAK`、
  `<lora:...>` 可用；触发器应作为独立字段在 `tag_sd` 族前置；
  Pony 评分链前置、Illustrious/NoobAI 质量词后置，这类"位置即语义"约定
  要在模板版本里固化。

---

## 4. 名称歧义与需确认项

### 4.1 "MiniMax H3"

检索到的官方口径：MiniMax H3（2026-07-31 发布）为**通用全模态生成模型**，
支持文本/图像/视频/音频统一理解、原生双声道音视频、最高 15s 2K；
Hailuo 01/02 是前两代**专用视频模型**。若用户所说的"H3 系列"实际指
海螺/Hailuo 视频线（如 Hailuo 02 / 02 Pro 或 2.3），则两者模板需求不同：

| 候选 | 模板 | 关键差异 |
|---|---|---|
| MiniMax H3（全模态） | `minimax_h3` | 自然语言点名参考关系、V2V Motion Transfer、音画同 pass |
| Hailuo 02 / 02 Pro | `hailuo02` | 方括号运镜指令、1080p/6s、镜头运动词表 |

**方案按两个模板并存实现**，用户确认后合并或改名，不影响其它工作。

### 4.2 需真机验证清单（12 项）

1. Z-Image / Turbo 官方模型卡、文本编码器、CFG/steps 默认、是否真支持负向、
   3000 字符窗口。
2. Qwen-Image 是否解析 SD 式括号权重；结构化中文"字段:值"是官方推荐还是社区习惯。
3. SD3.5 官方推荐 CFG/steps 与中文支持度。
4. Flux.1 dev 的 CFG 与 negative 实际行为；Kontext 多图引用顺序在 ComfyUI/API 是否一致。
5. Wan2.1/2.2 官方 negative_prompt 默认内容；350 词上限与 I2V 100 词建议的真实表现。
6. MiniMax H3 的 API 提示词规范（负向、长度上限、镜头词表）。
7. Hailuo 02 / 02 Pro 时长分辨率矩阵。
8. Kling 提示词长度上限、是否支持负向。
9. Midjourney v7 `--motion`、负权重 `::-0.5` 的完整官方语义。
10. Kolors / HunyuanDiT / CogView / GLM-Image / PixArt / Playground / Ideogram /
    Recraft / Imagen / Seedream / Nano Banana / HiDream / Chroma / LTX-Video /
    Mochi / SVD / SkyReels / Vidu / PixVerse / Step-Video 的提示词规则。
11. 本地 8GB 显存上 Z-Image-Turbo、Wan2.2 TI2V-5B、Flux 量化版实跑配置与提示词长度上限。
12. Ollama / llama.cpp 小模型（qwen2.5vl:3b/7b、qwen2.5:7b、llama3.1:8b、
    qwen2.5-1.5b-q4）生成各族模板提示词的质量差异与最大可用长度。

---

## 5. 可扩展的目标风格模板清单建议

优先级：**P0** 用户点名且官方材料齐全；**P1** 主流且值得单独建模板；
**P2** 补充覆盖（多为未核实，先建占位模板 + `verified=unverified` 标记）。

### 5.1 图像侧

| 模板 ID | 族 | 任务 | 优先级 | 关键差异 |
|---|---|---|---|---|
| `sd15_tag` | SD1.5/2.x | T2I/I2I | P0 | 77token/BREAK/CLIP skip/负向标配 |
| `sdxl_tag` | SDXL/Turbo | T2I/I2I | P0 | 双编码器、pooled 不加权、Turbo CFG≈1 |
| `sd3_nl` | SD3/3.5 | T2I/I2I | P0 | T5 长上下文、BREAK 剥离 |
| `flux1_nl` | Flux.1 dev/schnell/pro | T2I/I2I | P0 | 词序即权重、无负向 |
| `flux_kontext_edit` | Flux.1 Kontext | I2I/编辑 | P0 | 动作动词+保留项、文字引号、512token |
| `flux2_nl` | Flux.2/FLUX 3 | T2I | P1 | 无 negative/guidance/seed + bbox |
| `zimage_turbo` | Z-Image-Turbo | T2I | P0 | 中文原生、8 步 CFG=0、无负向、引号文字 |
| `qwen_image_struct` | Qwen-Image 2.0/3.0 | T2I/I2I | P0 | 结构化中文、1300token、negative 可空 |
| `midjourney_param` | MJ v6/v7/niji | T2I | P1 | `--` 参数、`::` 权重 |
| `anime_sdxl_tag` | Pony/Illustrious/NoobAI | T2I | P1 | 位置敏感评分链、标签密度高 |
| `wan_image` | Wan2.7 文生图/编辑 | T2I/I2I | P1 | 中英双语、prompt_extend 默认 true |
| `dalle_nl` | DALL·E/GPT Image | T2I/I2I | P1 | 纯自然语言、无参数 |
| `nl_plain_generic` | Ideogram/Recraft/Imagen/Seedream/Nano Banana/HiDream/Chroma/PixArt/Playground | T2I | P2 | 自然语言占位，按真机验证结果细分 |
| `zh_nl_generic` | Kolors/HunyuanDiT/HunyuanImage/CogView/GLM-Image | T2I | P2 | 中文友好自然语言占位 |

### 5.2 视频侧

| 模板 ID | 族 | 任务 | 优先级 | 关键差异 |
|---|---|---|---|---|
| `wan_t2v` | Wan2.1/2.2 | T2V | P0 | ≤4 电影标签 + 动作过程、中英双语 |
| `wan_i2v` | Wan I2V/TI2V | I2V | P0 | 只写动态、≤100 词 |
| `wan_ref` | Wan2.6/2.7 | T2V/I2V | P1 | 图n/视频n 引用 + 台词/BGM、shot_type 废弃 |
| `minimax_h3` | MiniMax H3 | T2V/I2V/V2V | P0 | 全模态参考关系、音画同 pass |
| `hailuo02` | Hailuo 02/02 Pro | T2V/I2V | P1 | 方括号运镜指令、1080p/6s |
| `seedance_ref` | 即梦 Seedance 2.x | T2V/I2V | P1 | `@Image1/@Video1/@Audio1`、12 参考槽 |
| `kling_t2v` | Kling 2.x | T2V/I2V | P1 | 镜头语言 ≠ 镜头运动、短提示更优 |
| `hunyuan_t2v` | HunyuanVideo 1.5 | T2V/I2V | P1 | 官方运镜词表、双语引号渲染文字 |
| `cogvideo_zh` | CogVideoX | T2V/I2V | P2 | 中文短描述、6s/3:2 建议 |
| `veo_nl` | Veo 2/3 | T2V | P1 | 主流商用、无官方 guide，需真机校准 |
| `sora_nl` | Sora/Sora 2 | T2V | P2 | 长叙事、无显式词表 |
| `runway_luma_pika` | Runway/Luma/Pika | T2V/I2V | P2 | 长尾覆盖，未核实 |
| `ltx_mochi_svd` | LTX-Video/Mochi/SVD | T2V/I2V | P2 | 开源长尾，未核实 |
| `video_nl_generic` | SkyReels/Vidu/PixVerse/Genmo/Haiper/Step-Video | T2V/I2V | P2 | 公共骨架占位 |

### 5.3 模板记录建议补充的四个事实型字段

在 v2 已设计的「目标平台、语言、输入字段、渲染语法、示例、负向字段、版本号」之外：

| 字段 | 取值 | 依据 |
|---|---|---|
| `negative_mode` | required / optional / unsupported / param | §3.2 |
| `weight_syntax` | sd_brackets / mj_colons / none | §3.1 |
| `truncation` | token 或字符上限 | §3.3 |
| `grammar_family` + `task_type` | tag_sd/nl_sd3_flux/struct_qwen/param_mj/nl_plain/shot_motion + t2i/i2i/t2v/i2v | §1.1、§2.1 |

另建议 `verified`（official / community / unverified）、`support_audio`、
`reference_syntax`、`prompt_extend_policy`，用于校验器与帮助页联动。

---

## 6. 帮助提示文案可用的事实点

- Flux.2 / FLUX 3 Image 没有负向提示词字段，请把"不要什么"改写成"要什么"。
- Z-Image-Turbo 是 8 步 CFG=0 蒸馏模型，负向提示词无效，可留空。
- Qwen-Image 正向提示词上限 1300 token、负向 500 字符，超出会截断。
- Flux.1 Kontext 约 512 token（≈350 英文词），编辑指令一次只改一处更稳，改文字用引号。
- SD 的 `(word:1.2)`、`BREAK` 送进 Flux/SD3 会被剥离或忽略，建议先转自然语言。
- Wan2.2：开头最多 4 个电影感标签，动作写"从头到尾"，背景要有动态元素；
  I2V 只写动态、≤100 词。
- Wan2.7 起 shot_type 已废弃，想一镜到底请写"产生单镜头 / Generate single shot"。
- Kling 的"镜头语言"（景别/景深）与"镜头运动控制"是两回事，别混写。
- Hailuo Director 运镜用方括号命令 `[Push in]`、`[Tracking shot]`，
  单括号单动作，同括号内逗号表示同时执行。
- HunyuanVideo 1.5 支持中英文提示词，画面内文字用引号包裹。
- CogVideoX 图生视频建议 3:2、PNG/JPEG、≤5MB，输出 6 秒。
- MiniMax H3 是全模态模型，可在提示词里点名"参考视频1的运镜、图2的人物、音频3的声音"。
- 即梦 Seedance 用 `@Image1/@Video1/@Audio1` 分工，最多 12 个参考。
- Midjourney 参数写在提示词末尾，参数内不含标点；`--no` 代替负向框。
- 视频提示词常见错误：未指定镜头运动、矛盾风格、主体过多、动作模糊、忽略环境深度。
- 图生视频不要重新描述源图每个物体，只写运动、镜头与"保持不变"的约束。

---

## 7. 来源

| 主题 | 来源 |
|---|---|
| Qwen-Image API 长度与 negative / prompt_extend | https://help.aliyun.com/zh/document_detail/2976416.html |
| Qwen-Image 结构化中文与多图引用 | https://platform.qianwenai.com/docs/developer-guides/image-generation/image-editing |
| SD 权重括号语法 | https://blenderneko.github.io/ComfyUI-docs/Interface/Textprompts 、https://www.stablediffusion-cn.com/ai-js/26152.html |
| Flux/SD3 BREAK 剥离与权重实现 | diffusers / A1111 权重实现文档快照 |
| Flux.2 / FLUX 3 官方提示词指南 | https://docs.us.bfl.ai/guides/prompting_guide_flux2 、https://docs.us.bfl.ai/guides/prompting_unified_basics |
| Flux.1 Kontext 512 token | https://flux1.ai/zh-cn/flux-kontext |
| Z-Image-Turbo 双语/CFG=0/无负向 | https://z-image-turbo.com/comfyui-guide 、https://zimageturbo.ai/zh 、https://z-img.net/zh/models/z-image-turbo |
| Midjourney 参数表 | http://docs.midjourney.com/hc/en-us/articles/32859204029709 |
| 动漫微调评分链位置 | https://www.stablediffusion-cn.com/sd/sd-knowledge/27282.html |
| 万相 T2I prompt 公式与 prompt_extend | https://docs.modelstudio.console.alibabacloud.com/en/model-studio/text-to-image-prompt |
| Wan2.2 官方提示词指南 | https://wan2-1.com/blogs/wan-2-2-prompting-guide 、https://wan2-1.com/blogs/how-to-generate-ai-video |
| Wan2.2 官方中文教程（光源/景别/运镜词表） | https://mp.weixin.qq.com/s?__biz=MzkxMTYyMTAzNA==&mid=2247497083&idx=2 |
| Wan2.7 参考指代与 shot_type 废弃 | http://docs.modelstudio.console.alibabacloud.com/tc/model-studio/text-to-video-prompt |
| MiniMax H3 官方发布 | https://www.minimax.cn/blog/minimax-h3 、https://hailuoai.video/tools/minimax-h3-max |
| Hailuo 运镜 cheat sheet | https://hailuoai.video/pages/blog/camera-movement-prompt-cheatsheet |
| Hailuo 02 Pro | https://minimaxh3ai.io/zh/studio/text-to-video/hailuo-02-pro |
| Seedance 2.0 官方提示词指南 / @引用 | https://www.seedance.tv/blog/seedance-2-0-prompt 、https://hailuoai.video/tools/seedance-2-0 |
| Kling 官方提示词指南 | https://app.klingai.com/global/quickstart/text-to-video-prompt-guide |
| HunyuanVideo 1.5 Prompt Handbook | https://github.com/Tencent-Hunyuan/HunyuanVideo-1.5 |
| AI 视频提示词通用指南（镜头运动词表） | https://www.seedance.tv/zh/blog/ai-video-prompt-guide |
| CogVideoX 官方视频提示词实践 | https://docs.bigmodel.cn/cn/best-practice/prompt/video-prompt |
| Sora 长视频 | https://openai.com/index/video-generation-models-as-world-simulators/ |
| 万相文生视频 API / 即梦文生视频 API | https://help.aliyun.com/zh/document_detail/3030514.html 、https://www.volcengine.com/docs/3019/1863357 |
| ComfyUI KSampler 参数 | https://docs.comfy.ac.cn/built-in-nodes/sampling/ksampler |
| SD/Flux/Qwen-Image/Wan 语法差异 | https://www.stablediffusion-cn.com/sd/sd-use/544.html 、https://codingkit.com/zh/comfyui/prompts |
