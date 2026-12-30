# 反推工作台 · 后续演进设计方案 v3（目标风格模板体系补充）

> 本版在 v2 基础上补入用户本次两条补充需求：
> **① 图像反推提示语 → LLM → 主流文生图/图生图模型提示词风格**；
> **② 视频反推提示语 → LLM → 主流文生视频/图生视频模型提示词风格**。
> 并要求"再统计一些其它模型，尽量更多地支持"。
>
> 配套事实底座：`反推工作台-目标模型提示词风格调研.md`（约 40 个模型族速查 +
> 跨族规律 + 模板清单 + 帮助文案事实点）。参数配置部分见
> `反推工作台-参数配置调研与动态表单规范.md`。代码库仍保持 v19 不变。

---

## 0. 需求边界的准确理解

这两条需求**不是"再接一批生成模型到本地"**，而是：

```
反推结果（raw / normalized fields）
   → 送入 LLM（云 LLM 或本地 Ollama / llama.cpp）
   → 生成"目标生成模型能正确吃进去"的提示词
   → 交给已有的生成 Provider 提交（v2 M4/WP12 已设计）
```

也就是说，新增的是**目标风格模板体系 + LLM 加工契约 + 语法校验器**，
生成模型的实际运行仍走 v2 已设计的 `image_gen` / `video_gen` Provider
（云端异步任务 / 本地 ComfyUI）。因此不与"本地模型优先 Ollama / llama.cpp"
的总策略冲突，也不需要新增 conda 环境或本地显存预算。

用户点名的族已全部覆盖，并额外统计到约 40 个族：

| 侧 | 用户点名 | 本次补充统计（举例） |
|---|---|---|
| 图像 T2I/I2I | SD 系列、Flux 系列、Z-Image 系列 | SD3/3.5、Flux.1 Kontext、Flux.2/FLUX 3、Qwen-Image 全系、Midjourney v6/v7/niji、Pony/Illustrious/NoobAI、Wan 图像、DALL·E/GPT Image、Ideogram、Recraft、Imagen、Seedream、Nano Banana、HiDream、Chroma、PixArt、Playground、Kolors、HunyuanDiT/HunyuanImage、CogView/GLM-Image、OmniGen/FLUX.1 Redux |
| 视频 T2V/I2V | Wan 系列、MiniMax "H3" 系列 | Wan2.1/2.2/2.5/2.6/2.7、Hailuo 01/02/02 Pro、MiniMax H3 全模态、即梦/Seedance、可灵 Kling、HunyuanVideo 1.5、Sora/Sora 2、Veo 2/3、CogVideoX、Runway Gen-3/4、Luma、Pika、LTX-Video、Mochi-1、AnimateDiff/SVD、SkyReels-V2、Vidu、PixVerse、Genmo、Haiper、Step-Video、Wan VACE/Animate |

**一个待确认歧义**：检索到的官方口径里 `MiniMax H3` 是 2026-07-31 发布的
**通用全模态生成模型**（文本/图/视频/音频统一理解，最高 15s 2K），
而 Hailuo 01/02 是前两代**专用视频模型**；若用户所说"H3 系列"实际指海螺/Hailuo
视频线，两者模板需求不同。方案按 **`minimax_h3` 与 `hailuo02` 两个模板并存**实现，
确认后合并或改名，不阻塞其它工作。

---

## 1. 核心设计：按「语法族」分流，不按厂商分流

调研最关键的结论是**三代语法分水岭**：

| 语法族 | 成员 | 渲染要点 |
|---|---|---|
| `tag_sd` | SD1.5/2.x/SDXL、动漫 SDXL 微调 | 逗号标签串、`(w:1.2)`/`[w]`/`BREAK`/`AND`、负向标配、质量词与 LoRA 触发词位置敏感 |
| `nl_sd3_flux` | SD3/3.5、Flux 全系、Z-Image | 自然语言长描述、关键信息前置、**词序即优先级**、负向改正向 |
| `struct_qwen` | Qwen-Image 2.0/3.0、Wan 图像进阶清单 | 中文「字段:值」结构 + 引号文字 |
| `param_mj` | Midjourney v6/v7/niji | 短语 + 尾部 `--` 参数、`::` 权重、`--no` 代负向 |
| `nl_plain` | DALL·E/GPT Image、Ideogram、Imagen、Seedream 等 | 纯自然语言、无权重、无负向 |
| `shot_motion` | 全部视频族 | 镜头标签 + 主体 + **动作过程** + 场景动态 + 镜头运动（+ 风格/音频），T2V 与 I2V 分模板 |

