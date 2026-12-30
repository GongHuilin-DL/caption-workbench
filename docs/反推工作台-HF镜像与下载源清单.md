# 反推工作台 · 国内 Hugging Face 镜像与下载源清单

> 配套 `反推工作台-后续演进设计方案-v4.md` 决策 1：`/services` 页支持从
> Hugging Face / Ollama 库直接 pull 模型并显示进度条，HF 侧支持用户选择镜像。
> 本文件是**可选源注册表的事实底座**，供下拉列表、连通性探测与帮助页使用。
>
> 口径：镜像站多为第三方/社区维护，**地址、可用性与同步范围随时可能变化**，
> 不对其稳定性做担保。标「已核实」= 拿到该站自身或官方工具链文档口径；
> 标「需真机验证」= 仅见于第三方汇总文章、尚未确认能否用作 `HF_ENDPOINT`
> 或 `OLLAMA_REGISTRY_MIRROR`。程序必须做**启动前连通性探测**，探测失败时
> 允许降级到其它源，不把清单里任何一条写成"保证可用"。

---

## 1. HF_ENDPOINT 兼容镜像（用于 huggingface_hub / hf CLI）

| 显示名 | 地址 | 用途 | 核实度 | 备注 |
|---|---|---|---|---|
| Hugging Face 官方 | `https://huggingface.co` | 直连、Gated repo | 已核实（默认端点） | 国内直连不稳定；Gated 需 Token |
| **HF-Mirror（公益镜像，推荐）** | `https://hf-mirror.com` | `HF_ENDPOINT` 主选 | **已核实**（站点自身说明） | padeoe 发起的公益项目，镜像 `huggingface.co` 域名；支持网页下载、`huggingface-cli`、`HF_ENDPOINT` 非侵入式设置；**不支持登录**，Gated repo 需先在官网申请许可、拿 Access Token 后回镜像站用 CLI `--token` 下载；镜像有同步延迟，少数数据集内置脚本写死 `huggingface.co` 时 `HF_ENDPOINT` 管不到 |
| HF-Mirror 加速站（另一运营方） | `https://hf-mirror.net` | `HF_ENDPOINT` 备选 | 已核实（站点自身说明） | 宣称全球边缘 CDN 直通、单文件 `?download=true` 直链、`curl -C - -L -O` 断点续传、兼容 huggingface-cli / Python SDK / Git LFS；宣称 Gated repo 透传官方 `HF_TOKEN`、不落库密钥；与 `hf-mirror.com` **不是同一站点**，底层大文件分发机制不同 |
| ModelScope HF 兼容端点 | `https://huggingface.modelscope.cn` | `HF_ENDPOINT` 候选 | **需真机验证** | 第三方汇总文章列为"大厂出品"镜像；是否能完整兼容 `huggingface_hub` 的 `HF_ENDPOINT` 协议未确认，程序应探测后再展示为可选 |
| 清华 TUNA HF 镜像 | `https://mirrors.tuna.tsinghua.edu.cn/huggingface` | `HF_ENDPOINT` 候选 | **需真机验证** | 第三方汇总文章列为"学术机构维护"；是否提供 HF Hub API 兼容路径未确认 |
| 用户自定义 | 用户填 https://… | 兜底 | — | 需通过安全校验（见 §4），默认折叠在「高级」里 |

### 1.1 HF_ENDPOINT 的两个关键工程事实

1. **必须在 Python 进程启动前设置**：`huggingface_hub` 在模块导入时就把
   `HF_ENDPOINT` 固化进 constants，进程起来后再改环境变量不生效；
   写在代码里也必须在 `import transformers` / `import diffusers` 之前。
   这正是 v9 修过的那类"导入期常量"问题。
2. **Web 服务更适合逐次传 `endpoint` 参数**：官方
   `hf_hub_download` / `snapshot_download` / `hf_hub_url` 均提供
   `endpoint` 参数（"Defaults to the value of `HF_ENDPOINT`"），因此
   `/services` 让用户选镜像时**不需要改服务进程环境变量或重启**，
   直接把选中的 URL 作为 `endpoint=` 传给下载调用即可。
   同时支持 `allow_patterns`（只下需要的文件）、`max_workers`（默认 8）、
   `tqdm_class`（自定义进度条）、`local_dir`、`revision`。

### 1.2 Gated repo 与 Token

- `hf-mirror.com` 不支持登录，Gated 模型需先在官网申请许可，用
  `hf_***` Token 通过 `huggingface-cli download --token` 或 `token=` 参数下载；
- `hf-mirror.net` 宣称透传官方 `HF_TOKEN` 且不落库；
- 程序侧 HF Token 走已定案的 **KeyVault 本机加密落库**，不写日志/事件/错误信息，
  界面只回显 `****`；镜像站选择记录在下载任务里，便于复现。

---

## 2. 国内模型平台（独立源，非 HF_ENDPOINT 镜像）

这些是**另一套下载协议**，需要独立 Adapter，不能被塞进 `HF_ENDPOINT` 下拉框：

