# 反推工作台 · 后续演进设计方案 v4（4 点确认落地）

> 本版在 v3 基础上落地用户本次 4 条确认，代码库仍保持 v19 不变。
> 配套：`反推工作台-HF镜像与下载源清单.md`（决策 1 的事实底座）、
> `反推工作台-目标模型提示词风格调研.md`、`反推工作台-参数配置调研与动态表单规范.md`、
> v1/v2/v3 设计方案。M1–M5 与 WP1–WP20 编号不变，新增 WP21、WP22。

---

## 0. 4 点确认与影响面

| # | 确认 | 落地位置 | 影响面 |
|---|---|---|---|
| 1 | `/services` 需 HF / Ollama 库直接 pull 的进度条（依赖 `/api/pull` 流式）；HF 支持用户选镜像 | **WP21**（新）+ v2 §4.3 `/services` 扩展 + `/help` 新增「镜像与下载」小节 | 新增 `DownloadManager`、`download_tasks` 表、SSE 进度事件、镜像注册表；HF 侧用 `endpoint=` 逐次传，不改服务进程环境变量 |
| 2 | `/help` 中英双语 | **WP22**（新）+ WP17 扩展 + `HelpRegistry` 双语化 | 文案双列、语言偏好持久化、tooltip/向导/FAQ/校验 warning 全量双语；专有名词与错误原文不翻译 |
| 3 | 策略预设（省显存/均衡/高质量/可复现）具体参数组合可由用户编辑保存 | **WP22** + v2 §5.3 + WP17/WP11 | 新增 `param_presets` 表与预设编辑器；内置四项为只读基线，用户「另存为」后编辑；版本快照记录 `preset_id + preset_version + effective_params` |
| 4 | 云端生成结果允许「仅存 URL 不转存」，支持用户选择策略 | **WP22** + WP12/WP13 + 决策 4 的重申 | `storage_policy` 四态；URL-only 也写 `generations` 与 `item_assets`（`kind=remote_url`）、进版本快照，只是不落盘字节；带有效期倒计时与过期态 |

**决策 4 不因本轮改变**：生成结果自动关联回原条目并参与版本快照仍然成立。
「仅存 URL」改变的是**资产是否落盘**，不是"是否关联/是否进快照"。

---

## 1. 决策 1：下载中心（进度条 + 镜像选择）

### 1.1 两条下载链路

**Ollama 库** → `POST /api/pull`（`stream=true`，NDJSON 流式）：

```
pulling manifest → pulling <digest>(total/completed) × N 层
→ verifying sha256 digest → writing manifest → removing any unused layers → success
```

- `total` 是**当前层**字节数而非全模型；`completed` 在开始下载前可能不出现；
- `stream:false` 只返回单个 `{"status":"success"}`，**不能做进度条**；
- 官方口径：取消的 pull 从中断处续传，多次调用共享同一进度，重复 pull 只下缺失文件；
- 服务端把 NDJSON 转成 SSE 事件（复用 `/api/events` 的 `since_id` 续传语义），
  事件带 `download_id / stage / layer_digest / completed / total / files_done / files_total`；
  前端双层进度条：**层内百分比 + 已完成层/总层**。

**Hugging Face** → `huggingface_hub` 的 `hf_hub_download` / `snapshot_download`：

- 用官方 `tqdm_class` 参数自定义进度收集器（需继承或模拟 `tqdm.auto.tqdm`），
  把 `n/total/desc` 转成同一套 SSE 事件 → 文件级 + 字节级双层进度；
  `snapshot_download` 内部本来就有 "Downloading bytes" / "Reconstructing" 两条
  聚合进度条与 `_AggregatedTqdm`，无需另写下载器；
- 用 `allow_patterns` 只下必需文件（与 `check_snapshots.py` 的
  ESSENTIAL_PATTERNS 同口径），避免 LICENSE/README 触发不完整快照报错；
- `endpoint=` 参数逐次传用户选中的镜像，**不设置 `HF_ENDPOINT` 环境变量、不重启服务**
  —— 这是关键：`huggingface_hub` 在导入时就把 `HF_ENDPOINT` 固化进 constants，
  进程起来后再改不生效（v9 修过同类"导入期常量"问题）；
- 断点续传基于 ETag（git-sha1 / sha256），`curl -C - -L -O` 作直链兜底。

### 1.2 镜像选择（事实清单见配套文档）