如果按厂商各建模板，会把同一套规则复制几十遍；按语法族建**基础模板 + 族内变体**
（如 `wan_t2v` / `wan_i2v` 共享镜头词表），才能"尽量多地支持"又可维护。

四个决定性事实直接约束模板设计：

1. **负向提示词正在退出主流**。Flux.2 / FLUX 3 官方明确不支持负向字段，
   Z-Image-Turbo 为 CFG=0 蒸馏不需要负向；仅 SD 系与 Qwen-Image 保留
   （Qwen-Image negative 上限 500 字符）。→ 模板 `negative_mode` 必须四态：
   `required / optional / unsupported / param`（Midjourney 用 `--no`）。
2. **SD 专属语法跨族是头号误配源**。Flux/SD3 的 T5 分支会剥离 `BREAK` 并告警；
   括号权重需后端显式开启且开启后丢弃 `negative_prompt`；Qwen-Image/Wan 未证实解析
   → 一律视为不解析。→ 模板 `weight_syntax` 三态 + 渲染前转义/剥离校验。
3. **视频公共骨架在 Wan2.2、Kling、HunyuanVideo 1.5 三份官方指南里字段一致**；
   **I2V 只写动态**（首帧已定画面），Wan2.2 建议 ≤100 词。→ normalized 层必须把
   `camera / motion / time / transition / audio / references` 拆成独立字段。
4. **超长静默截断是最隐蔽的失败**：Qwen-Image text 1300 token、Flux.1 Kontext
   约 512 token、SD CLIP 77 token/段、Wan2.2 约 350 词（推荐 60–200 词）、
   Kling 短提示 <50 词更好、即梦/万相建议 ≤400 字（≤800 字上限）。
   → 模板 `truncation` 字段 + 提交前长度校验。

---

## 2. 两条完整链路

### 2.1 图像反推 → LLM → T2I/I2I 提示词

```
图像反推 raw（text_en / tags / 结构化字段，只读，绑定版本快照）
  ↓ 规范化
normalized fields（subject / subject_details / count / action_pose / scene /
  lighting / style / medium / camera_shot / camera_angle / lens / composition /
  color_palette / quality_tags / text_to_render / negative / aspect_ratio /
  lora_triggers）
  ↓ 用户选「目标风格模板」（如 flux1_nl / sd15_tag / qwen_image_struct / zimage_turbo）
  ↓ LLM 加工（云 LLM 或本地 Ollama qwen2.5:7b、llama3.1:8b、
     llama.cpp qwen2.5-1.5b-q4）
  ↓ 模板渲染 + 语法校验器
rendered 目标提示词（+ negative 按 negative_mode 输出或置空）
  ↓
① 采纳为条目新版本（进版本快照，决策 4）
② 直接送 image_gen Provider（OpenAI images / ComfyUI / 云端 T2I/I2I）
③ 复制 / 翻译 / 再加工
```

### 2.2 视频反推 → LLM → T2V/I2V 提示词

```
视频反推 raw（3B 多图帧分段描述 + 帧时间戳 + 归并结果）
  ↓ 规范化（在图像字段上追加）
motion_subject（"先…再…"过程）、motion_scene、camera_motion、time、
  transition、audio（台词/BGM/音效）、references、first_frame、last_frame、
  duration、fps、resolution、single_shot
  ↓ 用户选「目标风格模板」（如 wan_t2v / wan_i2v / hailuo02 / seedance_ref /
     minimax_h3 / kling_t2v / hunyuan_t2v）
  ↓ LLM 加工：把分段描述组织成"动作过程"，翻译与词表对齐
  ↓ 模板渲染 + 语法校验器
rendered 视频提示词（I2V 自动丢弃 subject_details / scene）
  ↓
送 video_gen Provider（万相 / 即梦 / 可灵 / ComfyUI 视频工作流 …）
结果按决策 4 自动关联回条目并进版本快照
```

### 2.3 LLM 加工的三种模式（关键设计）