| 显示名 | 地址 | 接入方式 | 特点 |
|---|---|---|---|
| ModelScope 魔搭 | `https://modelscope.cn` | `pip install modelscope` → `modelscope download --model <id> --local_dir <dir>` | 国内 CDN、断点续传稳定、中文文档；Qwen/DeepSeek/GLM/Kimi 等国产模型通常同步上架；部分海外模型未上架或版本略慢 |
| GitCode AI | `https://ai.gitcode.com/models` | 网页 / Git 仓库 | 开源协作平台，常见 GGUF 镜像仓库 |
| 始智AI wisemodel | `https://wisemodel.cn` | 网页 / 平台自有流程 | 中立开放平台，部分模型提供 HF / ModelScope / wisemodel 三处下载链接 |

**用途**：当用户要的 repo 在 HF 镜像上同步延迟或缺失时，作为「换源」候选；
`LocalServiceManager` 的能力探测与 `check_snapshots.py` 口径一致，
下载完成后仍落到共享缓存 `/mnt/h/whisper-models/hub` 或 Win 侧 GGUF 目录。

---

## 3. Ollama 库国内加速源（用于 /api/pull）

Ollama 官方仓库 `registry.ollama.ai` 在海外，国内常见 TLS 握手超时。
以下为第三方汇总与教程给出的加速入口，**稳定性和支持版本会变**，
程序应把它们做成可编辑下拉 + 连通性测试，而非硬编码。

| 显示名 | 地址 / 语法 | 核实度 |
|---|---|---|
| Ollama 官方库 | `registry.ollama.ai`（默认，无需配置） | 已核实 |
| 阿里云 | `https://registry.cn-hangzhou.aliyuncs.com/ollama` | 第三方教程，需真机验证 |
| 硅基流动 SiliconFlow | `https://ollama.siliconflow.cn` | 第三方教程标"高（推荐）"，需真机验证 |
| 腾讯云 | `https://mirror.ccs.tencentyun.com/ollama` | 第三方教程，需真机验证 |
| CSDN | `https://mirror.ai.csdn.net/ollama` | 第三方汇总，需真机验证 |
| 清华 TUNA | `https://mirrors.tuna.tsinghua.edu.cn/ollama` | 第三方汇总，需真机验证 |
| 阿里云镜像站 | `https://mirrors.aliyun.com/ollama` | 第三方汇总，需真机验证 |
| ModelScope 直拉语法 | `ollama pull modelscope.cn/<模型ID>` | 社区方案，绕过 registry；不改环境变量 |

**配置方式（Win11 侧，WSL 无法代改）**：

- 环境变量 `OLLAMA_REGISTRY_MIRROR=<地址>`（Win 侧「系统属性 → 环境变量」），
  或 `C:\Users\<user>\.ollama\config.json` 写 `{"registry_mirror": "..."}`；
- **必须完全重启 Ollama 服务**（任务管理器确认无 `ollama.exe` 后再启动），
  否则 pull 仍走原 registry；
- 易混淆点：`OLLAMA_MODELS` 只改存储路径不提速；`OLLAMA_HOST` 不是镜像源，
  误设会导致服务异常。
- 因此 `/services` 页对这些源只能**展示 + 给出 Win 侧配置命令/一键复制**，
  符合 v2 §4.2 的「启动层只读」边界；真正的"选择后立即生效"只对
  HF 侧 `endpoint=` 参数成立。

---

## 4. 下载进度与异常口径

### 4.1 Ollama `/api/pull` 流式响应（已核实）

`POST /api/pull`，`stream` 默认 `true`，返回 **NDJSON 每行一个 JSON**：

```json
{"status":"pulling manifest"}
{"status":"pulling <digest>","digest":"sha256:...","total":9608350245,"completed":1048576}
{"status":"verifying sha256 digest"}
{"status":"writing manifest"}
{"status":"removing any unused layers"}
{"status":"success"}
```

- `total` 是**当前层**的总字节数，不是整个模型大小；`completed` 在下载开始
  前可能不出现；进度按 `completed / total` 算，按 `digest` 分层展示；
- 阶段顺序：manifest → 若干层 downloading/pulling → verifying → writing →
  removing unused layers → success；
- **`stream:false`** 只返回单个 `{"status":"success"}`，不能做进度条；
- 官方口径：取消的 pull 会从中断处续传，多次调用共享同一进度；
  重复 pull 同一 tag 只下缺失文件。
- 程序侧把 NDJSON 转成 SSE 事件推给前端（复用现有 `/api/events` 体系的
  `since_id` 续传语义），事件里带 `download_id / layer_digest / completed / total /
  stage`；前端进度条双层：层内百分比 + 已完成层数/总层数。

### 4.2 HF 下载进度（已核实官方参数）

- `hf_hub_download` / `snapshot_download` 支持 `tqdm_class`，传入继承
  `tqdm.auto.tqdm` 或至少模拟其行为的类；`HF_HUB_DISABLE_PROGRESS_BARS` 可关默认进度条；
- `snapshot_download` 内部用 `_create_progress_bar` 建
  "Downloading bytes" / "Reconstructing" 两条聚合进度条，并有
  `_AggregatedTqdm` 把各文件进度汇总；