HF 下拉的**推荐项为 HF-Mirror 公益镜像 `https://hf-mirror.com`**（站点自身说明
其为 `huggingface.co` 的公益镜像，支持 `HF_ENDPOINT`、网页下载、huggingface-cli）；
备选 `https://hf-mirror.net`（另一运营方，宣称 CDN 直通与 HF_TOKEN 透传）、
官方 `https://huggingface.co`；`https://huggingface.modelscope.cn` 与
清华 TUNA 的 HF 路径仅见于第三方汇总，**标"需真机验证"**，探测通过才展示为可用。
用户可填自定义 https 地址（折叠在「高级」）。

另设**独立源**区（不同协议，不塞进 `HF_ENDPOINT` 下拉）：ModelScope 魔搭
（`modelscope download --model ... --local_dir ...`）、GitCode AI、始智AI wisemodel，
用于镜像同步延迟或 repo 缺失时换源。

**Ollama 库加速源**单列：阿里云 `registry.cn-hangzhou.aliyuncs.com/ollama`、
硅基流动 `ollama.siliconflow.cn`、腾讯云、CSDN、清华 TUNA、阿里云镜像站，
以及 `ollama pull modelscope.cn/<id>` 语法。这些都通过 Win 侧
`OLLAMA_REGISTRY_MIRROR` 环境变量或 `~/.ollama/config.json` 的 `registry_mirror`
配置，**必须完全重启 Win11 侧 Ollama 服务才生效**；WSL 无法代改（v2 §4.2 硬边界）。
因此界面只做「只读展示 + 一键复制配置命令 + Win 侧重启提示」，
不承诺"选了就立即生效"，与 HF 侧 `endpoint=` 的即时生效区分开。

### 1.3 数据模型与接口

```sql
download_tasks(
  id, source_kind,          -- ollama_library | huggingface | modelscope
  repo_id, revision, model_tag,
  endpoint, mirror_id,      -- 实际生效的源，写进版本快照
  allow_patterns_json, token_ref,
  stage, layer_digest, completed_bytes, total_bytes,
  files_done, files_total, progress_stage,
  status,                   -- pending|running|paused|succeeded|failed|canceled
  error_code, error_message,
  target_dir, etag_sha256,
  created_at, updated_at, finished_at
)
```

接口：`POST /api/services/downloads`（创建，返回 `download_id`）、
`GET /api/services/downloads`（列表）、
`GET /api/services/downloads/{id}/events`（SSE 进度，或复用全局 events 带
`download_id` 过滤）、`DELETE /api/services/downloads/{id}`（取消，保留已下部分供续传）、
`POST /api/services/downloads/{id}/resume`、`GET /api/services/mirrors`（注册表 +
连通性探测结果）、`POST /api/services/mirrors/probe`。

### 1.4 安全与异常（必须实现）

- 自定义镜像仅允许 `https://`，禁止 IP / 内网段 / 回环 / 带凭据 URL，防 SSRF；
- 下载落盘目录限制在 `data_dir()` / `objects_dir()` / `paths.allowed_source_dirs`
  白名单内（与 v17 原图端点同口径）；
- HF Token / 镜像凭据走已定案的 KeyVault 加密，不进日志、事件、SSE、异常信息；
- Gated repo 提示到官网申请许可 + 填 Token（KeyVault），不静默失败；
- 镜像探测失败标 degraded、允许换源重试，不阻塞服务启动；
- 磁盘空间预估不足则拒绝；下载完成后提供「刷新快照检测」联动 `check_snapshots.py`；
- 校验 ETag / SHA256，失败不标记为可用快照；
- 镜像选择、repo id、revision、endpoint、ETag 写入下载任务与版本快照，保证可复现。

---

## 2. 决策 2：`/help` 中英双语

- `HelpRegistry` 文案改为 `{key, zh, en, context}`，`param_fields.help_key` 关联不变；
  字段级 tooltip、分组说明、策略向导、`/help` 八章、FAQ、校验器 warning 深链**全部双语**。
- 语言偏好写进 `settings.ui.language`（`zh` / `en` / `follow-browser`），
  启动自动加载；与 v2 的 KeepAlive 页面状态保持兼容——切语言**不重新初始化页面**，
  只切换文案，符合"只有手动刷新才重置"的要求。
- 翻译边界：模型名、Provider 名、参数键名、语法标记（`BREAK`、`--ar`、
  `[Push in]`、`@Image1`）、模板 ID 保留原文；错误响应原文保留，
  另给本地化解释与排障链接。
- 新增「镜像与下载」章（双语），内容取自配套清单 §1.1 / §3 / §4.3：
  `HF_ENDPOINT` 须进程启动前设置、Web 服务改用 `endpoint=` 参数、
  镜像同步延迟与 Gated repo、Ollama 镜像需 Win 侧重启、下载中断续传等。
- 验收：同一 `help_key` 中英两列都存在（静态断言），
  SSE 校验 warning 的深链在两种语言下都能定位到同一小节。