用户表述是"提示语**再输入给 LLM**"，因此不能只做确定性模板渲染。
设计为三模式，用户按场景选，默认 `llm_fields`：

| 模式 | 流程 | 适用 |
|---|---|---|
| `strict_template` | 不调 LLM，纯模板渲染 | 离线、要完全可复现、无 LLM Provider |
| `llm_fields`（**默认**） | 模板提供 system prompt + few-shot + 字段约束 → LLM 输出 **JSON 字段** → 引擎渲染 | 兼顾 LLM 能力与确定性；输出可校验、可版本化 |
| `llm_rewrite` | LLM 直接产出目标风格提示词 → 校验器按族规则清洗（剥括号/置空负向/截长/查引用编号） | 需要强改写、风格迁移；风险最高，校验器必须全开 |

三种模式都**不把格式约束与内容创作混在自由文本里**：`llm_fields` 优先要求
JSON 字段输出，再渲染成目标字符串（沿用 v2 §4.4 的指令契约）。
非法 JSON 重试一次后降级为纯文本并标记 `degraded=true`。

**与官方 `prompt_extend` 的关系**：万相 T2I/T2V 与 Qwen-Image 的
`prompt_extend` 默认 true，由平台侧 LLM 改写；Kling、即梦有同类能力。
官方改写与模型版本/文本编码器强耦合，外部 LLM 改写可控、可版本化、可跨模型统一。
方案把官方 extend 视为**该平台的默认后处理**，外部 LLM 加工定位为
**跨模型归一与模板渲染层**，模板记录 `prompt_extend_policy` 避免二次扩写导致语义漂移。
用户可在模板里选择「交给平台 extend」或「本工作台已加工，关闭 extend」。

---

## 3. 数据模型增补（v2 §2.2 的扩展）

```sql
-- 模板表扩展字段
templates 增加:
  grammar_family,        -- tag_sd | nl_sd3_flux | struct_qwen | param_mj | nl_plain | shot_motion
  task_type,             -- t2i | i2i | t2v | i2v
  source_kind,           -- image_reverse | video_reverse | both
  negative_mode,         -- required | optional | unsupported | param
  weight_syntax,         -- sd_brackets | mj_colons | none
  truncation_json,       -- {unit: token|char|word, limit, soft_limit}
  render_mode,           -- strict_template | llm_fields | llm_rewrite
  llm_instruction_id,    -- 关联 instructions
  validator_json,        -- 族专属校验规则
  wordbook_json,         -- 官方镜头/光源/风格词表（从官方指南抽取）
  prompt_extend_policy,  -- platform | off | inherit
  support_audio, reference_syntax, verified,
  base_template_id       -- 族内变体继承（如 wan_i2v 继承 wan_t2v 词表）

-- 加工/生成任务扩展（v2 的 generations）
generations 增加:
  source_reverse_kind,   -- image | video
  target_template_id, target_template_version, grammar_family, task_type,
  llm_mode, param_schema_version, validator_result_json
```

`templates` 与 `template_versions` 的 diff/回滚/乐观锁机制不变（v2 §4.3），
新增字段一并进版本快照；`prompt_versions` 继续保存
「模型版本 + prompt 版本 + 抽帧参数 + 模板版本 + LLM 模式 + 校验结果」，
保证旧任务可复现。

---

## 4. 语法校验器（新增组件 `StyleValidator`）

渲染完成、提交生成 Provider 之前执行，规则全部来自调研事实：

| 规则 | 触发条件 | 动作 |
|---|---|---|
| `strip_sd_syntax` | `weight_syntax=none` 且文本含 `(w:1.2)`/`[w]`/`BREAK`/`AND` | 还原成自然语言或转义；记 warning |
| `negative_policy` | `negative_mode=unsupported` 且 negative 非空 | 置空并把"不要 X"改写成正向描述提示 |
| `mj_params` | 非 `param_mj` 族出现 `--ar`/`--s` | 提示移入参数或移除 |
| `truncation` | 超过 `truncation_json.limit` | 软上限警告 / 硬上限拒绝提交并给精简建议 |
| `language` | 只吃英文的族收到中文 | 提示先走翻译链路 |
| `text_quotes` | `text_to_render` 未加引号 | 自动加引号 |
| `motion_process` | `shot_motion` 族缺 `motion_subject` 或动作非过程描述 | 提示补"从头到尾"的动作过程 |
| `i2v_subset` | I2V 模板含 `subject_details`/`scene` 重描述 | 建议删减（首帧已定） |
| `audio_support` | 无声族（Wan2.2 等）带 `audio` | 过滤并提示 |
| `camera_reference` | 引用族（Wan2.6+/Seedance/H3）编号与上传资产数不符 | 拒绝提交 |
| `camera_angle` | Wan2.2 环绕描述 >45° | 警告空间扭曲风险 |
| `prompt_extend_double` | 外部已加工且平台 `prompt_extend=true` | 提示可能二次扩写 |