- 程序自定义 `tqdm_class` 把 `n / total / desc` 转成 SSE 事件，
  即可做「文件级 + 字节级」双层进度，不需要另起下载器；
- 支持 `allow_patterns` 只下必需文件（对应 `check_snapshots.py` 的
  ESSENTIAL_PATTERNS 口径），避免把 LICENSE/README 也当失败条件；
- 断点续传：`hf_hub_download` 基于 ETag（git-sha1 / sha256）做缓存，
  `curl -C - -L` 可作直链兜底。

### 4.3 异常与边界（写入帮助页）

| 情形 | 处理 |
|---|---|
| 镜像探测失败 / 超时 | 标 degraded，允许换源重试，不阻塞服务启动 |
| Gated repo | 提示到官网申请 + 填 Token（KeyVault），不静默失败 |
| 镜像同步延迟 | 提示"刚发布模型可能未同步"，给出 ModelScope / GitCode 换源入口 |
| 数据集脚本写死 `huggingface.co` | `HF_ENDPOINT` 管不到，提示手动改脚本或走网页直链 |
| 下载中断 | 记录 `download_id` 与已完成字节，续传从中断处开始 |
| 取消 | `DELETE /api/services/downloads/{id}`，保留已下部分供续传 |
| 磁盘空间不足 | 下载前按 manifest/仓库体积预估，不足则拒绝并提示 |
| Ollama 镜像配置改了没生效 | 提示"Win 侧完全重启 Ollama 服务" |
| 校验失败 | 核对 ETag / SHA256，失败不标记为可用快照 |

### 4.4 安全约束（必须实现）

- 自定义镜像地址仅允许 `https://`、禁止 IP/内网段/回环、禁止带凭据的 URL，
  防止 SSRF 与密钥泄漏；
- 下载落盘目录必须在 `data_dir()` / `objects_dir()` / `paths.allowed_source_dirs`
  白名单内（与 v17 条目原图端点同口径）；
- HF Token / Ollama 镜像凭据走 KeyVault 加密，不进日志、事件、SSE、异常信息；
- 镜像选择、repo id、revision、endpoint、ETag 写入下载任务与版本快照，
  保证"旧任务重跑"可复现当时的源。

---

## 5. 建议的界面形态（事实依据，不含代码）

`/services` 新增「下载中心」区：

1. 来源选择：`Ollama 库` / `Hugging Face` / `ModelScope`；
2. Ollama 库：模型名输入 + 库来源下拉（§3）+ 流式进度条 + 层列表；
3. Hugging Face：repo id、revision、镜像下拉（§1，**HF-Mirror 公益镜像为推荐项**）、
   `allow_patterns`（默认必需文件）、Token 入口、文件级与字节级双层进度条；
4. 通用：取消 / 续传 / 重试 / 换源、磁盘预估、完成后"刷新快照检测"按钮
   （联动 `check_snapshots.py`）；
5. 每次下载显示当前生效的 `endpoint` 或 `OLLAMA_REGISTRY_MIRROR` 只读值，
   Ollama 侧附"Win 侧重启生效"提示。

帮助页对应新增「镜像与下载」小节，把 §1.1 的两个工程事实、
§3 的重启要求、§4.3 的常见异常写成中英双语文案。

---

## 6. 来源

| 主题 | 来源 |
|---|---|
| hf-mirror.com 公益镜像、HF_ENDPOINT、Gated Token | https://hf-mirror.com 、https://github.com/padeoe/test （HF-Mirror 首页源码快照） |
| hf-mirror.net 加速直链、CDN、HF_TOKEN 透传 | https://hf-mirror.net/ |
| huggingface_hub endpoint / tqdm_class / allow_patterns | https://huggingface.co/docs/huggingface_hub/package_reference/file_download 、https://github.com/huggingface/huggingface_hub/blob/main/src/huggingface_hub/_snapshot_download.py |
| HF_ENDPOINT 须进程启动前设置、镜像同步延迟 | https://www.51cto.com/article/865033.html 、https://microaione.com/tutorials/huggingface-china-mirror-download-guide |
| 镜像站对比（modelscope.cn / 清华 / GitCode） | https://gitcode.csdn.net/6a23cc1e10ee7a33f29be13e.html |
| ModelScope 下载命令与国内 CDN | https://modelscope.cn/ 、https://www.onlinedown.net/article/10050159.htm |
| wisemodel 多源下载 | https://wisemodel.cn/models/01.AI/Yi-1.5-9B-32K |
| Ollama /api/pull 流式字段 | https://docs.ollama.com/api/pull 、https://ollama.apidog.io/overview-875600m0 、https://m.w3cschool.cn/ollamadocs/ollamadocs-api-pull.html |
| Ollama 国内镜像与重启要求 | https://devpress.csdn.net/amd/6a32483f662f9a54cb80a60b.html 、https://www.chooseai.io/news/6881 |
| Ollama TLS 超时与 GGUF 换源 | https://deepseek.csdn.net/6a82629410ee7a33f29be13e.html |