---

## 3. 决策 3：策略预设可编辑保存

```sql
param_presets(
  id, name, description, builtin,          -- 内置四项 builtin=true
  origin_builtin_id,                       -- "另存为"的来源
  scope_json,                              -- 适用来源/语法族/模型族，空=全局
  params_json,                             -- canonical_key → value，仅显式设置的字段
  extensions_json,                         -- 高级自定义扩展字段
  param_schema_version,                    -- 与提交契约一致
  created_at, updated_at, version,         -- 乐观锁
  is_default
)
```

交互规则：

- **内置四项只读基线**（省显存 / 均衡 / 高质量 / 可复现，组合见参数规范 §7.4），
  用户点「另存为」生成自己的副本后任意编辑；也允许覆盖内置但标 `dirty`
  并提供「恢复默认」，不破坏基线对照；
- 预设编辑器展示的是工作台 ③ 同一套「勾选框 + 值控件」，按
  `canonical_key` 存，提交时照旧按来源序列化成后端别名；
- 选预设 → 一次性勾选一组参数 → 可再微调 → 「保存为新预设 / 更新当前预设」；
- 冲突校验复用 `param_fields.conflicts_with / requires / vram_sensitivity`，
  保存时即校验，不等到提交才报错；
- `param_schema_version` 与预设一起进版本快照，旧任务重跑按当时键名还原；
- `prompt_versions` 增 `preset_id / preset_version / effective_params`，
  与已有的 `provider_id / template_version / instruction_key` 并列。

---

## 4. 决策 4：云端生成结果存储策略

`settings.generation.storage_policy` + 每次生成可覆盖，四态：

| 策略 | 行为 | 适用 |
|---|---|---|
| `always_local`（**默认，保持现状**） | 成功后立即下载转存为本地资产 | 万相/即梦结果链接仅 24h，官方明确建议"获取链接后立即下载并转存至永久存储" |
| `url_only` | 只存 URL 与元数据，不落盘字节 | 省 2TB 空间、只做临时预览、结果另有归档 |
| `url_then_local` | 先记 URL 立即可预览，后台异步转存 | 兼顾响应速度与持久性 |
| `auto` | 按链接有效期/文件大小/剩余空间自动选择 | 省事，但需可解释（事件里说明选了哪种及原因） |

关键设计：

- **决策 4 不变**：`url_only` 同样写 `generations`、`item_assets`
  （`kind=remote_url`）、`prompt_versions`，只是资产记录里是
  `{url, expires_at, size_hint, media_type}` 而非本地 `path`；
- `expires_at = 成功时间 + 24h`（万相/即梦官方口径），详情页显示**倒计时**、
  「立即转存」按钮；过期标 `expired`，不自动删除记录，
  并提示可用保存的 `task_id / request 快照` 重新查询或重新提交
  （`task_id` 同样 24h 有效，超时返回 `UNKNOWN`）；
- 轮询不重复创建任务（官方明确"请勿重复创建任务，轮询获取即可"），
  建议间隔 15 秒；
- URL 可能含签名/临时参数：**不写全文进日志/事件/SSE**，界面脱敏显示，
  导出配置时可选择性排除；
- 预览播放统一走 `AssetResolver`：本地资产直接读字节（v17 原图端点口径），
  远程资产走后端代理或受控跳转，避免前端直连带凭据 URL；
- 清理策略：`url_only` 过期记录默认保留元数据、可配置自动归档；
  转存成功后写回 `asset.path` 并追加一条版本记录，不覆盖原版本。

---

## 5. 数据模型增补汇总（v4）

| 表 / 字段 | 来源 |
|---|---|
| `download_tasks`（§1.3） | 决策 1 |
| `settings.ui.language` | 决策 2 |
| `param_presets`、`prompt_versions.preset_id/preset_version/effective_params` | 决策 3 |
| `settings.generation.storage_policy`、`generations.storage_policy/storage_state/expires_at/remote_url`、`assets.kind` | 决策 4 |
| `help_registry.{key, zh, en, context}` | 决策 2 |
| `mirrors` 注册表（内置 + 自定义 + 探测结果 + `verified`） | 决策 1 |

全部向后兼容：旧配置缺新字段时补默认值，不改变 v19 已跑通行为。

---

## 6. 工作计划修订

沿用 M1–M5 与 WP1–WP20 编号，新增两个 WP：