校验结果写入 `generations.validator_result_json` 与 SSE 事件，
用户可见「已自动修正 N 处 / 需人工确认 M 处」，**不静默改写**。

---

## 5. 目标风格模板注册表

P0 = 用户点名且官方材料齐全；P1 = 主流且值得单独建模板；
P2 = 补充覆盖（多为未核实，先建占位模板 + `verified=unverified`）。

### 5.1 图像侧（15 个）

| 模板 ID | 族 / 任务 | 优先级 | 关键差异 |
|---|---|---|---|
| `sd15_tag` | SD1.5/2.x · T2I/I2I | P0 | 77token/BREAK/CLIP skip/负向标配 |
| `sdxl_tag` | SDXL/Turbo · T2I/I2I | P0 | 双编码器、pooled 不加权、Turbo CFG≈1 |
| `sd3_nl` | SD3/3.5 · T2I/I2I | P0 | T5 长上下文、BREAK 剥离 |
| `flux1_nl` | Flux.1 dev/schnell/pro · T2I/I2I | P0 | 词序即权重、无负向 |
| `flux_kontext_edit` | Flux.1 Kontext · I2I/编辑 | P0 | 动作动词+保留项、文字引号、512token |
| `flux2_nl` | Flux.2/FLUX 3 · T2I | P1 | 无 negative/guidance/seed + bbox |
| `zimage_turbo` | Z-Image-Turbo · T2I | P0 | 中文原生、8 步 CFG=0、无负向、引号文字 |
| `qwen_image_struct` | Qwen-Image 2.0/3.0 · T2I/I2I | P0 | 结构化中文、1300token、negative 可空 |
| `midjourney_param` | MJ v6/v7/niji · T2I | P1 | `--` 参数、`::` 权重、`--no` |
| `anime_sdxl_tag` | Pony/Illustrious/NoobAI · T2I | P1 | 位置敏感评分链、Danbooru 标签 |
| `wan_image` | Wan2.7 文生图/编辑 · T2I/I2I | P1 | 中英双语、prompt_extend 默认 true |
| `dalle_nl` | DALL·E/GPT Image · T2I/I2I | P1 | 纯自然语言、无参数 |
| `nl_plain_generic` | Ideogram/Recraft/Imagen/Seedream/Nano Banana/HiDream/Chroma/PixArt/Playground · T2I | P2 | 自然语言占位，按真机验证细分 |
| `zh_nl_generic` | Kolors/HunyuanDiT/HunyuanImage/CogView/GLM-Image · T2I | P2 | 中文友好自然语言占位 |
| `redux_variant` | FLUX.1 Redux / OmniGen | P2 | 无文本图像变体，仅图 + 比例 + seed |

### 5.2 视频侧（14 个）

| 模板 ID | 族 / 任务 | 优先级 | 关键差异 |
|---|---|---|---|
| `wan_t2v` | Wan2.1/2.2 · T2V | P0 | ≤4 电影标签 + 动作过程、中英双语 |
| `wan_i2v` | Wan I2V/TI2V · I2V | P0 | 只写动态、≤100 词 |
| `wan_ref` | Wan2.6/2.7 · T2V/I2V | P1 | 图n/视频n 引用 + 台词/BGM、shot_type 废弃 |
| `minimax_h3` | MiniMax H3 · T2V/I2V/V2V | P0 | 全模态参考关系、音画同 pass |
| `hailuo02` | Hailuo 02/02 Pro · T2V/I2V | P1 | **方括号运镜指令** `[Push in]` 等、1080p/6s |
| `seedance_ref` | 即梦 Seedance 2.x · T2V/I2V | P1 | `@Image1/@Video1/@Audio1`、12 参考槽 |
| `kling_t2v` | Kling 2.x · T2V/I2V | P1 | 镜头语言 ≠ 镜头运动、短提示更优 |
| `hunyuan_t2v` | HunyuanVideo 1.5 · T2V/I2V | P1 | 官方运镜词表、双语引号渲染文字 |
| `cogvideo_zh` | CogVideoX · T2V/I2V | P2 | 中文短描述、6s/3:2 建议 |
| `veo_nl` | Veo 2/3 · T2V | P1 | 主流商用、无官方 guide，需真机校准 |
| `sora_nl` | Sora/Sora 2 · T2V | P2 | 长叙事、无显式词表 |
| `runway_luma_pika` | Runway/Luma/Pika · T2V/I2V | P2 | 长尾覆盖，未核实 |
| `ltx_mochi_svd` | LTX-Video/Mochi/SVD · T2V/I2V | P2 | 开源长尾，未核实 |
| `video_nl_generic` | SkyReels/Vidu/PixVerse/Genmo/Haiper/Step-Video · T2V/I2V | P2 | 公共骨架占位 |

合计 **29 个模板 ID**，覆盖约 40 个模型族；族内变体通过 `base_template_id`
继承词表，新增族只需注册一行 + 差异规则，不复制整套表单。

---

## 6. 与 v2 各模块的衔接点

| v2 模块 | 本版增量 | 是否改动原设计 |
|---|---|---|
| §2 数据模型 | `templates`/`generations` 扩展字段（§3） | 向后兼容，缺省即原行为 |
| §3 视频反推 P0 | 视频 normalized 追加运动/时序/引用字段，作为 `shot_motion` 族输入 | 3B 多图帧 P0 不变 |
| §4 模板页 | 模板编辑器增加「语法族 / 任务类型 / 负向模式 / 权重语法 / 截断 / LLM 模式 / 词表 / 校验规则」；diff 同步展示这些字段 | diff/回滚/乐观锁机制不变 |
| §5 动态工作台 ②③ | ③ 增加「目标风格」选择器与「加工模式」；选择后按 `grammar_family` 动态显隐字段（如 I2V 隐藏外观字段、MJ 显示参数尾缀） | 规范化语义键 + 别名序列化机制不变 |
| §6 帮助体系 | `/help` 新增「目标风格手册」章 + 族专属 tooltip + 校验器 warning 深链 | 四层帮助结构不变 |
| §7 工作计划 | 新增 WP19、WP20（下节） | M1–M5 与 WP1–WP18 编号不变 |

**一点重要边界**：这些模板只负责"生成目标提示词"，**不负责运行生成模型**。
生成物的预览/播放/持久化/引用计数仍由 WP12/WP13 的 `AsyncTaskAdapter`、
`ComfyUIAdapter` 与资产服务承担；新模板通过 `task_type` 与 `image_gen`/
`video_gen` Provider 的能力声明匹配后出现在可提交列表。

---

## 7. 工作计划增补

沿用 v2 的 M1–M5 与 WP1–WP18 编号，新增两个 WP：

| WP | 阶段 | 内容 | 验收 |
|---|---|---|---|
| **WP19** | M3（与 WP8–WP10 同批） | **目标风格模板体系 + LLM 加工契约 + StyleValidator**：`templates` 扩展字段、29 个模板注册、6 个语法族基础规则、`llm_fields` 默认模式与 JSON 字段契约、三种渲染模式、15 条校验规则、词表从官方指南抽取 | 同一图像 raw 可分别渲染出 SD 标签串 / Flux 自然语言 / Qwen-Image 结构化中文 / MJ 参数尾缀；跨族括号自动清洗；截断前置提示；模板 diff 覆盖新字段 |
| **WP20** | M4（与 WP11–WP13、WP17 同批） | **视频风格模板与 I2V 分支 + 帮助页扩展**：14 个视频模板、`shot_motion` 族字段映射、T2V/I2V 分模板、引用编号与上传顺序校验、音画支持过滤、镜头词表、`/help` 目标风格手册章 + 族 tooltip | 同一视频反推结果可渲染为 Wan T2V / Wan I2V / Hailuo 方括号运镜 / Seedance @引用；I2V 自动丢弃外观与场景字段；校验器 warning 可深链到帮助章节 |