| WP | 阶段 | 内容 | 验收 |
|---|---|---|---|
| **WP21** | M1（与 WP18 同批，依赖 `/services` 骨架） | **下载中心**：`DownloadManager` + `download_tasks` + Ollama `/api/pull` NDJSON→SSE、HF `tqdm_class`→SSE、双层进度条、镜像注册表与连通性探测、自定义镜像安全校验、取消/续传/换源、Gated Token、磁盘预估、完成后快照检测联动 | Ollama 拉一个模型显示分层进度且取消后续传；HF 选 `hf-mirror.com` 与另一个镜像各下一次，进度条与 `endpoint=` 生效一致；Gated 给明确指引；自定义内网地址被拒；下载记录含 endpoint/revision/ETag |
| **WP22** | M4（与 WP17 同批） | **配置与策略收口**：`/help` 中英双语 + 语言偏好持久化与 KeepAlive 兼容；预设编辑器与四项内置基线；生成结果四态存储策略、倒计时/过期/立即转存、URL 脱敏与受控预览 | 中英切换不重置页面；同一 `help_key` 双列齐全；预设另存为→编辑→应用→快照可还原；`url_only` 下条目详情仍显示关联与版本，倒计时到期标 expired 且可一键转存 |

**受影响的既有 WP**（不改编号，只补范围）：

- WP18（`/services` 页）：增加「下载中心」区与镜像只读展示卡，保留 `manual`/`managed` 双模式；
- WP17（帮助体系）：文案改为双语结构，新增「镜像与下载」章；
- WP11 / WP13（条目详情与资产）：`storage_policy`、远程资产预览与过期态；
- WP12（生成 Adapter）：轮询不重复提交、结果链接有效期写入 `generations`；
- WP19 / WP20（目标风格模板）：预设的 `scope_json` 可限定到 `grammar_family` /
  `task_type`，与 29 个模板 ID 联动。

**依赖顺序**：WP21 依赖 WP18 的 `/services` 骨架与 v2 §4.2 的能力探测边界；
WP22 依赖 WP17（HelpRegistry）、WP11（`generations`）、v3 WP19（预设与模板作用域）。
M2 视频 3B 多图帧 P0、M3 模板体系、M5 隔离实验均不受影响。

每阶段仍执行 v2 §7.1 固定动作（契约回归 → 最小补丁 → 全绿 → 文档更新打包）；
新增两条静态断言：**镜像注册表条目与 `verified` 状态锁定**、**双语 `help_key` 完整性锁定**。
后续打包把 `反推工作台-HF镜像与下载源清单.md` 一并纳入 `docs/`。

---

## 7. 风险与限定

1. 镜像站多为第三方/社区维护，**地址与可用性会变**；清单里
   `huggingface.modelscope.cn`、清华 TUNA HF 路径、全部 Ollama 加速源均为
   「需真机验证」，程序靠启动前探测决定可用，不承诺稳定。
2. `hf-mirror.com` **不支持登录**，Gated repo 必须先在官网申请并用 Token；
   镜像有同步延迟，少数数据集内置脚本写死 `huggingface.co` 时 `HF_ENDPOINT` 管不到。
3. Ollama 加速源改的是 **Win11 侧**环境变量/配置文件，需完全重启 Ollama；
   WSL 侧只能展示与给命令，不能代改（v2 §4.2 硬边界）。
4. `url_only` 结果链接仅 24h，`task_id` 同样 24h，超时查询返回 `UNKNOWN`；
   这是"仅存 URL"的固有代价，界面必须用倒计时与过期态如实呈现，不伪装成永久资产。
5. 中英双语只覆盖**帮助与界面文案**；模型原始输出、Provider 错误原文、
   参数键名与语法标记保留原文，不做机器翻译。
6. 预设与下载镜像都进版本快照；若未来镜像下线或 `param_schema_version` 升级，
   旧任务重跑需按快照当时的 endpoint 与键名还原，不能被当前配置悄悄覆盖。

---

## 8. 交付物清单（设计阶段）

| 文件 | 内容 |
|---|---|
| `反推工作台-后续演进设计方案.md` | v1 基线 |
| `反推工作台-后续演进设计方案-v2.md` | 5 条决策 + 服务接管 + 动态工作台 + 帮助体系 |
| `反推工作台-参数配置调研与动态表单规范.md` | 参数矩阵、字段元数据、帮助文案库 |
| `反推工作台-目标模型提示词风格调研.md` | 约 40 个 T2I/I2I/T2V/I2V 模型族速查 |
| `反推工作台-后续演进设计方案-v3.md` | 目标风格模板体系 + LLM 加工契约 + StyleValidator |
| `反推工作台-HF镜像与下载源清单.md` | **本轮新增**：国内镜像/独立源/Ollama 加速源 + 进度与异常口径 |
| `反推工作台-后续演进设计方案-v4.md` | **本轮新增**：4 点确认落地 + WP21/WP22 |