依赖：WP19 依赖 WP8（四层数据模型）与 WP10（指令 runner）；
WP20 依赖 WP19 与 M2 的视频 normalized 字段、WP11 的来源选择器。
两者都不阻塞 M1/M2，也不改变"视频首版 3B 多图帧"的 P0 定案。

每阶段仍执行 v2 §7.1 的固定动作（契约回归 → 最小补丁 → 全绿 → 文档更新打包），
并新增一条：**模板注册表的 29 个 ID 与族规则必须有静态断言锁定**，
防止后续打包时词表或 `negative_mode` 漂移。

---

## 8. 帮助提示与用户体验补充

`/help` 新增「目标风格手册」章，内容直接来自调研 §6 的事实点，例如：

- Flux.2 / FLUX 3 没有负向提示词字段，请把"不要什么"改写成"要什么"；
- Z-Image-Turbo 是 8 步 CFG=0 蒸馏模型，负向无效；
- Qwen-Image 正向 1300 token / 负向 500 字符，超出会截断；
- SD 的 `(word:1.2)`、`BREAK` 送进 Flux/SD3 会被剥离；
- Wan2.2 开头最多 4 个电影感标签，动作写"从头到尾"，I2V ≤100 词；
- Wan2.7 起 shot_type 废弃，写"产生单镜头 / Generate single shot"；
- Hailuo 运镜用方括号命令 `[Push in]`、`[Tracking shot]`，单括号单动作；
- 即梦 Seedance 用 `@Image1/@Video1/@Audio1` 分工，最多 12 参考；
- Kling 的"镜头语言"与"镜头运动控制"是两回事；
- 视频提示四大常见错误：未指定镜头运动、矛盾风格、主体过多、动作模糊；
- 图生视频不要重新描述源图每个物体，只写运动、镜头与"保持不变"约束。

交互上：选模板后立刻显示该族的「语法族 / 负向模式 / 长度上限 / 是否支持音频与参考」
四张小卡；`StyleValidator` 的每条 warning 都带 `?` 深链到对应手册小节；
P2 未核实模板打黄标「社区口径，建议先小样本验证」，不伪装成官方已验证。

---

## 9. 风险与待验证项

1. **"MiniMax H3" 歧义**：按 `minimax_h3` + `hailuo02` 双模板实现，待用户确认。
2. 约 20 个 P2 族**未拿到官方 prompt guide**，只能建占位模板并标
   `verified=unverified`；不得把第三方聚合站口径写成官方事实。
3. Z-Image、Qwen-Image 括号权重、Wan2.1/2.2 默认负向清单、H3 API 提示词规范、
   Kling 长度上限等 12 项需真机验证（详见调研 §4.2）。
4. **本地小模型加工质量未验证**：`qwen2.5:7b` / `llama3.1:8b` /
   `qwen2.5-1.5b-q4` 生成各族模板提示词的质量差异与最大可用长度需实测；
   必要时在模板里记录"推荐用云 LLM 或 qwen2.5:7b，1.5B 仅用于精炼/摘要"。
5. 官方 `prompt_extend` 与外部 LLM 加工叠加可能二次扩写导致语义漂移，
   已用 `prompt_extend_policy` + 校验规则提示，但仍需真机对照。
6. 词表来自各厂官方指南，版本更新会漂移；模板版本快照必须记录词表版本，
   否则旧任务重跑会渲染出不同提示词。

---

## 10. 交付物清单（设计阶段）

| 文件 | 内容 |
|---|---|
| `反推工作台-后续演进设计方案.md` | v1 基线（模型选型 / Provider / 模板 / 条目详情 / M1–M5） |
| `反推工作台-后续演进设计方案-v2.md` | 5 条决策落地 + 服务接管 + 动态工作台 + 帮助体系 + WP17/18 |
| `反推工作台-参数配置调研与动态表单规范.md` | 参数矩阵、字段元数据规范、帮助文案库 |
| `反推工作台-目标模型提示词风格调研.md` | **本轮新增**：约 40 个模型族速查、跨族规律、模板清单、帮助事实点 |
| `反推工作台-后续演进设计方案-v3.md` | **本轮新增**：目标风格模板体系、两条 LLM 加工链路、StyleValidator、WP19/20 |
