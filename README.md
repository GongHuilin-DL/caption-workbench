# Caption Workbench · 反推工作台（P0 整合交付版）

Vue 3 + FastAPI + SQLite(WAL) + Worker 子进程隔离的本地反推工作台。本包为
**P0 全部开发交付 + 交叉审查修复 + 静态登记硬缺口修复 + v2~v19 迭代**的整合版，已通过
239 个 pytest 用例（0 warnings）、ruff、import-linter 与本机 API 端到端冒烟。

## 1. 目录

```
caption-workbench/
├─ server/          FastAPI 主服务（禁止导入 torch/transformers/onnxruntime）
│  ├─ app/          core / db / api / scheduler / workers / services / models / schemas
│  └─ tests/        239 个 pytest 用例
├─ web/             Vue 3 + Vite + Pinia + Naive UI（12 路由 + Playwright 冒烟）
├─ models/          5 个模型包（manifest + 3 schema + worker + env.lock）
├─ scripts/         env 创建（2 环境）/ 权重下载 / 快照自检 / 基线汇总
├─ docs/            需求摘要、仓库与协议规范、ADR、环境矩阵、性能基线模板
└─ .gitignore
```

## 2. 快速开始（Windows 11 / PowerShell，主路径）

```powershell
# ① 服务环境
conda create -n cw-server python=3.11 -y
conda activate cw-server
pip install -e ".\server[dev]"          # 含 pytest / ruff / import-linter 等

# ② 回归测试
cd server
ruff check .                            # All checks passed
lint-imports                            # 1 kept, 0 broken
pytest -q                               # 239 passed, 0 warnings
uvicorn app.main:app --host 127.0.0.1 --port 8321 --reload

# ③ 前端（另开终端）
cd web
npm install
npm run dev                             # http://localhost:5173
```

或一键安装（含 5 个 conda 模型环境、权重下载、前端依赖）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1 -SkipWeights   # 跳过权重
$env:HF_ENDPOINT = "https://hf-mirror.com"                               # 可选镜像
conda run -n cw-wd14 python scripts/download_models.py --only wd14       # 分次下载
python scripts/install_check.py                                          # 单项自检
```

服务默认 `127.0.0.1:8321`；`CW_DATA_DIR` 可覆盖运行期数据目录（默认 `<repo>/data`）。

## 3. P0 已实现范围

- **模型注册**：`models/<model_id>/manifest.yaml` 扫描注册；5 个真模型包
  （WD14 ONNX / Florence-2 / Qwen2.5-VL-3B AWQ / Qwen2.5-VL-3B FP16 offload /
  JoyCaption Alpha Two NF4）+ 5 个 mock 模型 = `GET /api/models` 返回 10 个。
- **Worker 协议 v1**：JSONL over stdio、hello 握手、心跳 5s / 30s 判死、
  `ready / progress / result / error / bye`、无 rid error 快速失败、协作式取消、
  conda env python 绝对路径 spawn（不依赖 activate）。
- **调度**：全局串行 + GPU 锁、多队列、两档暂停、取消、置顶插队、OOM 降批、
  看门狗判死、崩溃恢复（AC-10）、结果与参数快照入库。
- **数据**：12 张表 + 1 迁移表；三份参数快照（用户/默认/生效，含 system prompt）、
  `prompt_versions` 版本链、`items.current_version_id`、显存峰值（torch 读数 +
  pynvml 兜底）、`env_lock_hash`、事件表 SSE since_id 续传。
- **文件**：上传 hash 去重入 `objects/`，三模式（复制/硬链接/符号链接）+ 跨卷/权限
  回退、`images` 引用计数与删除保护（AC-18）、缩略图、路径白名单（AC-20）。
- **前端**：工作台提交（上传 → 动态表单 → 建任务）、队列页、任务列表页、任务详情、
  条目详情（版本历史/参数快照/重跑）、模型管理、历史归档、设置、主题、系统自检。
- **运维**：安装向导脚本、依赖自检端点、Playwright UI 冒烟、性能基线模板与汇总脚本。

## 4. 本次整合修复清单（相对最后一批交付）

| 类别 | 修复 |
|---|---|
| 审查 A 级 | A1 终态按成败计数（全失败=failed，取消显式 cancelled）、A2 无 rid error 快速失败、A3 TasksView 重复导入、A4 rerun 重建 images 引用行、A5 推理态落库、A6 每模型加载锁、A7 system.py 补 Path、A8 infer IO 异常兜底 |
| 审查 B 级 | B1 任务参数服务端白名单校验、B2 GpuSampler + item 级显存、B3 retry-failed 端点与任务页按钮、B4 队列删除/排序端点与 UI、B5 安全 cancel、B6 断链 symlink、B7 hello_ack 版本校验、B8 设置补全回写、B9 前端死代码清理 |
| 静态登记硬缺口 | F9 `http.put`→`putJson`、F30 manifest 扫描根改 `parents[3]/models`、F31 五个 worker 改 `from app.workers import protocol as P`、F40 JoyCaption/Qwen-FP16 补 `self.device`、F18 mock 故障注入显式 behavior、F19 协议常量断言、F41 `params` 不能覆盖 `max_batch`、F57 mock 输出统一 `outputs.items[]`、F58 模型级 config 并入生效快照、F66 重复导入、F67 / F68 路由与 Path、F73 白名单测试夹具、F74 取消终态、F75 `set_state` 别名、F76 setup.ps1 跳权重不再跳过前端、F12 condabin 路径、F21 加载期取消竞态 |
| 其他一致性 | F35 WD14 预处理 Image 导入 + BGR 翻转、F47 JoyCaption chat template、F51/F65 duration_ms 秒→毫秒、F63 删除返回值语义、F64 缩略图补建、F1 migrations.py→runner.py、F16/F77 脚本支持 `CW_DATA_DIR` 与基线口径提示、F82 recovery 测试外键/绑定参数、F83 补 `python-multipart` 依赖、F84 import-linter `include_external_packages`、ruff 规则集显式固定、队列重名返回 400 |

## 5. 本机验证结果（本包生成时）

| 项 | 结果 |
|---|---|
| `pytest -q` | **239 passed, 0 warnings**（v19；含 AC-07~12/15/17/18/20/21 回归） |
| `ruff check .` | All checks passed |
| `lint-imports` | 1 kept, 0 broken |
| `/health` | 200，`migrations_applied: [1,2]` |
| `/api/models` | 10 个模型（5 manifest + 5 mock），`manifest_errors: []` |
| `/api/models/{id}/schemas`、`/api/system/deps` | 200 |
| 端到端 | 上传去重 → 建任务 → completed → 版本快照三段 → rerun 参数一致 → config → 白名单 403 → 未知参数 400 → retry-failed 200 |
| SSE | `event: heartbeat` 每 ~10s，数据事件带 id 可续传 |

> 真模型端到端（WD14/Florence/Qwen/JoyCaption 实际加载与推理）**需要本机 conda
> 环境、NVIDIA 驱动与 HF 权重**，本包生成环境不具备，需按第 6 节在你本机验证。

## 6. 你本机需要补测的部分

1. 按第 2 节跑 `pytest -q` / `ruff check` / `lint-imports`；启动 uvicorn + `npm run dev`。
2. `scripts/create_env.ps1` 创建 5 个环境（首次 10–20 分钟），
   `scripts/download_models.py` 下载权重（建议 `HF_ENDPOINT` 镜像）。
3. 真模型走查：WD14 批量（batch≤8）、Florence-2、Qwen-AWQ、Qwen-FP16 offload、
   JoyCaption 在线 NF4 与离线 `model_path`（`load_source` 事件）、模型页状态机、
   显存峰值与耗时（回填 `docs/baseline-p0.md` → `scripts/baseline_report.py`）。
4. Playwright 冒烟：`cd web && npx playwright install chromium && npx playwright test`
   （需 uvicorn 与 Vite dev 已运行）。
5. 若 `autoawq==0.2.6` 在 Windows 装不上：先跳过 Qwen-AWQ，用 Qwen-FP16 形态或 WSL2。

## 7. 已知边界与遗留（按既定归属）

- P1：视频三件套 + Ollama 后端与 `backend_params` 参数矩阵 + JSON/CSV/Markdown 导出、
  全局快捷键、API Key 可选鉴权、上传大小/数量上限、events 表清理、"重试失败项"断点续跑增强。
- P2/P3：翻译/LLM Provider、代理生效、ComfyUI 节点、主题编辑器（内置 2 套→5–10 套）、
  提示词模板与版本 diff。
- 架构取舍：SSE v0 为 events 表轮询（0.5s）；DB 单连接 + 写锁，上传为同步流式读取
  （大批量上传会占用 event loop，P1 可改后台线程）；`GpuSampler` 采设备总 used
  （含桌面占用），仅作 torch 读数缺失时兜底；OOM 阶梯当前连续减半，W6 报告语义为
  "降批一次 + 逐项"。
- 基线口径：`baseline_report.py` 汇总的是任务墙钟耗时（含加载），回填 §5.1 热态目标
  需配合 `model_load_info` 事件剔除加载时间。
- 队列/任务/条目页均以 5s/8s 轮询 + SSE 状态条双通道刷新；主题选择当前存 localStorage。

## 8. v2 迭代（针对首轮本机反馈）

### 8.1 pytest 6 条警告 → 0 条

| 反馈现象 | 处理 |
|---|---|
| `PytestDeprecationWarning: asyncio_default_fixture_loop_scope is unset` | `pyproject.toml` 显式设 `asyncio_default_fixture_loop_scope = "function"` |
| `PytestUnraisableExceptionWarning` ×4 + `RuntimeError: Event loop is closed` + `WARNING asyncio: Loop ... that handles pid ... is closed` | **根因**：`WorkerClient.kill_hard()` 只 `kill()` 不 `await proc.wait()`，`BaseSubprocessTransport.__del__` 在 loop 关闭后才 `call_soon`。新增 `aclose()`（kill → wait → 显式 close transport → 取消并 await 读写任务），`WorkerManager.shutdown_async()` 在 loop 内统一回收；lifespan 关停与 conftest teardown 均改为异步清理 |
| `DeprecationWarning: opentelemetry._logs`（fastapi/telemetry 内部） | `filterwarnings` 精确过滤 |
| `StarletteDeprecationWarning: httpx with starlette.testclient` | `filterwarnings` 精确过滤（该异常是 `UserWarning` 子类） |

`pytest -q` 现为 **37 passed, 0 warnings**（原 34 例 + 3 个兼容工具回归用例）；v3 起为 43 passed。
`ruff check .` 与 `lint-imports` 仍全绿。

### 8.2 单一 conda 环境联调：不用再改 5 份 manifest

新增 `CW_CONDA_ENV_OVERRIDE` 环境变量，把全部 manifest 声明的 env 临时收敛到同一个
环境，manifest 原值保持不变：

```bash
export CW_CONDA_ENV_OVERRIDE=vision_models      # WSL / Linux（uvicorn 与自检脚本同一 shell）
$env:CW_CONDA_ENV_OVERRIDE = "vision_models"   # PowerShell
```

- `spawn.py`：仅对 manifest 模型生效，mock 仍走服务解释器；解析逻辑不变（绝对路径 spawn）。
- `/api/system/deps`：设置后只回报该环境，自检页不再显示 5 个 `cw-*` 的 ✗。
- `scripts/install_check.py`：同样只检查该环境。

> 一个环境确实不一定能满足全部模型（autoawq / bitsandbytes / torch 版本可能冲突），
> 所以这只是**联调开关**；正式多环境仍用 `scripts/create_env.ps1` 与 manifest 原声明。

### 8.3 Florence-2 加载失败（本次核心 bug）

**报错**：`LOAD_FAILED: AttributeError: 'Florence2ForConditionalGeneration' object has no attribute '_supports_sdpa'`，
伴随 `[transformers] 'torch_dtype' is deprecated! Use 'dtype' instead!`。

**根因**（与 HF transformers issue #39974、Florence-2-large discussion #115 一致）：
transformers 4.54+ 在 `PreTrainedModel.__init__` 内做注意力实现自动选择并读
`self._supports_sdpa`；Florence-2 的远端代码（`trust_remote_code=True`）要么没定义
该属性，要么把它写成代理 `self.language_model` 的 `@property`，而此时子模块尚未赋值，
于是 `AttributeError` 在构造阶段转义为加载失败。4.56+ 又弃用了 `torch_dtype`。[citation:5][citation:8][citation:11]

**修复**（`models/compat/transformers_compat.py`，模型侧共享，主服务包零推理依赖）：

1. `patch_legacy_attn_flags()`：补齐 `_supports_sdpa/_supports_flash_attn_2/_supports_flex_attn`
   类属性；包装 `get_correct_attn_implementation` / `_check_and_adjust_attn_implementation`，
   把这类 `AttributeError` 收敛为 `eager`（显式请求 sdpa/flash 时保留原失败语义），补丁幂等。
2. `dtype_kwargs()` 按版本选 `dtype`（≥4.56）或 `torch_dtype`（<4.56），消除弃用警告，
   并兼容 v5 移除旧名。
3. `florence-2-large/worker.py`：加载前打补丁 → `AutoConfig` 顶层及嵌套子配置设
   `_attn_implementation="eager"` → `from_pretrained(..., attn_implementation="eager")`，
   遇 `TypeError`（极新版本移除 `trust_remote_code`/参数更名）逐级降级；
   processor 同样兼容。`ready`/`model_load_info` 事件里带上
   `transformers_version`、`attn_implementation`、`compat`，便于你本机确认走了哪条路径。
4. Qwen-AWQ / Qwen-FP16 / JoyCaption 三个 worker 同步改用 `dtype_kwargs`。

新增 3 个 stub 回归用例（`test_transformers_compat.py`）覆盖旧/新版本关键字与
eager 收敛逻辑，无需安装真实 transformers 即可跑。

**你本机复测建议**：先确认 `vision_models` 里的 `transformers` 实际版本
（`python -c "import transformers; print(transformers.__version__)"`），
再用 `CW_CONDA_ENV_OVERRIDE=vision_models` 启动服务，在模型管理页点「加载」；
成功后看 `model_load_info` 事件里的 `transformers_version` / `compat` 字段。
若仍失败，把 `uvicorn` 日志里 `worker.client: [florence-2-large][stderr]` 完整几行贴回来。

## 9. v3 迭代（针对第二轮本机反馈，测试用的是 v1 包）

> 第二轮反馈基于**第一版包**，Florence-2 的 `_supports_sdpa` / `torch_dtype`
> 两条已在 v2 修复；本节处理的是 v1/v2 **共有**的问题。建议直接测 v3 包。

### 9.1 "加载成功但推理卡住、历史立马 failed"

三张截图 + SSE 事件链指向同一个状态机缺陷：

```
task_started → model_inferring → items_running → items_failed → task_failed → model_error
```

`Scheduler._run_batch` 只在**成功路径**把模型状态从 `inferring` 改回 `loaded`；
推理失败/中断/异常走 `_on_infer_error` 后直接 return，`model_configs.state`
长期停在 `inferring`，模型管理页每 5s 轮询到的还是"推理中"，而历史归档
已经 `failed`（0.3s）。同时 worker 在 `asyncio.to_thread` 里的阻塞推理无法取消，
`TIMEOUT / WORKER_DEAD / INTERNAL` 后继续复用同一 worker，会把后续批一起拖住。

**修复**：
- `_run_batch` 的 `finally` 统一收敛状态：worker 存活 → `loaded`；已退出 → `error`
  并带 `last_error`；已被 `mark_dead` 判死时**不覆盖**其 `error` 终态。
- `_on_infer_error` 改异步，对 `TIMEOUT / WORKER_DEAD / INTERNAL` 调 `mark_dead`
  杀掉不可恢复的 worker（`OOM` 降批、`CANCELLED` 不杀）。
- `WorkerClient._dispatch` 与 `_on_infer_error` 把协议 `MSG_ERROR` 的
  `code / message / detail(traceback)` 写进服务端日志（此前 detail 只走协议回传，
  stderr 里看不到），`scheduler` 也打一行 `infer failed` 摘要。

### 9.2 HF Hub 连接重置导致加载/推理卡住

日志里 `[Errno 104] Connection reset by peer` + 5 次退避重试、
`Fetching 4 files: 0%` 卡 2 分钟、`xet-read-token` 请求，本质是权重已在本地
缓存但 transformers / huggingface_hub 仍逐文件联网校验。

**修复**：`spawn.worker_env()` 为 worker 子进程注入
`HF_HUB_OFFLINE=1` / `TRANSFORMERS_OFFLINE=1` / `HF_HUB_DISABLE_XET=1`，
wd14 的 `snapshot_download` 另显式 `local_files_only=True`。命中缓存直接用，
缺文件立刻报"不在缓存"而不是无限重试。`/api/system/deps` 与
`install_check.py` 会显示当前模式。首次下载权重时在**启动 uvicorn 的 shell**
设 `CW_OFFLINE=0`。

### 9.3 WD14 CUDA provider 静默回退 CPU

```
Failed to load library libonnxruntime_providers_cuda.so:
libcublasLt.so.12: cannot open shared object file
Failed to create CUDAExecutionProvider. Require cuDNN 9.* and CUDA 12.*
```

onnxruntime 对 CUDA EP 创建失败**只打 warning 不抛异常**，于是 `load` 返回 200，
实际跑在 CPU 上；用户以为 GPU 已就绪。`GPU device discovery failed:
/sys/class/drm/card0/device/vendor` 是 WSL 环境常见现象，可另行处理但不致命。

**修复**：
- `worker_env(python_exe)` 把 conda env 内 `lib/` 与
  `lib/python*/site-packages/nvidia/*/lib` 追加到 `LD_LIBRARY_PATH`——
  pip 装的 `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` 就在这些目录，
  onnxruntime 的 provider 加载器按系统 ld.so 路径找库，不会自己去找。
- wd14 `load_model` 检查 `sess.get_providers()`，CUDA 不在其中时回报
  `cuda_fallback: true` 与 `cuda_hint`（写进 `model_load_info` 事件），
  不再"假成功"。
- 仍缺依赖时手动补（`vision_models` 环境，onnxruntime-gpu 需 CUDA 12.* + cuDNN 9.*）：

```bash
pip install "nvidia-cudnn-cu12==9.*" "nvidia-cublas-cu12==12.*"
export LD_LIBRARY_PATH="$CONDA_PREFIX/lib:$CONDA_PREFIX/lib/python3.10/site-packages/nvidia/cublas/lib:$CONDA_PREFIX/lib/python3.10/site-packages/nvidia/cudnn/lib:$LD_LIBRARY_PATH"
```

`pytest -q` 现为 **43 passed, 0 warnings**（v2 的 37 例 + 6 个 v3 回归：
状态回退、不可恢复 worker 清理、离线开关、CUDA 库路径注入、错误日志落地）。

## 10. v4 迭代（v3 包真机实测反馈）

先说好消息：**qwen25-vl-3b-fp16 加载与推理都成功**（历史归档 completed / 17.3s /
6624 MB），说明 v3 的离线注入、状态收敛、错误日志落地、参数快照与结果入库整条链路
是通的。剩下 4 个模型的问题分成两类：**3 个代码 bug** 与 **1 个环境冲突**。

### 10.1 WD14 推理失败：输入布局与官方约定相反

```
INTERNAL: InvalidArgument: [ONNXRuntimeError] Got invalid dimensions for input:
index 1 Got: 3 Expected: 448 / index 3 Got: 448 Expected: 3
```

WD v3 ONNX 的输入是 **NHWC / BGR / 0–255 float32**（官方 inference 代码直接
`np.asarray(im)[:, :, ::-1]` 后 `np.expand_dims(..., 0).astype(np.float32)`），
而旧 worker 送的是 NCHW 且 `/255` 归一化，onnxruntime 直接拒绝。

修复：
- 新增 `infer_input_layout(shape)`，从图的输入 shape 判定 `nhwc` / `nchw` 与边长；
- `_preprocess` 按官方流程"白底补正方形 → LANCZOS → BGR → 0-255"，NHWC 直接返回
  HWC，NCHW 才 transpose；
- WD v3 图内已含 sigmoid，输出即概率，再做一次会把所有分数抬过 0.5 让阈值失效。
  `apply_sigmoid` 默认值在 `params.schema.json` / `manifest.yaml` / worker 三处
  统一改为 `false`。

顺带确认：`12 Memcpy nodes are added ... for CUDAExecutionProvider` 说明 v3 的
`LD_LIBRARY_PATH` 注入已让 CUDA EP 真正生效，不再是静默 CPU 回退。

### 10.2 Florence-2：模型已原生加载成功，卡在旧远端 processor

```
[transformers] Florence2ForConditionalGeneration LOAD REPORT ...
AttributeError: RobertaTokenizer has no attribute additional_special_tokens
```

transformers 5.20.2 把 Florence-2 收编为原生集成，模型本体已成功加载；但
`AutoProcessor.from_pretrained(repo, trust_remote_code=True)` 仍拉起 repo 里旧的
`processing_florence2.py`，它直接读 `tokenizer.additional_special_tokens`，
v5 的 RobertaTokenizer 已不提供该属性。

修复（`models/compat/transformers_compat.py`）：
- `load_florence_processor()` 按「本地 snapshot 原生 → repo 原生 → 本地 snapshot
  远端代码 → repo 远端代码」顺序尝试，优先完全不走远端代码；
- `patch_florence_processor_tokenizer()` 给相关 tokenizer 类补空列表类属性兜底；
- `model_load_info` 事件新增 `processor` 字段，回报实际命中的加载路径。

### 10.3 JoyCaption：离线模式仍在联网校验

```
OSError: We couldn't connect to 'https://huggingface.co' to load the files,
and couldn't find them in the cached files.
```

传 repo id 给 `from_pretrained` 时，transformers 会逐个找
`adapter_config.json` / `preprocessor_config.json` 等附带文件，缓存缺一个就退回
联网，再报一句误导性的"连不上 HF"。

修复：所有真模型 worker 统一用 `resolve_offline_snapshot(repo)` 先把 repo 解析成
本地 snapshot 目录，再 `from_pretrained(str(snapshot), local_files_only=True)`。
缓存缺文件时立刻给出带文件名、`CW_OFFLINE=0`、`model_path` 三条出路的明确错误；
`load_source` 事件带 `snapshot_file_count` / `snapshot_files`，方便你核对。

自查命令：
```bash
ls -1 ~/.cache/huggingface/hub/models--fancyfeast--llama-joycaption-alpha-two-hf-llava/snapshots/*/
```

### 10.4 qwen25-vl-3b-awq：不是代码 bug，是环境不兼容

```
ImportError: cannot import name 'no_init_weights' from 'transformers.modeling_utils'
```

AutoAWQ 0.2.9 已停止维护，官方注明最后验证组合是
**Torch 2.6.0 + Transformers 4.51.3**，且安装时会把 transformers 强制降到 4.47.1；
而 transformers 5.x 移除了 `no_init_weights`。因此 AWQ 与需要 v5 的
Florence-2 / Qwen-FP16 **不可能在同一个环境共存**。

**结论：2 个环境即可覆盖全部 5 个模型**（完整调查见 `docs/env-matrix.md`）：

| 环境 | 模型 |
|---|---|
| `vision_models`（现有，transformers 5.20.2） | wd14 / florence-2-large / qwen25-vl-3b-fp16 / joycaption-alpha-two-nf4 |
| `cw-awq`（新建，transformers 4.51.3） | qwen25-vl-3b-awq |

工程侧新增 `CW_CONDA_ENV_MAP`，**按模型路由，不改任何 manifest.yaml**：

```bash
bash scripts/create_env_2.sh          # 只创建 cw-awq
export CW_CONDA_ENV_OVERRIDE=vision_models
export CW_CONDA_ENV_MAP='{"qwen25-vl-3b-awq":"cw-awq"}'
uvicorn app.main:app --host 127.0.0.1 --port 8321
```

优先级 `CW_CONDA_ENV_MAP[model_id]` > `CW_CONDA_ENV_OVERRIDE` > manifest 声明；
`/api/models`、`/api/system/deps`（`env_map` / `model_envs`）、`install_check.py`
都显示解析后的环境名。AWQ worker 另加版本守卫：在 v5 环境下不再抛原始
ImportError，而是直接回报"请建 4.51.3 环境并用 CW_CONDA_ENV_MAP 路由"。

另外 autoawq 把 `WARN ...` / `INFO ENV: ...` 打印到 stdout 会污染 JSONL 协议流，
服务端这类行现在降为 debug 的 `stdout-noise`，不再刷 `bad frame` 警告。

### 10.5 回归与复测

`pytest -q` 现为 **58 passed, 0 warnings**（v3 的 43 例 + 15 个 v4 回归：
布局判定、BGR/0-255 预处理、processor 原生优先、tokenizer 兼容补丁、离线快照
错误指引、env map 解析与路由）。`ruff`、`lint-imports`、全 worker `py_compile`、
`bash -n` 与 API 端到端冒烟全绿。

复测顺序建议：
1. 换 v4 包后先跑 `pytest -q`；
2. 不建第二个环境也能验证 4 个模型：带 `CW_CONDA_ENV_OVERRIDE=vision_models`
   启动，依次点「加载」wd14 → florence → joycaption；
3. 再跑 `bash scripts/create_env_2.sh`，带 `CW_CONDA_ENV_MAP` 重启后单独验证
   qwen-awq；
4. 看 `model_load_info` 事件的 `processor` / `load_source` / `snapshot_file_count`
   字段确认走了哪条路径。若仍失败，服务端日志已有完整 `worker error detail`。

## 11. v5 主动加固（无新实测日志的一轮）

v4 交付后没等到新的报错，所以这轮不等回归上门，主动把**下一轮真机最可能踩到**
的坑和两项低成本 C 级遗留一并收掉。全部改动都有 stub 回归，不依赖真模型。

### 11.1 调用签名兼容（防止 v5 原生 processor 二次翻车）

| 风险 | 处理 |
|---|---|
| JoyCaption `processor.apply_chat_template(conversation, add_generation_prompt=True)` 未指定 `tokenize`，v5 的 `ProcessorMixin` 可能默认返回 BatchEncoding 而非 str，再传给 `processor(text=prompt, ...)` 必崩 | 新增 `apply_chat_template_text()`：显式 `tokenize=False`，对 list[str] / BatchEncoding / 内嵌 tokenizer 的 `batch_decode` 逐级兜底；JoyCaption 改用它 |
| Florence v5 原生 `Florence2Processor.__call__` 对 `text` / `images` 的单值或列表要求与旧远端代码不同 | 新增 `florence_prepare_inputs()` 三级降级（只在 `TypeError` 时换姿势，真实推理错误照常抛）与 `florence_decode()`（processor 自身或内嵌 tokenizer 兜底）；Florence `infer_batch` 改走这两处 |

已实测成功的 `qwen25-vl-3b-fp16` 路径**未改动**；它日志里的
`Passing min_pixels and max_pixels to a processor call is deprecated and will be
removed in v5.23` 目前只是警告，按官方建议迁移到 `size={'longest_edge':...,
'shortest_edge':...}` 会动到已验证可用的调用链，留作 v5.23 前的已知边界。

### 11.2 离线快照：从「解析 repo」到「校验快照健康」

`huggingface_hub 2.x` 的 `snapshot_download(local_files_only=True)` 会对缓存树里
**所有**文件做完整性校验，缺一个 LICENSE / README 就抛 `IncompleteSnapshotError`，
哪怕权重与配置齐全。v5 的 `resolve_offline_snapshot()` 升级为三道防线：

1. `snapshot_download(..., allow_patterns=ESSENTIAL_PATTERNS)` —— 校验范围只限
   `*.json / *.safetensors / *.onnx / *.csv / *.jinja` 等必需文件；
2. 直接扫 `<hub>/models--.../snapshots/*/`，挑一个含 `config.json` + 权重的目录
   返回（纯本地目录交给 `from_pretrained` 不触发任何 hub 校验）；
3. 都失败才抛带诊断信息的错误，给出 `CW_OFFLINE=0` 补下载 / `model_path` 指向
   完整快照 / 跑 `check_snapshots.py` 三条出路。

各 worker 按自己真正要读的文件传 `require_files`（JoyCaption 要
`config.json` + `preprocessor_config.json` + `tokenizer_config.json`，Florence 要
前两个），缺文件在**加载前**就明确报出来。JoyCaption 的 processor 失败也不再
退回 repo id（那会重新联网并给误导性报错），而是直接列出本地目录现有文件。

新增 `scripts/check_snapshots.py`：不加载模型、不触发推理，列出每个 repo 的
快照目录里有什么、缺什么，`--complete <key>` 可联网补齐。

### 11.3 C 级遗留清掉两项

- **上传限额**：`settings.uploads.max_file_mb`（默认 50）/ `max_files`（默认 20）。
  `store_upload` 边读边判定，超限立即删临时分片、不落盘；API 返回 413 并说明上限。
- **events 清理**：`settings.system.event_retention`（默认 5000）。
  `emit` 每 100 次惰性 `prune_events`，按 `id` 裁掉足够老的行，不 VACUUM、
  不重置自增 id，SSE 的 `since_id` 续传语义不受影响；清理失败绝不影响写入。

另外前端 5 个轮询页面统一改用 `composables/pagePolling.ts`：
KeepAlive 缓存页**只在激活态**跑定时器，切走停止后台请求，切回恢复轮询但
不重置筛选/表单/展开行，只有手动刷新才重置页面状态。

### 11.4 v4 包真机反馈补修（4 项）

**① Florence-2 推理 `AssertionError: only support square feature maps for now`**

模型已能加载，报错发生在 `generate`：Florence-2 的 DaViT 主干里
`h, w = int(num_tokens ** 0.5)` 后断言 `h*w == num_tokens`，而 processor 的
`CLIPImageProcessor` 按最短边缩放，长宽不等的图会产出非方形特征图，
`num_tokens` 不是完全平方数。修复：`_load_image` 先白底补成正方形再交给
processor；`florence_prepare_inputs` 之后再加一层 `pixel_values` 非方形兜底
中心裁剪；结果事件新增 `image_input_shape` 便于核对。

**② cw-awq 环境 `ImportError: cannot import name 'BucketNotFoundError'`**

三方依赖约束撞车（详见 `docs/env-matrix.md`）：`autoawq 0.2.9` 声明
`datasets>=2.20` 无上界 → pip 拉到 `datasets 5.2.0`（从
`huggingface_hub.errors` 导入 `BucketNotFoundError`，仅 hub≥2.x 有）；
而 `transformers 4.51.3` 要求 `huggingface-hub<1.0,>=0.30.0` → hub 被压到
`0.34.4`（无该符号）。`scripts/create_env_2.sh` 现在固定
`huggingface_hub==0.34.4` + `datasets==3.6.0`，并对已存在的环境自动进入
**修复模式**（不用重建），校验命令也改为 `import awq` + 打印四个版本。

**③ 本地 hub 缓存与 `IncompleteSnapshotError`**

`/mnt/h/whisper-models/hub` 里五个 repo 都在，但 JoyCaption 快照缺 8 个
附带文件（`.gitattributes`、`LLAMA_LICENSE`、若干 `*.md`），hub 2.x 的
`snapshot_download(local_files_only=True)` 据此判定快照不完整，即使权重齐全也
拒绝返回。修复即 11.2 的三道防线；新增 `scripts/check_snapshots.py` 列出每个
repo 快照目录里实际有什么、缺哪些关键文件，`--complete <key>` 可联网补齐。
缓存根目录按 `HF_HUB_CACHE` → `HF_HOME/hub` → 默认路径探测，本机用
`export HF_HOME=/mnt/h/whisper-models` 即可。若不补齐联网下载，也可把完整快照
目录填到 `model_path`（缓存里已有 `John6666--llama-joycaption-alpha-two-hf-llava-nf4`
预量化 NF4 快照可用）。

**④ 页面切走再切回被重置**

`MainLayout` 的 `<router-view>` 改为 `v-slot` + `<KeepAlive :max="20">`，并以
`viewRoute.fullPath` 作 key：组件实例与响应式状态（筛选、表单、展开行、已加载数据）
在页面切换时保留，**只有手动刷新浏览器**才重新 `onMounted`。配套两处：
- `composables/pagePolling.ts` 用 `onActivated/onDeactivated` 控制 5 个轮询页的
  定时器，切走即停后台请求、切回只恢复轮询不重新初始化；
- `MainLayout` 里按 `fullPath` 记忆 `.n-layout-scroll-container` 的 `scrollTop`，
  `beforeEach` 存、`afterEach` + `nextTick`/rAF 恢复；记忆表只在内存，刷新即清空，
  正好符合"仅手动刷新才重置"。

### 11.5 回归

`pytest -q` 现为 **87 passed, 0 warnings**（v4 的 58 例 + 20 个 v5 加固回归 + 9 个真机反馈补修回归；
chat template 四种返回形态、Florence 调用降级与错误透传、解码兜底、上传大小/
数量 413、events 保留与 id 续传）。`ruff`、`lint-imports`、全 worker / 脚本
`py_compile`、`bash -n` 与 API 端到端冒烟全绿。

> 快捷键、主题数量、API Key 仍按既定归属留给 P1 首个 WP；P1（视频三件套 +
> Ollama + 导出）建议在 v5 真机回归通过后启动。

## 12. v6 迭代（v4 包真机反馈；本包 = v5 全部修复 + 本轮新增）

> **版本对齐**：这轮反馈测的是 **v4 包**。其中 3 项在 **v5 包已修复**，请直接
> 用 v6（v5 的超集），不必再单独测 v5。

| 反馈 | v5 已修？ | v6 处理 |
|---|---|---|
| qwen-fp16 / wd14 加载+推理成功 | — | 确认链路无误，未改动 |
| Florence `only support square feature maps` | ✅ | 加固并补回归用例 |
| JoyCaption `IncompleteSnapshotError`（8 个附带文件缺失） | ✅ | 用真实缓存目录结构复现验证 |
| 切页后页面状态被重置 | ✅ | 静态断言锁住 KeepAlive 结构 |
| qwen-awq `expected scalar type Half but found BFloat16` | ❌ | **本轮核心修复** |

### 12.1 已在 v5 修好的三项（本轮补回归）

**Florence 方形特征图**：DaViT 主干里有
`assert h * w == num_tokens, 'only support square feature maps for now'`；
`CLIPImageProcessor` 按最短边缩放，长宽不等的图会产生非方形特征图 →
`generate` 阶段 AssertionError。v5 的 `_load_image` 先白底补成正方形，
`infer_batch` 再检查 `pixel_values` 的最后两维，不等就中心裁成方形。v6 把
浮点/整数输入的 dtype 转换抽成 `cast_inputs_to_dtype()` 供两个 worker 共用，
并补了补边、方形裁剪、缺文件的回归用例。

**JoyCaption 缓存完整性**：用户的报错与 `huggingface_hub 2.6.0` 源码完全对应——
`_raise_if_incomplete_snapshot` 会把缓存树里**所有**文件（含
`.gitattributes` / `LLAMA_LICENSE` / `LLAMA_USE_POLICY.md`）列为 expected，
缺一个就抛 `IncompleteSnapshotError`。v5 的 `resolve_offline_snapshot` 用
`allow_patterns=ESSENTIAL_PATTERNS` 把校验范围缩到必需文件，再兜底直接扫
`snapshots/*/` 挑含 config + 权重的目录；v6 新增按用户缓存结构
（`/mnt/h/.../hub/models--.../snapshots/<hash>/`）复现的测试，确认
`snapshot_download` 抛 `IncompleteSnapshotError` 时仍能返回可用快照，
且缺 `tokenizer_config.json` 时报错带诊断与 `check_snapshots.py` 指引。

**切页状态**：`MainLayout.vue` 的 `<KeepAlive :max="20">` 保住组件实例与响应式
状态，`scrollMemory` 记住滚动位置，`pagePolling.ts` 让定时器只在激活态运行。
只有手动刷新浏览器才重新 `onMounted`。v6 用静态断言锁住这三层，防止后续改动回退。

### 12.2 本轮核心：qwen-awq 的 dtype 与 lm_head

`cw-awq` 环境建好、导入校验 ok、模型加载 200，提交任务才报
`RuntimeError: expected scalar type Half but found BFloat16`。查
`transformers 4.51.3` 的 `AwqHfQuantizer` 源码与 PR #37383 后确认两个同源问题：

1. `torch_dtype="auto"` 被解析成 config 的 `bfloat16`，`update_torch_dtype`
   **只警告不纠正**，AWQ 的 `scales` 因此是 bfloat16，而 AWQ GEMM kernel
   只收 float16 → 推理时 dtype 冲突。
2. config 的 `modules_to_not_convert` 只有 `["visual"]`，量化器不再调用
   `get_keys_to_not_convert`；`tie_word_embeddings: true` 的 `lm_head`
   仍被转成 `WQLinear_GEMM`，但权重里没有 `lm_head.qweight/qzeros/scales`
   → 三个参数随机初始化（日志里那条 "newly initialized" 警告）。**即使 dtype
   修好，输出也会是乱码**，属于隐性质量问题。

v6 的 AWQ worker 固定三件事：显式 `torch_dtype=torch.float16`；加载前用
`prepare_awq_config()` 在**确认权重索引确实没有 lm_head 量化键**后把
`lm_head` 加进 `modules_to_not_convert`，让 `tie_weights()` 正常绑定；加载后
`cast_awq_scales_to_fp16()` 兜底。推理时 `pixel_values` 转 float16，整数
token id 只转 device，避免把 `input_ids` 变成浮点。
`model_load_info` 事件新增 `dtype` / `awq` 字段，回报 `skip_lm_head` /
`scales_cast` / `modules_to_not_convert` 是否生效。

另外把 `/api/system/deps`、`install_check.py` 的缓存根口径与
`compat.hub_roots()` 对齐，支持 `HF_HUB_CACHE` / `HUGGINGFACE_HUB_CACHE`
指向自定义缓存（用户环境 `/mnt/h/whisper-models/hub` 这类布局）。

### 12.3 回归与下一步

`pytest -q` 现为 **106 passed, 0 warnings**（v5 的 87 例 + 19 个 v6 回归：
AWQ config/dtype/lm_head 判定、scales 转换、输入 dtype 分流、Florence 补方形、
IncompleteSnapshotError 本地兜底、断链快照、KeepAlive 结构）。`ruff`、
`lint-imports`、全 worker/脚本 `py_compile`、`bash -n` 与 API 端到端冒烟全绿。

复测建议：直接换 v6 包 → `pytest -q` → 带
`CW_CONDA_ENV_OVERRIDE=vision_models` 与
`CW_CONDA_ENV_MAP='{"qwen25-vl-3b-awq":"cw-awq"}'` 启动 →
`python scripts/check_snapshots.py` 看快照 → 依次验证
qwen-fp16 / wd14 / florence / joycaption / qwen-awq 各一张图。
看 qwen-awq 的 `model_load_info` 里 `awq.skip_lm_head=true`、`dtype=float16`
即表示修复生效；若仍有报错，贴 `worker error detail` 与 `infer failed` 原文。

## 13. v7 迭代（v6 包真机反馈）

v6 实测确认 **wd14 / qwen25-vl-3b-fp16 / qwen25-vl-3b-awq 三个模型都能正常推理**，
v6 的 AWQ dtype/lm_head 修复生效。剩下两个问题一个是权重格式不兼容、一个是
自检脚本假阳性，本轮都收敛。

### 13.1 Florence-2：legacy 权重 + transformers>=5 不兼容

日志的两个症状同源：`LOAD REPORT` 三个 tied embeddings MISSING，随后
`Attention mask should be of size (1, 1, 1951, 1951), but is torch.Size([1, 1, 14, 14])`。
`microsoft/Florence-2-large` 是 trust_remote_code 时代的权重
（`pytorch_model.bin` + repo 内 `modeling_florence2.py`），只配 transformers 4.4x；
transformers 5 原生 `Florence2ForConditionalGeneration` 需要官方转换版
`florence-community/Florence-2-large`（v5 原生权重 + 原生 processor）。

v7 的 worker 用 `florence_snapshot_kind()` 判定 `legacy` / `native`：**优先自动使用
缓存里的 native 替代快照**（下载后重启服务即生效，不必手填 `model_path`）；
只有全是 legacy 且 transformers>=5 时，在加载期报带下载命令的明确诊断，
不再让裸 attention mask 错误飘到 UI。native 路径改用具体
`Florence2ForConditionalGeneration` 类 + `AutoProcessor`（不传
`trust_remote_code`），方形补边、`pixel_values` 非方形兜底与 dtype 分流全部保留。
`download_models.py` 新增 `--only florence2-native`。

### 13.2 check_snapshots.py 假阳性 + JoyCaption 真缺权重

v6 的 JoyCaption 报错已经从"缺 8 个附带文件"变成
**"缺 4 个 `model-0000X-of-00004.safetensors` 分片"**——这是真缺权重；
而自检脚本只校验 config/preprocessor/tokenizer 三个配置文件，于是打印
"✓ 关键文件齐全 / 全部关键文件齐全，可离线加载"，与加载失败直接矛盾。

v7 新增 `snapshot_weight_issues()`：以 `*.index.json` 的 `weight_map` 为准逐个核对
分片是否实存；缺任何一片即 `usable=False`。`check_snapshots.py` 改为打印**所有**
快照目录详情、缺失分片名、Florence 格式判定，并在不完整时返回非零；
`resolve_offline_snapshot` 与 JoyCaption worker 加载前做同口径检查，把
"真缺权重分片（必须补）"与"缺 LICENSE/README（可绕过）"分开报，并自动扫描缓存
里同模型的其它 repo 快照（如 `John6666--llama-joycaption-alpha-two-hf-llava-nf4`），
给出可直接填到 `model_path` 的路径。

### 13.3 回归与下一步

`pytest -q` 现为 **126 passed, 0 warnings**（v6 的 106 例 + 20 个 v7 回归：
权重分片完整性的 6 种形态、自检脚本端到端假阳性复现、legacy/native 判定与
自动替代快照、Florence worker 选择逻辑、JoyCaption 加载前检查、下载目标契约）。
`ruff`、`lint-imports`、全 worker/脚本 `py_compile`、`bash -n` 与 API 端到端冒烟全绿。

复测建议：① `python scripts/check_snapshots.py` 应明确标出 joycaption 缺 4 个分片、
florence2 快照为 legacy；② `HF_ENDPOINT=https://hf-mirror.com python
scripts/download_models.py --only florence2-native` 后重启服务，Florence 应自动
命中 native 快照；③ JoyCaption 二选一：补下载主 repo 的 4 个分片，或把自检
提示的 NF4 替代快照路径填到 设置 → 模型配置 → `model_path`；④ 看
`model_load_info` 的 `snapshot_kind` / `load_source` / `processor` 字段确认路径。
仍失败贴 `worker error detail` 与 `infer failed` 原文。

## 14. v8 迭代（v7 包 pytest 回归修复）

v7 包在生成环境 126 全绿，真机跑出 **4 failed**（`test_v7_snapshot_florence.py`）。
这不是测试写错那么简单，暴露了 v7 新代码在**缓存丰富的真机**上的两个真问题。

### 14.1 `find_alt_snapshots` 关键词过宽（产品 bug）

v7 用 `any(h in folder for h in hints)` 找同模型替代快照。
`Florence-2-large` 被拆成 `["florence", "large"]`，于是
`models--openai--clip-vit-large-patch14` 只因含 "large" 就被当成 Florence 替代
快照塞进候选；真机 `/mnt/h/whisper-models/hub` 里模型多，误命中概率更高。
后果不只是测试挂——Florence worker 可能真的把无关权重当 native 加载。

v8 三处收紧：

- 匹配改为 **AND**（`all`），并忽略纯数字段；只有同时含 `florence` 与 `large`
  的 repo 才算候选，`clip-vit-large-patch14` 被排除。
- 新增 `florence_config_matches()`：native / unknown 分支加载前核 `config.json`
  的 architectures / model_type，显式排除 clip / llama / qwen 等已知其它模型，
  并对官方转换版可能不写 architectures 的情况做 `text_config` + `image_token_id`
  结构兜底。
- `_candidate_dirs` 只接纳 `usable` 且配置匹配的替代快照，缺分片的半成品不再
  混进候选列表。

副作用是**推荐更准**：JoyCaption alpha-two 的候选不再包含
`fancyfeast--llama-joycaption-beta-one-hf-llava`（不同版本模型，本就不该拿来跑
alpha-two 配置），仍会推荐
`John6666--llama-joycaption-alpha-two-hf-llava-nf4` 这种真正可用的 NF4 快照。

### 14.2 测试环境隔离

真机设了 `HF_HOME=/mnt/h/whisper-models`，`hub_roots()` 会把它与测试自己造的
`HF_HUB_CACHE` 一起扫描，于是候选排序被真实缓存带偏。v7 测试文件新增 autouse
fixture 清掉 `HF_HOME` / `HUGGINGFACE_HUB_CACHE`，subprocess 用例同步清理；
另加 4 个专门回归：严格 AND 匹配排除无关模型、配置一致性判定、
显式模拟 `HF_HOME` 干扰下 v5/v4 分支仍正确、错误诊断只推荐 usable 替代快照。

### 14.3 回归

`pytest -q` 现为 **130 passed, 0 warnings**（v7 的 126 例 + 4 个 v8 回归）。
除干净环境外，额外用**模拟真机缓存**（含 joycaption beta-one / NF4、Florence
legacy、clip-vit-large-patch14、Qwen 等 5 个 repo 快照 + `HF_HOME` 指向它）跑全量，
同样 130 passed。`ruff`、`lint-imports`、全 worker/脚本 `py_compile`、`bash -n`
与 API 端到端冒烟全绿。

## 15. v9 迭代（v8 包 pytest 回归 + 真机缓存实况）

这轮反馈把"本地到底有哪些完整权重"讲清楚了：真正完整的是
`models--florence-community--Florence-2-large`（1.5G）、
`models--John6666--llama-joycaption-alpha-two-hf-llava-nf4`（5.6G）、
`models--fancyfeast--llama-joycaption-beta-one-hf-llava`（16G）；
而 `microsoft/Florence-2-large`（8.2M）与
`fancyfeast/...-alpha-two-hf-llava`（8.9M）都只是配置/索引加残片。
v9 让程序**按真实可用性选源**，并把自检口径对齐。

### 15.1 两个 pytest 失败：huggingface_hub 的导入期常量

v8 剩余 2 个失败（`test_pick_florence_source_legacy_ok_on_v4`、
`test_pick_florence_ignores_unrelated_alt_even_with_hf_home`）不是用例写错，
是 `resolve_offline_snapshot` 调 `snapshot_download` 时没显式指定缓存根。
huggingface_hub 在**模块导入时**把 `HF_HUB_CACHE` / `HF_HOME` 固化进 constants，
之后改环境变量（测试 monkeypatch、运行中切换缓存）都不再生效；于是
`hub_roots()` 扫 tmp 缓存，`snapshot_download` 却返回
`/mnt/h/whisper-models/hub/models--microsoft--...`，口径分裂。

v9 显式传 `cache_dir=hub_roots()[0]`，并把 hub 库缺失的情况兜住（直接走
`snapshots/` 扫描）。生成环境与模拟真机缓存下全量均全绿。

### 15.2 让程序用上真正完整的权重

| 模型 | 旧指向 | v9 实际使用 |
|---|---|---|
| florence-2-large | `microsoft/Florence-2-large`（8.2M 残片、legacy 格式） | **`florence-community/Florence-2-large`**（1.5G native） |
| joycaption-alpha-two-nf4 | `fancyfeast/...-alpha-two-hf-llava`（缺 4 个分片） | **`John6666/...-alpha-two-hf-llava-nf4`**（5.6G 预量化 NF4，自动替代） |
| （可选）beta-one | — | 把 `hf_repo` 显式覆盖为 `fancyfeast/llama-joycaption-beta-one-hf-llava`（16G）；不会自动顶替 alpha-two 配置 |

- Florence worker 把官方转换版快照**显式排在候选首位**（配置一致性校验 +
  权重完整性校验），不依赖关键词碰运气；加载信息新增 `snapshot_path`。
- JoyCaption worker 新增 `_resolve_source()`：主 repo 不完整时自动取缓存里
  **同版本** alpha-two 的可用 NF4 快照（严格 AND 关键词，排除 beta-one 与
  `.bak`），`model_load_info` 回报 `auto_alt` / `prequantized` / `snapshot_path`；
  预量化与 FP16 在线量化统一走同一套 NF4 `BitsAndBytesConfig`。
- `download_models.py` 新增 `--only joycaption-nf4`、`--only joycaption-beta-one`。

**结论：无需手填 `model_path`**，带原有环境变量重启服务后直接加载即可。

### 15.3 自检与安装向导口径修正

`check_snapshots.py`：
- 新增 **64 MiB 权重体积下限**，8.2M 的 legacy 残片不再被判"✓ 配置与权重齐全"；
  legacy 格式明确标注"与 transformers>=5 不兼容"，并打印权重体积；
- 新增「程序实际使用的权重源」段，逐模型显示自动选中的 repo 与快照路径；
- 主 repo 自身缺件但自动选源全部命中时返回 0（提示不影响加载与推理）；
- 纳入 `joycaption-nf4` / `joycaption-beta-one` 两个可选 repo。

`install_check.py` 三处误报已修：`pyyaml`/`pillow` 是发行包名，导入名应为
`yaml`/`PIL`；不再要求旧 5 环境方案（`cw-wd14`/`cw-florence2`/...）全部存在，
改为按 `CW_CONDA_ENV_MAP` / `CW_CONDA_ENV_OVERRIDE` / 当前 conda 环境检查；
权重判定改用与 worker 同口径的快照健康检查 + 有效源解析。
`/api/system/deps` 新增 `weights_detail`（含 `sources`、`effective`），
`weights` 布尔值也改为反映"实际可用"而非"目录存在"。

### 15.4 回归与下一步

`pytest -q` 现为 **144 passed, 0 warnings**（v8 的 130 + 14 个 v9 回归：
显式 cache_dir、体积下限、有效源解析、Florence/JoyCaption 实际选源、
check_snapshots 端到端、install_check 端到端"全部就绪"、deps 面板）。
干净环境与**模拟用户缓存结构**（含 8MB legacy 残片、1.5G native、缺分片
alpha-two、NF4、beta-one）两套环境各跑一遍，均 144 passed。
`ruff`、`lint-imports`、全 worker/脚本 `py_compile`、`bash -n` 与 API 端到端
冒烟全绿。

复测：换 v9 包 → `pytest -q`（应 144 全绿）→
`python scripts/check_snapshots.py` 看「程序实际使用的权重源」是否 5 个模型全 ✓ →
`python scripts/install_check.py`（应"全部就绪"）→ 重启 uvicorn 直接加载
Florence 与 JoyCaption，看 `model_load_info` 的 `snapshot_path` / `auto_alt`。

## 16. v10 迭代（JoyCaption 预量化仓库的 processor 分离）

v9 包真机反馈：**除 `joycaption-alpha-two-nf4` 外，4 个模型加载与推理全部正常**。
JoyCaption 这次权重加载已经成功（`Loading weights: 743/743`），挂在最后一步：

```
processor 加载失败（OSError: Can't load image processor for
'/mnt/h/whisper-models/hub/models--John6666--llama-joycaption-alpha-two-hf-llava-nf4/
snapshots/ad32eb70f3444f9745f135bb2695d46b8889f70d' ...）
```

### 16.1 根因：预量化仓库不带 processor 配置

截图里那个 NF4 快照的文件清单是 `.gitattributes`, `LLAMA_LICENSE`,
`LLAMA_USE_POLICY.md`, `README.md`, `config.json`, 两个 safetensors 分片,
`model.safetensors.index.json`, `special_tokens_map.json`, `tokenizer.json`,
`tokenizer_config.json`——**唯独没有 `preprocessor_config.json` /
`processor_config.json`**。`AutoProcessor` 找不到 image processor 配置就报错，
而旧代码默认 processor 与权重同目录。

而主 repo `fancyfeast/llama-joycaption-alpha-two-hf-llava` 的
`de9952a6...` 快照（8.9M，缺 4 个权重分片）恰好带全套 processor 配置。
**正确做法是：权重从 NF4 快照加载，processor 从主 repo 快照加载**——
这是预量化仓库的标准形态，不是缓存损坏。

v10 新增 `resolve_processor_source(repo, model_src)`：按「权重目录自身 →
主 repo 所有快照 → 同模型其它 repo 快照（严格 AND 关键词，不串到 beta-one）」
挑第一个含 `preprocessor_config.json` + `tokenizer_config.json` 的目录。
`_resolve_source` 不再强求权重目录自带 processor 配置；
`_resolve_processor_src` 找不到时给出带现有文件清单与补齐命令的明确诊断；
`_load_processor` 在 `AutoProcessor` 失败时还会用 `AutoTokenizer` +
`AutoImageProcessor` 手工组 `LlavaProcessor` 兜底。
`model_load_info` 新增 `processor_path` / `processor_from_weights` /
`processor_ready`，可一眼确认 processor 取自哪里。

### 16.2 顺带清掉重复量化警告

日志里 `You passed quantization_config ... but the model you're loading already
has a quantization_config attribute` 是 v9 对预量化 NF4 仍显式传 bnb 配置，
transformers 5 忽略并警告。v10 按 `_prequantized(src)` 分流：**预量化不传**
（尊重 `config.json` 里的量化段），只有 FP16 在线量化才显式传
`BitsAndBytesConfig`，避免潜在的量化配置冲突。

### 16.3 自检口径同步

`check_snapshots.py` 不再要求 `joycaption-nf4` 自带 `preprocessor_config.json`
（改为 `config.json` + `tokenizer_config.json`），并在详情里打印
「ℹ processor 配置另取：...」；「程序实际使用的权重源」段在权重与 processor
不同源时补一行 `processor ← ...`。`install_check.py` 同样打印该提示。
`effective_weight_sources` 为每个源增加 `processor_ready` / `processor_source`，
`/api/system/deps` 的 `weights_detail` 自动带上。

### 16.4 回归

`pytest -q` 现为 **154 passed, 0 warnings**（v9 的 144 + 10 个 v10 回归：
NF4 无 processor 配置的精确复现、`resolve_processor_source` 优先主 repo、
`best_snapshot`/有效源回报 processor、缺配置时的诊断文案、预量化判定、
**stub transformers 完整跑 `load_model`** 验证权重目录与 processor 目录分离且
不传 `quantization_config`、FP16 在线量化路径仍传 bnb、手工组合 processor 兜底）。
干净环境、模拟真机缓存、按用户截图文件清单精确复现的缓存三套环境各跑一遍，
均 154 passed。`ruff`、`lint-imports`、全 worker/脚本 `py_compile`、
`bash -n` 与 API 端到端冒烟全绿。

复测：换 v10 包 → `pytest -q` → `python scripts/check_snapshots.py` 应看到
`[joycaption-nf4]` 段的「ℹ processor 配置另取」与有效源下的 `processor ←` →
重启 uvicorn 直接加载 `joycaption-alpha-two-nf4` 并提交一张图，看
`model_load_info` 的 `processor_path` 指向主 repo 快照、`prequantized=true`。

## 17. v11 迭代（动态批次口径 + 静态图填充 + 工作台队列选择）

用户 v9 实测反馈（v10 同源）两点，均先做深入分析再动手，避免误伤已跑通的 5 个模型。

### 17.1 问题一：batch_size>1 且 n % batch_size != 0

**分析结论：主调度链路本来就是动态批，不是静态批。**
`_run_task` 每轮 `items[:batch_size]` 取 pending 条目（Python 切片自动截断），
`_run_batch` 把 `request["batch"]` 填为 `len(batch)`，
事件 `count` 也是 `len(batch)`；5 个真 worker 与 mock worker 全部按
`request["inputs"]` 循环或 `np.stack`，**没有任何一处按配置 batch_size 循环**。
`mock-batch` 以 (n=5, batch=2) 复现，5 个条目全 succeeded、5 条 prompt_versions、
三批 `items_running` 的 `batch_size` 依次 2/2/1。

但分析查出**三个真实缺口**，合起来正好造成"余数批没执行 / 看起来按静态推理"的观感：

| # | 缺口 | 后果 |
|---|---|---|
| 1 | `items_running` 事件报 `batch_size=配置值`，`oom_downgrade` 与 `_on_infer_error` 用配置 `batch_size` 判定/减半 | 事件面板显示 `batch_size=8` 而 `count=2`；余数批 OOM 时按 8→4 降批，既不反映真实显存压力也多走重试 |
| 2 | 无静态 batch 图兼容手段 | WD14 是唯一 `max_batch>1` 的真模型；若 ONNX 输入第一维是**固定整数**（如 `[8,448,448,3]`）而非 `"batch"`，余数批 `np.stack` 出的形状与图不匹配 → `INVALID_ARGUMENT` → 余数批 failed，观测即"最后几个没执行" |
| 3 | `record_inference_results` 用 `zip(items, outputs_items)` | 一旦引入填充批，多余输出会错位/漏写，条目页看不到结果 |

**修复（默认不改动态模型行为）**：

- 全链路区分**配置批次**与**实际批次**：事件 `batch_size`/`count` 报实际批次，新增
  `configured_batch_size` 保留配置值；OOM 降批按 `len(batch)` 减半；`items_succeeded`
  的 `count` 同样按实际批次。
- **能力协商 + 样本填充**：WD14 `load_model` 用 `static_batch_of_shape()` 判定 ONNX
  第一维，经 `MSG_READY` 回报 `static_batch` / `static_batch_size`；
  `WorkerManager._start` 存到 `mw.batch_contract`；调度器仅在
  `static_batch=True` **且**是余数批时，用最后一个样本复制补齐到
  `min(fixed, configured)`，下发 `batch_padded` 事件；成功后把 `outputs.items`
  **截断到真实条目数**再入库与写事件，填充位结果不落库。
  WD14 worker 侧另有一道兜底，任何调用路径都不会把非固定尺寸 blobs 送进静态图。
  动态图（`"batch"` 字符串维）与所有 `max_batch=1` 模型、mock 模型完全不填充。

### 17.2 问题二：工作台不能选已创建的队列

`WorkbenchView.ensureQueue()` 原为 `const qs = await api.listQueues(); if (qs.length) return qs[0].id`
——永远用第一个队列，用户在队列页创建多个队列也无从选择，任务看着像进了"全局串行队列"。

新增「④ 选择队列」卡：`n-select` 列出队列（label 带运行中/已暂停状态）、
刷新按钮、就地新建队列（新建后自动选中）；`canSubmit` 增加选中队列校验；
`submit()` 直接提交到选中的 `queue_id`，toast 带队列名。`onMounted` 与手动刷新加载队列，
提交前 `ensureQueue()` 再校验一次所选队列是否仍存在（避免队列被删后 404），
**不会覆盖用户当前选择**；仅当系统里一个队列都没有时才兜底创建「默认队列」。
页面状态保持由 v5 的 KeepAlive 负责，切走再回来不会重置所选队列。

### 17.3 回归

`pytest -q` 现为 **163 passed, 0 warnings**（v10 的 154 + 9 个 v11 回归：
非整除批次全条目+结果+事件口径、4 组 (n,batch) 覆盖、静态契约填充与结果截断、
动态契约不填充、OOM 按实际批降批、WD14 `static_batch_of_shape`、
worker 侧填充兜底、工作台队列选择源码契约）。干净环境与模拟真机缓存各跑一遍均全绿；
`ruff`、`lint-imports`、全 worker/脚本 `py_compile`、`bash -n`、
前端 SFC 组件 import / 标签 / 括号静态一致性、API 端到端冒烟全绿。

复测：换 v11 包 → `pytest -q` → 工作台选一个非首个队列提交，确认任务落在所选队列 →
WD14 以 `batch_size=8` 提交 10 张图，确认最后 2 张也有结果；
`batch_padded` 事件只在该模型回报静态契约时出现。

## 18. v12 迭代（JoyCaption 推理期 chat template 形态与 dtype 分流）

v10 包真机反馈（v11 同源）：**加载成功、`Loading weights: 743/743` 之后**，
提交任务即失败：

```
worker error code=INTERNAL message=UndefinedError: 'list object' has no attribute 'replace'
infer failed: code=INTERNAL message=UndefinedError: 'list object' has no attribute 'replace'
```

### 18.1 根因：模板要求纯字符串 content

主 repo `fancyfeast/llama-joycaption-alpha-two-hf-llava` 的
`tokenizer_config.json` / `chat_template.json` 是 **Llama 3.1 风格**模板
（开头 `{{- bos_token }}`、`date_string = "26 July 2024"`、
`{# This block extracts the system message #}`），内部会对
`message['content']` 调 `.replace(...)` 等字符串方法。worker 传的却是
OpenAI 多模态形态 `[{"type":"image"},{"type":"text","text":...}]`，
Jinja 在 list 上找不到 `replace` → `UndefinedError`，且被 `_safe_infer`
包成 `INTERNAL` 才出现在 UI。

官方推理示例（HF 模型卡、John6666 NF4 版、社区 joy2.py 等）**一律**用：

```python
convo = [{"role": "system", "content": "You are a helpful image captioner."},
         {"role": "user", "content": PROMPT}]           # 纯字符串
convo_string = processor.apply_chat_template(convo, tokenize=False,
                                             add_generation_prompt=True)
inputs = processor(text=[convo_string], images=[image], return_tensors="pt").to('cuda')
inputs['pixel_values'] = inputs['pixel_values'].to(model.dtype)
```

并明确警告 "HF's handling of chat's on Llava models is very fragile"：
图片由 `LlavaProcessor` 通过 `images=` 自动插入 image token，**不要**在文本里
手写 `<image>`，否则会出现重复 image token 导致输出质量下降。

### 18.2 顺带查出的第二个坑

旧代码 `self.processor(...).to(self.device, torch.float16)` 会把
`input_ids` / `attention_mask` 一并转成 half，embedding 层随即报
`expected Long but found Half`；官方只把 `pixel_values` 转模型 dtype。
另外 `self.processor.decode(...)` 在 `LlavaProcessor` 上不保证存在
（官方用 `processor.tokenizer.decode`）。

### 18.3 修复

| 位置 | 改动 |
|---|---|
| `build_joycaption_prompt()` | 纯文本 content 优先；捕获 `UndefinedError` 类形态错误后自动换多模态形态重试；两种都失败抛带 processor/tokenizer 类型与文件路径的诊断，**不吞** OOM 等真实异常 |
| `call_image_text_processor()` | 按官方 `text=[prompt], images=[image]` 调用，只在 `TypeError`（签名不符）时降级单值形态 |
| `cast_inputs_to_dtype()` | 复用 v6 工具：整数 token id 只转 device，浮点 `pixel_values` 转 fp16 |
| `decode_generated_text()` | `processor.decode` → `tokenizer.decode` → `batch_decode` 逐级兜底 |
| `is_chat_template_shape_error()` | 只判定模板形态类错误（UndefinedError / has no attribute / expected string），供降级用 |

图片仍由 processor 的 `images=` 传入，不在 prompt 里手写 `<image>`；
4 个已跑通的模型与 v11 的动态批次/队列选择完全不动。

### 18.4 回归

`pytest -q` 现为 **174 passed, 0 warnings**（v11 的 163 + 11 个 v12 回归：
形态错误判定、纯文本优先、**模拟真机 UndefinedError 自动降级**、结构化模板
反向降级、全失败诊断、真实异常不吞、官方列表签名与 TypeError 降级、
tokenizer.decode / batch_decode 兜底、dtype 分流保持 input_ids 整数、
**真 PIL 图 + stub 模型完整跑 `infer_batch`** 验证 caption 落库且 generate
收到的 input_ids 未转 half）。干净环境与模拟真机缓存各跑一遍均全绿；
`ruff`、`lint-imports`、全 worker/脚本 `py_compile`、`bash -n`、
前端静态一致性、API 端到端冒烟全绿。

复测：换 v12 包 → `pytest -q` → 重启 uvicorn 加载
`joycaption-alpha-two-nf4` 并提交一张图。若仍报错，贴 `worker error detail`
原文；诊断信息会带 processor/tokenizer 类型与两种形态的具体失败原因。

## 19. v13 迭代（JoyCaption 预量化 NF4 的官方推理契约）

用户 v12 实测：加载成功（743/743 权重、约 2 分钟），推理 1 秒内失败：

```
[transformers] LANCZOS resample requires torchvision >= 0.27 and processing on CPU;
it is not supported on CUDA or for torchvision < 0.27. Falling back to BICUBIC ...
RuntimeError: mat1 and mat2 shapes cannot be multiplied (1x1152 and 1x331776)
```

### 19.1 根因：把"预量化 NF4"当成"FP16 在线量化"来跑

`331776 = 1152 × 576 / 2` 正是**打包的 NF4 qweight 尺寸**——某个量化层的权重没被
bitsandbytes 解包，被当成普通 `nn.Linear.weight` 直接送进 `F.linear`。联网核对
`John6666/llama-joycaption-alpha-two-hf-llava-nf4` 官方 README 与
`joy-caption-pre-alpha-mod`、`ComfyUI_LayerStyle_Advance` 等实现后，确认两套契约不同：

| | 预量化 NF4（用户实际用的 5.6G 快照） | FP16 在线量化 |
|---|---|---|
| 加载 | `torch_dtype="bfloat16"`, `device_map=0`, **不传** `quantization_config`（config.json 自带） | 显式 `BitsAndBytesConfig` + fp16 + `device_map="auto"` |
| 显存 | 全部放 GPU，**禁止 CPU offload** | 可 `max_memory` offload |
| 图像 | **绕开 AutoProcessor**：PIL LANCZOS 384×384 → /255 → normalize([0.5],[0.5]) → bfloat16 | 正常 `LlavaProcessor` |
| 文本 | `tokenizer.encode` 后把 `image_token_index` 重复 `image_seq_length` 次，手工 `attention_mask` | `processor(text=[...], images=[...])` |
| 生成 | `generate(input_ids=..., pixel_values=..., attention_mask=..., use_cache=True, suppress_tokens=None)` | `generate(**inputs)` |

官方 README 原话："Normally you would use the Processor here, but the image module's
processor has some buggy behavior and a simple resize in Pillow yields higher quality
results"——日志里的 LANCZOS→BICUBIC 回退正是走了不该走的 processor 图像分支。
v12 的三处混用（fp16 加载、`auto`+CPU offload、processor 图像分支）任一都会让
4bit 打包权重无法解包，于是 forward 第一步报 mat1/mat2。

### 19.2 修复

`load_model` 按 `_prequantized(src)` 分流，并把契约回报到 `model_load_info`：
`inference_mode`(`nf4-native`/`fp16-online`)、`native_dtype`、`device_map`。

- **nf4-native**：`torch_dtype=bfloat16`、`device_map=0`、无 `max_memory`、不传
  `quantization_config`；从 NF4 快照单独加载 `AutoTokenizer`（官方要求），
  OOM 时给"不能 CPU offload、请释放显存或补齐 FP16 分片"的明确诊断。
- **fp16-online**：完全保留 v12 路径（显式 bnb、fp16、auto + max_memory、processor）。
- 推理期新增 `_nf4_inputs()`：compat 的 `joycaption_nf4_pixel_values()` 做官方
  PIL 预处理（无 TVF 时用 numpy 手算同样归一化），`expand_image_tokens()` 展开
  image token，手工 `input_ids`/`attention_mask`；生成带 `use_cache=True` 与
  `suppress_tokens=None`，解码用 NF4 tokenizer。
- 若仍出现 mat1/mat2 形状错误，抛带 `inference_mode`/`device_map`/`native_dtype`
  检查指引的 `WorkerFailure`，不再只给裸 RuntimeError。

v12 的模板形态自适应、v10 的 processor 配置分离、v11 的批次与队列修复全部保留；
其余 4 个模型零改动。

### 19.3 回归

`pytest -q` 现为 **181 passed, 0 warnings**（v12 的 174 + 7 个 v13 回归：
预量化判定三种 config 写法、image token 展开、官方图像预处理流水线、
**NF4 加载契约**（bfloat16/device_map=0/不传量化配置/回报字段）、
FP16 在线量化路径不回退、**真 PIL 图 + stub 模型完整跑 NF4 `infer_batch`**
验证 729 个 image token 与 generate 参数、形状错误的可行动诊断）。
干净环境与模拟真机缓存各跑一遍均全绿；`ruff`、`lint-imports`、
全 worker/脚本 `py_compile`、`bash -n`、API 端到端冒烟全绿。

复测：换 v13 包 → `pytest -q` → 重启 uvicorn 加载 `joycaption-alpha-two-nf4`
并提交一张图。`model_load_info` 应显示 `inference_mode=nf4-native`、
`native_dtype=bfloat16`、`device_map=0`；LANCZOS→BICUBIC 回退日志应消失。

## 20. v14 迭代（恢复 SigLIP vision head 的 out_proj）

用户 v13 实测：加载契约已全部对齐（bfloat16 / device_map=0 / nf4-native），
**仍报同一个错**：

```
4bit 权重未正确解包（mat1/mat2 形状不匹配）：...
RuntimeError: mat1 and mat2 shapes cannot be multiplied (1x1152 and 1x331776)
```

### 20.1 根因：漏了官方 4bit 实现的必备一步

`331776 = 1152 × 1152 / 4` —— 这不是 LLM 层的 qweight，而是 **SigLIP vision head
的 `attention.out_proj`（1152→1152）被 bitsandbytes 打包成 uint8 后的字节数**。
bnb 量化会遍历所有 `nn.Linear`，但 transformers 的 4bit 加载器**不会在 forward
里动态解包这一层**，于是它以 `(1, 331776)` 直接当 weight 送进 `F.linear`，与
`(1, 1152)` 的注意力输出相乘即报错。与 CPU offload、fp16/bf16 加载无关，
所以 v13 把 dtype / device_map / processor 契约全对齐后错误依旧。

官方所有 4bit JoyCaption 实现（`John6666/...-nf4` README、
`joycaption_vqatest1_4bit.py`、`joy-caption-pre-alpha-mod`、
`ComfyUI_LayerStyle_Advance`）在 `from_pretrained` 后都写着同一段：

```python
attention = llava_model.vision_tower.vision_model.head.attention
attention.out_proj = torch.nn.Linear(
    attention.embed_dim, attention.embed_dim,
    device=device, dtype=MODEL_NATIVE_DTYPE)
```

注释原文："Restore the model's vision's out_proj back to using `nn.Linear` from
`nn.Linear4bit`; **it is not dynamically quantizable**." 恢复成随机初始化的普通
Linear 是官方给定做法（该层权重在预量化 checkpoint 里已无法还原）。

### 20.2 修复

- compat 新增 `restore_vision_head_out_proj(model, torch, dtype, device)`：
  仅在检测到 `weight.dtype == uint8` / 类名含 `4bit` / bnb 模块时，
  用 `in_features`/`out_features`（兜底 `attention.embed_dim`）重建普通
  `nn.Linear`；已是普通 Linear 或结构不同则安全跳过，并返回诊断字典。
- worker 在 `self.model.eval()` 后、`infer_batch` 之前调用，**两条 4bit 路径
  （预量化 NF4 / 在线量化）都覆盖**；`model_load_info` 新增
  `vision_out_proj_restored` / `vision_out_proj_detail`。
- mat1/mat2 兜底诊断改为：未恢复时明确指向 out_proj 与 331776 的来历；
  已恢复仍报错则提示检查其它量化层。

v10~v13 的 processor 分离、模板形态自适应、NF4 官方推理契约、
动态批次与队列选择全部保留；其余 4 个模型零改动。

### 20.3 回归

`pytest -q` 现为 **187 passed, 0 warnings**（v13 的 181 + 6 个 v14 回归：
uint8 打包层恢复且 dtype/device 正确、普通 Linear 不动、按类名识别 Linear4bit、
vision head 结构不同时安全跳过、**完整 `load_model` 集成**验证 NF4 快照下
`vision_out_proj_restored=true` 且权重不再是 uint8、源码契约断言恢复发生在
`eval()` 之后）。干净环境与模拟真机缓存各跑一遍均全绿；`ruff`、
`lint-imports`、全 worker/脚本 `py_compile`、`bash -n`、API 端到端冒烟全绿。

复测：换 v14 包 → `pytest -q` → 重启 uvicorn 加载 `joycaption-alpha-two-nf4`
并提交一张图。`model_load_info` 应额外显示 `vision_out_proj_restored=true`、
`vision_out_proj_detail.layer=Linear(1152, 1152)`。

## 21. v15 迭代（视觉塔 out_proj 恢复改为模块树扫描）

用户 v14 实测：契约与诊断都对，但恢复没执行——

```
本次状态：{'attempted': False, 'restored': False,
          'reason': 'vision head 结构与官方 SigLIP 不同（无需/无法恢复）'}
RuntimeError: mat1 and mat2 shapes cannot be multiplied (1x1152 and 1x331776)
```

### 21.1 根因：v14 硬编码了官方 4.x 的层级路径

v14 只认 `model.vision_tower.vision_model.head.attention.out_proj`。
transformers 5.20.2 重组了视觉塔（可能去掉 `vision_model` 中间层、改用
`SiglipVisionTransformer` 直接挂载等），该路径不存在 → 恢复直接跳过，
打包的 uint8 权重仍在 forward 里被 `F.multi_head_attention_forward` 当作
普通 weight 使用。这也解释了为什么 v13 对齐 dtype/device_map/processor 后，
v14 补了官方步骤却仍报同一个形状错误。

`nn.MultiheadAttention.forward` 通过 `F.multi_head_attention_forward` 直接取
`self.out_proj.weight`，**绕过 `Linear4bit.forward`**，所以 bnb 的解包钩子
永远不会作用于这一层——必须把它换成普通 `nn.Linear`。

### 21.2 修复：不再猜路径

`restore_vision_head_out_proj()` 改为遍历 `named_modules()`（stub 用属性递归兜底）：

- 收集视觉塔下所有带 `weight` 的模块，标记 `uint8` / 类名含 `4bit` /
  bnb 模块的候选；
- 首选名为 `out_proj` 的打包层；若新版本改了名字/层级，则退而恢复视觉塔下
  所有打包线性层（上限 8 个），`scan_mode` 回报 `out_proj` /
  `all-packed-vision` / `none`；
- **绝不触碰 LLM 的 4bit 权重**（8GB 显存红线）；
- 命中后优先调用 `bitsandbytes.functional.dequantize_4bit` **还原真实权重**，
  避免官方脚本随机初始化 `nn.Linear` 带来的画质损失；bnb 不可用或解包失败
  才回退到普通 Linear；
- 从 `quant_state.shape` 推 in/out features，兜底按 `uint8 numel = out*in/2`
  反推；替换时同步 `_modules` 注册，保证后续 forward 看到新层；
- 扫描不到时回报 `vision_head_hints`（视觉塔里含 head/attention/out_proj 的
  模块名），下一轮可直接定位。

`model_load_info.vision_out_proj_detail` 现在含 `scanned` / `vision_modules` /
`candidates` / `scan_mode` / `repaired`，mat1/mat2 兜底诊断也带这份状态。

### 21.3 回归

`pytest -q` 现为 **197 passed, 0 warnings**（v14 的 187 + 10 个 v15 回归：
v5 无 vision_model 层布局、v4 官方布局仍支持、无候选时回报模块名、
**改名层的 all-packed-vision 回退**、不解包 LLM 权重、bnb 解包还原真实权重、
解包失败回退、无 quant_state 时按 numel 推断、worker 诊断契约、模块导入）。
干净环境与模拟真机缓存各跑一遍均全绿；`ruff`、`lint-imports`、
全 worker/脚本 `py_compile`、`bash -n`、API 端到端冒烟全绿。

复测：换 v15 包 → `pytest -q` → 重启 uvicorn 加载 `joycaption-alpha-two-nf4`
并提交一张图。`model_load_info` 应显示 `vision_out_proj_restored=true`，
`vision_out_proj_detail.scan_mode` 为 `out_proj` 或 `all-packed-vision`，
`repaired[].dequantized=true` 表示真实权重已还原。

## 22. v16 迭代（全模型事实选目标 + 推理期运行时自愈）

用户 v15 实测：加载期恢复已执行（诊断显示"本次已按官方做法恢复
out_proj"），**仍报** `mat1 and mat2 shapes cannot be multiplied
(1x1152 and 1x331776)`。

### 22.1 根因：v15 恢复的那一层不是真正炸的那一层

v15 有两个收敛过早的地方：只在名字含 `vision` 的模块下扫描；且一旦找到
`out_proj` 打包层就只修这些（`named or ...[:8]`）。transformers 5 的
`LlavaForConditionalGeneration` 可能把触发错误的那层挂在不带 vision 的路径下
（如 `image_head` / `multi_modal_projector`），或存在多个打包层——v15 修了
decoy，真凶仍在 forward 里。

不再猜路径，改用 PyTorch 的**确定性事实**：`nn.MultiheadAttention.forward`
通过 `F.multi_head_attention_forward` 直接取 `self.out_proj.weight`，
**绕过 `Linear4bit.forward`**，所以只有这一族层会把 uint8 打包权重
（1152×1152/4 = 331776）当普通 weight 送进 `F.linear`。

### 22.2 修复

`restore_vision_head_out_proj()` 改为**全模型扫描**：
- `isinstance(mod, torch.nn.MultiheadAttention)` 的 `out_proj` 显式补进模块表
  （`named_modules()` 不一定下探到 MHA 的普通属性）；
- 目标集合合并去重并**全部恢复**（上限 12）：
  `MHA.out_proj` > 任何名为 `out_proj` 的打包层 > 视觉塔打包层 >
  `head`/`attention` 路径打包层；`scan_mode` 回报
  `mha-out-proj` / `named-out-proj` / `all-packed-vision` /
  `all-packed-head` / `none`；
- 仍**绝不触碰 LLM 的普通 4bit 线性层**（8GB 红线），但新增只读
  `all_packed` 清单（最多 40 条，含 in/out/shape/restored 标记）用于诊断；
- 扫描不到时回报 `vision_head_hints` / `mha_modules`。

**运行时自愈**：`infer_batch` 捕获到 mat1/mat2 且为 `nf4-native` 时，
再扫一次全模型并**重试 generate 一次**（无状态推理，安全）；自愈成功则
正常产出 caption。若仍失败或无可恢复层，抛带
`scan_mode` / `candidates` / `mha_modules` / `all_packed` /
`vision_head_hints` 的完整诊断——下一轮可直接指名，不必再猜。

### 22.3 回归

`pytest -q` 现为 **205 passed, 0 warnings**（v15 的 197 + 8 个 v16 回归：
vision 命名空间之外的真凶层、LLM 4bit 权重不解包、按
`isinstance(MultiheadAttention)` 识别、无打包层时的诊断、
**完整 `infer_batch` 首次 generate 抛形状错 → 自愈扫描 → 重试成功**、
无可恢复层时抛带 `all_packed` 的诊断、`all_packed` 只列不改、
源码契约断言两处 `restore_vision_head_out_proj(` 调用）。
干净环境与带真机 `HF_HOME`/`CW_CONDA_ENV_OVERRIDE`/`CW_CONDA_ENV_MAP`
变量各跑一遍全绿；`ruff`、`lint-imports`、全 worker/脚本 `py_compile`、
`bash -n`、API 端到端冒烟全绿。

复测：换 v16 包 → `pytest -q` → 重启 uvicorn 加载
`joycaption-alpha-two-nf4` 并提交一张图。`model_load_info` 的
`vision_out_proj_detail.scan_mode` 若为 `mha-out-proj` 且
`repaired` 含多层，说明真凶已在加载期被覆盖；若靠运行时自愈成功，
服务端日志会有 `NF4 运行时自愈扫描` 一行。

## 23. v17 迭代（批量上传分片 + 条目详情展示原图）

用户 v15 反馈（v16 同样存在，与模型无关）：

1. 一次选 23 张图提交 → `POST /api/uploads` 413；减到 13 张正常。
2. 任务/历史页点进条目详情看不到推理用的图片，希望显示原图；文件不存在时给提示。

### 23.1 413 的来龙去脉与修复

`413` 来自 v5 清 C 级遗留时加的 `uploads.max_files`（默认 20），而
`WorkbenchView` 把整批文件塞进一个 `FormData` 一次 POST。与所选模型、
单文件体积、动态批次都无关，所以"不管选择什么模型"都复现；13 < 20 正好通过。

| 层 | 改动 |
|---|---|
| `settings.DEFAULTS` | `uploads.max_files` 20 → **200**（单次请求上限，不是一次选图总数上限） |
| `api/uploads.py` | 显式 `None` 判定（配 0 按 0 处理，不被 `or` 悄悄回默认）；413 文案带"设置 → 上传"指引 |
| `api/client.ts` | `uploadFiles()` 先读设置，按 `min(max_files, 20)` **自动分片**，顺序拼接结果；拿不到设置时按 20 保守分片 |
| `SettingsView.vue` | 新增「上传」区：`单次上传上限` / `单文件上限 (MB)` 可编辑并保存 |
| `stores/app.ts` | 旧设置缺 `uploads` 段/字段时补默认，保证设置页与分片逻辑不崩 |

413 语义完整保留：显式把 `max_files` 配小、单文件超 `max_file_mb` 仍拒绝。
前端分片后每批不超过配置值，因此**一次选图总数不再受单次上限约束**。

### 23.2 原图展示（安全只读）

新增两个只读端点，任务页 / 历史页 / 任务详情页点击条目进入的
`ItemDetailView` 共用，一处改动全部生效：

- `GET /api/items/{id}/image-status` → `{available, reason, url, thumb_url,
  filename, size_bytes, media_type}`；前端据此决定渲染 `<img>` 还是
  `n-alert` 提示，**不依赖 img onerror 猜原因**。
- `GET /api/items/{id}/image?thumb=1` → 原图字节（有缩略图时用缩略图，
  否则回退原图），带 `Cache-Control: private, max-age=300`。

安全口径与创建任务的白名单完全一致：`data_dir()` + `objects_dir()` +
`paths.allowed_source_dirs`，`resolve()` 后的真实路径必须落在这些根内，
否则不展示（symlink 模式指向外部白名单目录可正常展示）。文件被引用计数删除、
移动或符号链接断开时返回"源文件已不存在：…（可能已被删除、移动或符号链接断开）"。

一个容易漏的细节：上传链路的 objects 文件名是 **sha256 digest、无扩展名**，
`mimetypes` 会返回 None；`_guess_media()` 按文件头嗅探
PNG / JPEG / WEBP / BMP / GIF，避免 `application/octet-stream` 让浏览器
`<img>` 不渲染。前端另提供「在新窗口打开原图」，并有 `@error` 兜底提示。

### 23.3 回归

`pytest -q` 现为 **218 passed, 0 warnings**（v16 的 205 + 13 个 v17 回归：
23 张一次 POST 成功、配小限额仍 413、配 0 不被回默认、默认值为 200、
前端分片与设置页契约、**完整链路 image-status/image 字节与 media_type**、
thumb 请求、删文件后提示、白名单外路径不展示、无 source_ref 提示、
**symlink 存储模式原图可展示且删原文件后给提示**、条目页契约）。
干净环境与带真机变量各跑一遍全绿；`ruff`、`lint-imports`、
全 worker/脚本 `py_compile`、`bash -n`、27 个 `.vue`/`.ts` 文件标签与括号
一致性检查 0 错误、API 端到端冒烟（含新端点抽查）全绿，服务端日志 0 错误。

复测：换 v17 包 → `pytest -q` → 重启 uvicorn + 前端 → 一次选 23 张提交
（应自动分 2 批，无 413）→ 任务/历史页点进任一成功或失败条目，
应显示原图与文件名/大小；若源文件已删，显示黄色提示。

## 24. v18 迭代（manifest 环境固化为打包口径 + 环境软件包文档随包交付）

按用户实测环境，把 5 份 `models/<id>/manifest.yaml` 的 `env.conda_env_name`
直接写死，**以后每次打包保持此口径**：

| 模型 | `conda_env_name` |
|---|---|
| `florence-2-large` | `vision_models` |
| `joycaption-alpha-two-nf4` | `vision_models` |
| `qwen25-vl-3b-fp16` | `vision_models` |
| `wd14-vit-tagger-v3` | `vision_models` |
| `qwen25-vl-3b-awq` | `cw-awq` |

同时把 `python_version` 从 `"3.11"` 对齐成 `"3.10"`（用户两个环境均为
Python 3.10；该字段目前只作文档记录）。

### 24.1 启动方式简化

v18 起 **直接启动即可**，不再需要 `CW_CONDA_ENV_OVERRIDE` /
`CW_CONDA_ENV_MAP`：

```bash
conda activate vision_models
uvicorn app.main:app --host 127.0.0.1 --port 8321
```

这两个变量保留为临时联调后门，优先级仍是
`CW_CONDA_ENV_MAP[model_id]` > `CW_CONDA_ENV_OVERRIDE` > manifest。
**不要沿用 v4~v17 的旧命令** `export CW_CONDA_ENV_OVERRIDE=vision_models`：
它会把 AWQ 也拉回 `vision_models`，触发
`ImportError: cannot import name 'no_init_weights'`。
`install_check.py` 检测到该冲突会打 `[WARN]`。

`install_check.py` 现在直接读 5 份 manifest 检查解析后的环境，逐模型打印
「模型 → conda 环境」；`/api/models` 与 `/api/system/deps` 显示同一口径。

### 24.2 新增文档 `docs/conda-env-packages.md`

按用户提供的两份 `pip list` 整理，随每次打包交付：

- §2 两个环境的**完整包清单**（原样保留，便于 diff）；
- §3 关键包版本对比（transformers 5.20.2 / 4.51.3、hub 2.6.0 / 0.36.2、
  onnxruntime-gpu、bitsandbytes、autoawq 等）；
- §4 **5 个模型各自对应的环境、后端、有效权重源与运行软件包**；
- §5 新模型登记规范（图像反推文本 / 视频反推文本模板，含抽帧链路、
  输入形态、显存、缓存等视频专属字段）；
- §6 用户提供新环境信息后的文档更新流程。

已知口径差异：`scripts/create_env_2.sh` 固定保守组合
`huggingface_hub==0.34.4` + `datasets==3.6.0`；用户实测为 `0.36.2` +
`5.0.1`（`import awq` 与 AWQ 加载/推理均通过），两组均可用，文档已注明。

`docs/env-matrix.md` 顶部与启动方式章节同步改为「manifest 即权威源」，
并链接到新文档；其余历史排查记录保留。

### 24.3 回归

`pytest -q` 现为 **229 passed, 0 warnings**（v17 的 218 + 11 个 v18 回归：
5 份 manifest 声明值与 `python_version`、旧 5 环境名无残留、无覆盖时解析=
manifest、`/api/models` 口径、install_check 读取/打印映射/旧 override WARN、
完整包清单关键版本、逐模型小节、新模型登记模板与打包口径、README 引用）。
干净环境全绿；`ruff`、`lint-imports`、`py_compile`、`bash -n` 全绿。

## 25. v19 迭代（JoyCaption NF4：全量恢复所有打包 out_proj）

用户 v16 真机日志把最后一轮谜底揭开了：

```
4bit 权重未正确解包（运行时自愈后仍失败）：scan_mode=named-out-proj,
repaired=[{'name': 'model.vision_tower.encoder.layers.12.self_attn.out_proj',
           'previous': 'Linear4bit', 'previous_weight_dtype': 'torch.bfloat16',
           ... 'dequantized': True}, {'name': '...layers.13...'}, ...]
```

### 25.1 根因：不是修错层，是**分批修永远追不上**

- `previous_weight_dtype: torch.bfloat16` → 该 NF4 检查点用了
  `bnb_4bit_quant_storage=bfloat16`，每元素装 4 个 4bit 值，打包权重
  shape `(1, 1152*1152/4 = 331776)`，**并不是 uint8**。
  `dequantize_4bit(w, quant_state)` 已能还原真实权重（`dequantized: True`），
  与 dtype / device_map / processor 契约都无关。
- SigLIP/CLIP 视觉塔有 24+ 个 `encoder.layers.N.self_attn.out_proj`，
  而 v16 的 `order[:12]` 上限导致加载期只修前 12 个、运行时自愈再修
  12 个，剩下的仍在 forward 里 —— 这正是日志里 repaired 从
  `layers.12`、`layers.13` 开始、且"修了仍报同样错"的原因。
- transformers 5 的 `self_attn` 未必是 `nn.MultiheadAttention` 子类，
  只靠 `isinstance` 会漏。

### 25.2 修复（对齐用户"方案一"）

`restore_vision_head_out_proj()`：
1. MHA 识别 = `isinstance` + duck typing（类名含 multiheadattention，或
   同时有 `out_proj` 与 `embed_dim`），显式把 `out_proj` 补进模块表；
2. **去掉 12 上限**：所有打包 `out_proj` / `MHA.out_proj` 一次全恢复
   （实测 27 个 1152×1152 投影，bf16 约 70MB），仍**绝不触碰** LLM 的
   其它 4bit 线性层；视觉塔的 `q_proj/k_proj/v_proj/fc1/fc2` 是作为
   module 调用、`Linear4bit.forward` 会自行解包，不能全量解包；
3. 解包链 `bnb.functional.dequantize_4bit` → `Params4bit.dequantize()`
   （应对 transformers 5.4~5.5 边车键改名导致 quant_state 丢失）→
   官方回退（随机初始化普通 `nn.Linear`）；
4. 替换后 **复查** `remaining_packed_out_proj`，并回报
   `repaired_count` / `out_proj_target_count` / `scan_mode` / `all_packed`。

worker：新增 `_restore_out_proj_fully()` 循环收敛（最多 4 轮），
加载期与推理期自愈都走它；自愈最多重试 2 轮，每轮重新扫描。
`model_load_info` 新增 `vision_out_proj_repaired_count` /
`vision_out_proj_remaining`。

**未采用**用户方案二（降级 transformers）：`vision_models` 里另外 4 个
模型依赖 transformers 5.20.2 的原生能力，降级会一起坏掉；
方案三（`llm_int8_skip_modules`）只对**在线量化**路径有效，本模型权重
已是预量化打包形式，跳过量化配置无法还原既有权重。

### 25.3 回归

`pytest -q` 现为 **239 passed, 0 warnings**（v18 的 229 + 10 个 v19 回归：
27 层全量恢复且无残留、40 层无上限、`all_packed` 只列不改、
quant_state 丢失时 `dequantize()` 兜底、duck-typed MHA 识别、
bf16 quant_storage 形状推断、**worker helper 收敛**、
**完整 `infer_batch` 首报形状错 → 全量恢复 → 重试成功**、
**完整 `load_model` 27 层全修复且 load_info 汇总字段**、源码契约断言）。
干净环境与带真机变量各一遍全绿；`ruff`、`lint-imports`、
`py_compile`、`bash -n`、API 端到端冒烟全绿，0 日志错误。

复测：换 v19 包 → `pytest -q` → 重启 uvicorn 加载
`joycaption-alpha-two-nf4` 并提交一张图。`model_load_info` 应显示
`vision_out_proj_repaired_count >= 24` 且
`vision_out_proj_remaining=[]`；若靠运行时自愈成功，日志会有
`NF4 运行时自愈扫描` 一行且 `remaining_packed_out_proj=[]`。

## 26. v20 / I1 · 基础平台第一批（M1：WP1–WP4、WP18、WP21）

按 `docs/dev-plan.md` 开工的第一批，**只新增，不改 v19 已跑通链路**。

- **WP1**：`003_platform.sql` 建 14 张平台表（本轮启用 providers / secrets /
  local_services / param_fields / param_presets / mirrors / download_tasks，
  其余供 I3/I4）；settings 增 `ui.language` / `generation.storage_policy` /
  `keyvault` / `services`；`app/core/keyvault.py` 用标准库实现
  PBKDF2 + CTR(HMAC keystream) + Encrypt-then-MAC 的**本机加密落库**，
  不新增 pip 依赖，Key 不进日志/事件/SSE/异常，API 只回 `****`；
  启动 `ProviderRegistry.load_all()` 自动恢复，失败标 degraded 不阻塞启动。
- **WP2**：`app/providers/` Adapter 框架、`OpenAICompatAdapter` /
  `OllamaAdapter` / `LlamaServerAdapter` / `TranslateAdapter`；
  规范化语义键 `output_limit` 按后端序列化成 6 种别名；
  Ollama 兼容层不支持字段显式禁用、llama.cpp 启动层只读、
  原生 `images` 自动剥离 data URI 前缀；六层连通性测试结构化回报。
- **WP3**：`/api/providers` CRUD / 六层测试 / 导入导出（导出保留 `****` 占位、
  导入不覆盖已有 id）；33 个云厂商与本地后端预设；`ProvidersView.vue` 替换占位页。
- **WP4**：云翻译 Provider 预设 + LLM 翻译兜底（不安装本地 LibreTranslate），
  结果写 `generations`。
- **WP18**：`LocalServiceManager` 检测 Ollama `/api/version|tags|ps|show` 与
  llama-server `/health|props|v1/models`，`manual`/`managed` 双模式随时切换；
  WSL 不管理 Windows 进程，启动层只读并标注「需 Win 侧重启生效」。
- **WP21**：`DownloadManager` —— Ollama `/api/pull` NDJSON 逐层进度
  （`total` 是当前层不是全模型）与 HF `tqdm_class` 字节级进度统一转
  SSE 事件；取消/续传/换源/Gated 指引/磁盘预估；镜像注册表内置
  **HF-Mirror 公益镜像为推荐项**，`unverified` 源需真机探测；
  自定义镜像仅 https、禁 IP/内网/凭据；HF 侧用 `endpoint=` 逐次传，
  **不改 `HF_ENDPOINT`、不重启服务**。

前端新增 `/services` 页（本地服务卡片 + 下载中心 + 镜像清单），
`/providers` 由占位页换成实页；`docs/dev-plan.md` 为后续 WP 的执行依据，
上位设计与三份调研/镜像清单同步进 `docs/`。

**回归**：`pytest -q` **275 passed, 0 warnings**（239 基线 + 36 条 I1 契约锁）；
`ruff` / `lint-imports` / `py_compile` / 前端标签括号一致性 / API 端到端冒烟全绿，
0 日志错误。基线里 `[1,2]` 两条迁移断言同步更新为 `[1,2,3]`。

复测：`conda activate vision_models` → `pytest -q` → 启动 uvicorn + 前端 →
`/providers` 加一个本地 Ollama Provider 做连通性测试 → `/services` 检测服务、
用 HF-Mirror 下一次小文件看双层进度 → 取消后续传验证。

## 27. v21 / I2 · 视频反推 P0（M2：WP5–WP7）

按 `docs/dev-plan.md` 的第二批落地：**FFmpeg 抽帧 + Qwen2.5-VL-3B 多图消息 +
两段式文本 LLM 归并**，不新增 conda 环境、不引入 MiniCPM int4 / SkyCaptioner。

- **WP5**：`004_video_frames.sql` 给 items 加 `video_extract_json`、建
  `video_segments`；`ffmpeg_probe.py` 用 ffprobe 取时长/FPS/分辨率/编码，
  缺 ffmpeg 与解码失败都返回结构化错误且错误原文去掉本地路径；
  `video_frames.py` 支持固定 FPS / 关键帧 / 场景变化三策略，帧时间戳文本
  `frames.txt` 落盘，帧登记为 `assets` + `item_assets(role=frame)`；
  `max_pixels` 按**总像素宽×高**等比缩放并对齐 28 的倍数，
  给出 1/4/8/16 帧显存阶梯**估算**与 offload 互斥提示。
- **WP6**：5 份 manifest 增 `input_mode` 与 `video` 节（8 帧 / 1.0 FPS /
  `max_pixels=401408` / `max_new_tokens=512`）；**只有两个 Qwen2.5-VL-3B
  形态声明 `video.supported=true`**，其余三份明确 false，界面不误导。
  `frame_messages.py` 构造交错 `[帧N HH:MM.mmm]` 文本与多图消息，
  单图输入退化为与 v19 完全一致的两元素 content；两个 qwen worker 通过
  `BaseWorker.messages_for` 接入；scheduler 仅在条目有抽帧快照时把
  `frames` 附到 `request.inputs`，图片链路逐字节不变。
- **WP7**：`video_merge.py` 把分段局部描述交给文本 LLM 归并
  （默认可用本地 Ollama `qwen2.5:7b` / `llama3.1:8b`）；
  无可用 LLM 时降级为拼接并标 `degraded`，不伪装成模型归并；
  归并结果写 `generations` 与 `prompt_versions`（进版本快照）。
  工作台 ① 改为「图片反推 / 视频反推」双 tab，`display-directive=show`
  保证切 tab 不重置状态；`VideoTaskPanel` 提供上传→探测→参数→模型/队列→
  提交→重试→任务回链的完整交互。

新增端点：`/api/uploads/video`、`/api/videos/tools|probe|vram-ladder|extract|merge|tasks`、
`/api/videos/segments/{item}`；视频路径白名单沿用 v17 原图端点口径
（data/ + objects/ + `paths.allowed_source_dirs`），视频上传沿用
`uploads.max_files` / `max_file_mb` 限额与 sha256 去重。

**回归**：`pytest -q` **299 passed, 0 warnings**（275 基线 + 24 条 I2 契约锁）；
`ruff` / `lint-imports` / `py_compile` / 前端标签括号检查 / API 冒烟全绿；
干净环境与带真机变量（`CW_OFFLINE=0`、`HF_HOME`、`CW_CONDA_ENV_MAP`）各一遍全绿。

**复测（需真机）**：Win11 侧装好 ffmpeg 后，在工作台「视频反推」tab 上传一个短视频
→ 探测 → 选 `qwen25-vl-3b-fp16`（或 awq）与队列 → 提交，
检查抽帧帧数 ≤8、`frames.txt` 时间戳、条目收到多图描述；
长视频再看分段归并结果是否出现在条目版本快照里。
1/4/8/16 帧阶梯目前是估算版，**真机 OOM 边界留待 WP15 压测**。

## 28. v22 · 两个用户新增需求 + I3 模板体系第一批

### 28.1 需求 1：主题太少 → 52 套内置 + 用户自定义

**已确认并实现**。`web/src/theme/themes.ts` 由 24 个色系 × 暗/亮两套（48）、
2 套默认、2 套特色（OLED 纯黑 / 纸墨）组成 **52 套内置主题**，按
「默认/绿系/蓝系/紫系/红粉系/橙棕系/黄绿系/特色/自定义」分组；
`max_pixels` 之类的实话原则同样适用于这里：主题只由 8 个 CSS 变量构成。
自定义主题落 `themes` 表（`005` 迁移加 `is_dark`），`/api/themes` 提供
CRUD 与批量导入；**只接受 8 个已知变量且值必须是颜色字面量**，
拒绝 `;` / `url()` 等任何其它 CSS，防注入。
`ThemesView.vue` 支持搜索/暗亮筛选/色卡预览、新建、以内置为蓝本另存、
8 个颜色拾取器编辑、即时预览、删除、JSON 导入导出；
选择结果写 localStorage 并同步 `settings.general.theme_id`（W5 遗留项收口）。

### 28.2 需求 2：「重新检测」会不会检测 WSL Ubuntu 里的 ollama / llama.cpp

**直答：v21 不会。** 原来的「重新检测」只按
`services.candidate_endpoints` 里的 HTTP 端点探测（默认
`127.0.0.1:11434` / `127.0.0.1:8080`）。你在 WSL Ubuntu 里**装了但没启动**
服务时，页面看不到任何痕迹；只有服务在监听端口才会被探到。

**v22 已补上，明确支持你准备安装的方式**：
- `005` 迁移新增 `service_installs` 表；`local_installs.py` 探测 WSL 本机
  二进制（`which` + 常见路径 + 可配置 `services.local_probe.custom_paths`）、
  `ollama --version` / `llama-server --version`、端口监听状态（**只探本机回环**，
  不扫描内网），结果落库并在 `/services` 新增「WSL Ubuntu 本机安装检测」卡片；
- 页面「重新检测」与 `POST /api/services/probe` **同时跑两套探测**：
  Win11 侧 HTTP 端点 + WSL 本机安装态；
- 装好但没启动：显示 `installed`、二进制路径、版本与启动命令模板（可复制）；
  managed 模式下可用「受控启动」拉起 **WSL 自己的**进程，
  命令由服务端按 kind 生成、不接受任意命令，模型路径过白名单，
  pid 文件记录后可用「停止本程序启动的进程」结束；
- **硬边界不变**：不启停 Windows exe、不读 stdout、不代改 Win 侧环境变量；
  Win11 侧服务仍只读，`llama.cpp` 启动层参数只读展示。

### 28.3 按计划进入 I3（M3 · WP8–WP10、WP19）第一批

- `template_catalog.py`：**29 个模板 ID**（调研清单 28 个 +
  有官方 cheat sheet 依据的 `hailuo_director`）、**6 个 grammar_family**
  （tag_sd / nl_sd3_flux / struct_qwen / param_mj / nl_plain / shot_motion）、
  **15 条校验规则**与 8 组**从官方指南口径抽取**的词表（不自造）；
- `template_engine.py`：四层 `raw → normalized → rendered → user_edits`，
  三模式 `strict_template` / `llm_fields` / `llm_rewrite`；
  同一份 raw 可渲染成 SD 标签串 / Flux 自然语言 / Qwen-Image 结构化中文 /
  MJ 参数尾缀；跨族括号自动清洗、I2V 丢弃外观与场景字段、
  `text_to_render` 一律加引号、引用按族换语法；LLM 失败降级并标 degraded；
- `instructions.py`：polish/condense/expand/enrich/summarize 五种指令，
  默认走本地 Ollama，无 Provider 时原样返回并明确提示，不伪装成已加工；
- `api/templates.py`：CRUD、版本快照、字段 diff、乐观锁、回滚（生成新版本）、
  渲染/校验/指令；`TemplatesView.vue` 替换占位页，提供筛选、详情、
  四层渲染试验、校验 findings、diff/回滚、指令与规则/词表查看。

口径说明：计划写「29 个模板 = 15 图像 + 14 视频」，调研清单实际是
14 图像 + 14 视频；补入 `hailuo_director` 后为 **14 图像 + 15 视频 = 29**，
总数一致、分布以本节为准。

**回归**：`pytest -q` **346 passed, 0 warnings**（317 基线 + 29 条 I3 契约锁，
其中 v22 两个新增需求共 18 条锁）；`ruff` / `lint-imports` / `py_compile` /
前端标签括号 / API 端到端冒烟全绿。前端检查仅剩 `SchemaForm.vue` 两处
历史 `=>` 属性导致的静态检查误报，与 v21 相同、非本轮引入。

### 28.4 复测建议（真机）

1. `/themes` 切几套暗/亮主题，新建一套自定义主题后刷新页面确认仍在；
   导出 JSON 再导入，确认重复 id 被跳过；
2. 在 WSL Ubuntu 里 `curl -fsSL https://ollama.com/install.sh | sh`
   安装但不启动 → `/services` 点「重新检测」应显示 `installed` 与二进制路径；
   把对应服务切「系统接管」后点「受控启动」，确认端口在监听、
   再点停止确认 pid 记录被清掉；
3. `/llm-templates` 用同一段 raw 分别渲染 `sd15_tag` / `flux1_nl` /
   `qwen_image_struct` / `midjourney_param`，看四路差异与 15 条规则 findings；
   改示例文本保存后查看 v1/v2 diff 与回滚。

下一阶段按计划为 **I4 / M4 条目详情闭环**（WP11–WP13、WP17、WP20、WP22）。

## 29. v23 · I4 条目详情闭环（M4 / WP11–WP13、WP17、WP20、WP22）

本轮不动你正在准备的真机环境：**没有引入新 conda 环境、新模型或推理依赖**，
新增能力全部运行在服务端解释器，沿用既有 fastapi / httpx / sqlite 基线。

### 29.1 WP11 来源选择器 + generations 状态机

- 条目详情新增「来源选择器 / 生成与加工」入口，来源层固定为
  **raw / normalized / rendered / user_edits** 四层；可从任意历史版本取文本；
- 复制 / 翻译 / LLM 加工（polish、condense、expand、enrich、summarize）
  都写 `generations` 并**自动关联回条目**（决策 4）：生成新版本快照、
  更新 `items.current_version_id`，逐版可查看；
- 状态机 `pending → running → succeeded/failed/cancelled/expired`，
  非法跃迁（如终态回退 running）直接拒绝；翻译无云 Key 且无 LLM 时
  结构化失败，LLM 加工无 Provider 时原样返回并标 degraded，不伪装成已加工。

### 29.2 WP12 异步生成（万相/即梦 + ComfyUI）

- `AsyncTaskAdapter`：提交带 **`X-DashScope-Async: enable`**；
  `ComfyUIAdapter`：走 `/prompt` 与 `/history/{prompt_id}`；两者都已接入
  `ProviderRegistry.adapter()`，`async_task` / `comfyui` 类型的 Provider 可用；
- **不重复提交**：同 provider + item + 参数指纹的未终态任务直接复用；
  **轮询间隔 15s**（未到间隔不发起请求）；`task_id` / 结果链接 **24h 有效**
  写入 generations；URL 一律脱敏（只留 scheme://host/path，去掉
  query / userinfo / 凭据），事件、快照、列表里都不出现明文；
- 未终态任务超 24h 标 `expired` 并写 `TASK_EXPIRED`，不盲轮询。

### 29.3 WP13 资产画廊与生成物回写

- `assets` 分 `local` / `remote_url`，角色 source/frame/generated/translated；
  **引用计数以 `item_assets` 为唯一真相**，`assets.ref_count` 为派生缓存，
  每次变更后同步，避免两处漂移；
- 预览只读且走路径白名单（data/ + objects/ + `paths.allowed_source_dirs`），
  与源图展示同一套安全口径；图片/视频按文件头嗅探 media_type；
- 生成物落盘后登记为本地资产并**写回版本快照**，版本与关联不丢。

### 29.4 WP17 双语使用指南

- `HelpRegistry` 共 **10 章 59 条**（design-v2 §6.2 八章 + 「目标风格手册」
  + 「镜像与下载」），每条 `{key, zh, en, context}`，**同一 key 双列齐全**；
  `/help` 页支持中英切换、章节筛选、全文搜索、`?key=` 深链，
  **切语言不重置页面与筛选**；字段级 `?` 可深链到 `param_fields.help_key`；
- 事实点沿用调研口径，不自造：max_pixels 是总像素、Qwen-Image 1300 token、
  15s 轮询、24h 过期、8 帧安全阀、Hailuo 15 个方括号命令等。

### 29.5 WP22 预设编辑器与存储策略

- `param_presets` 编辑器：**另存 → 编辑 → 应用 → 快照还原**，
  内置预设只读（改前先另存），每次编辑/还原前写 `param_preset_versions` 快照，
  还原不改变 id、只回写并生成新版本；`scope_json` 可限定
  grammar_family / task_type，与 29 个模板 ID 联动；
- 存储四态 `always_local` / `url_only` / `url_then_local` / `auto`；
  `url_only` 下显示倒计时，到期标 **expired** 但**条目详情仍显示关联与版本**，
  可「立即转存」把结果链接换成本地资产；任务支持取消。

### 29.6 WP20 视频目标风格模板

- **15 个视频模板**（v22 的 29 模板中 14 图像 + 15 视频），
  `shot_motion` 族字段映射按调研 §3.5：I2V **丢弃 subject / subject_details /
  scene**，只写运动与约束；`text_to_render` 加引号；引用按族换语法；
- 引用编号**按上传顺序**（不按提示词提及顺序），Seedance 最多 12 参考槽；
  无声模型（Wan2.2 等）过滤台词/BGM，音画同 pass 族才输出 audio；
  镜头词表从官方指南口径抽取（Hailuo 15 命令、Wan2.2 光源/运镜、
  HunyuanVideo 运镜），**不自造**；方括号指令校验「单括号单动作，
  同括号内逗号表示同时执行」；
- 同一视频反推可**四路渲染**：Wan T2V / Wan I2V / Hailuo 方括号运镜 /
  Seedance @引用，各自带校验 findings 与词表信息。

### 29.7 页面与回归

新增 `/generations`、`/presets`、`/video-templates`、`/help` 四个页面；
`/items/:id` 增「关联生成任务」「资产画廊」两区块与立即转存按钮；
侧栏加长后可滚动，`KeepAlive` 保状态逻辑不变。

`006_generation_closure.sql` 为幂等加列/加表迁移，迁移版本到 6；
`pytest -q` **387 passed, 0 warnings**（346 基线 + 41 条 I4 契约锁）；
`ruff` / `lint-imports` / `py_compile` / 前端标签括号 / API 端到端冒烟全绿，
干净环境与"带真机 `HF_HOME` / `CW_CONDA_ENV_*`"两套各跑一遍。
前端检查仅剩 `SchemaForm.vue` 两处历史 `=>` 属性导致的静态检查误报，
与 v21/v22 相同、非本轮引入。

### 29.8 复测建议（真机，可与 v22 复测合并做）

1. `/generations` 填条目 ID → 读取来源 → 分别复制/翻译/LLM 加工，
   回 `/items/:id` 确认版本历史新增且当前版本指向最新；
2. 在 Provider 页新建一个 `async_task` 或 `comfyui` 类型 Provider，
   提交两次同参数提示词，确认第二次「复用已有任务」；点轮询确认
   15s 间隔生效，成功后再点提示「已终态，不再轮询」；
3. 用 `url_only` 策略提交，到 `/generations` 看倒计时与「立即转存」；
4. `/presets` 另存内置预设 → 改参数 → 应用 → 还原 v1，确认快照数量递增；
5. `/video-templates` 点「四路渲染」看 Wan/Hailuo/Seedance 差异，
   改引用顺序看上传顺序重排，输入 `[Fly to the moon]` 看词表校验报错；
6. `/help` 切英文、筛选章节、点「查看双语 / deep link」，刷新后确认
   深链仍定位到该条目。

下一阶段按计划为 **I5 / M5 隔离实验**（WP14–WP16：本地 Ollama/llama.cpp
部署接入、三轴对照与降级、回归集与基准报告）。

## 30. v24 · I5 隔离实验（M5 / WP14–WP16）

**本轮不动你正在准备的真机环境**：不新增 conda 环境、不改 5 份 manifest、
不改模型 worker、不新增 WSL 内安装；真机数据未回填前所有结论都是草稿/桩/估算。

### 30.1 WP14 本地 Ollama / llama.cpp 部署接入

- 按 design-v2 §0.2 登记 5 个已装资产：`qwen2.5vl:3b`（3.2GB，视觉首选）、
  `qwen2.5vl:7b`（6.0GB，高质量对照）、`qwen2.5:7b`、`llama3.1:8b`、
  `qwen2.5-1.5b-instruct-q4_k_m.gguf`；启动播种为 `probe_source=declared`；
- 能力探测支持 Ollama `/api/show` 与 llama-server `/props`（mmproj / modalities
  存在性决定视觉能力），失败退化到公共层 + 名称推断并标 `degraded`，
  不把未知模型伪装成视觉可用；
- **能力过滤**：视觉列表只含 `vision_image`，纯文本模型进文本加工/翻译/归并列表，
  3 条都带排除原因；1.5B GGUF 无 mmproj 明确不能视觉反推；
  Ollama 视觉不提供原生视频输入（video 列表为空）；
- 请求层序列化复用 WP2 的 canonical_key：Ollama `num_predict`、
  llama.cpp `max_tokens`、集成本地 `max_new_tokens`；`-c` / `-ngl` / `--mmproj`
  从请求体移除并给 warning（启动层，需 Win 侧重启）；
- **单图 → 多图 → 短视频**三级递进验收，前级不过不进下一级；
  短视频明确走 3B 多图帧（FFmpeg 抽帧 8 帧 / 1 FPS / `max_pixels=401408`
  / `max_new_tokens=512` → 多图消息 → 文本 LLM 归并），不是原生视频输入。

### 30.2 WP15 三轴对照与降级

- 三轴 **显存 / 延迟 / 质量** × 三候选 `local_3b` / `local_7b` / `integrated_3b`
  （后者是 `cw-awq` 的 `qwen25-vl-3b-awq`，仅对照，不混入服务列表）；
- **单并发强制**：`concurrency != 1` 直接拒绝；对照矩阵缺失轴标 `recorded=false`，
  不补估算值；`simulated` 与 `measured` 严格区分；
- 8GB OOM 边界沿用 1/4/8/16 帧估算阶梯（8192 MB × 0.80），
  `estimated=true / measured=false`，真机边界待压测回填；
- **降级链 7B → 3B → 集成 AWQ**，链尾给结构化终态；事件写 `degradation_events`；
- 建议值：`keep_alive=0` 用完即卸、`num_gpu=99`（llama.cpp 对应 `-ngl`）、
  单并发、GPU 互斥沿用 v19 锁、offload 与高帧数/高分辨率/多并发互斥。

### 30.3 WP16 回归集、门槛与基准报告

- 三组回归集规格：图片 100–200 张、视频 10–20 个 5–60s、Provider 协议样本 8 个；
  **只登记规格与槽位，不伪造图片/视频样本**，未提供的用例记「未执行」；
- §1.5 **决策门槛 16 条**逐条判定，当前 **0/16**；附加条件
  「Ollama/llama.cpp 明确不支持」+「回归集证明质量收益」必须同时成立，
  决策 **maintain_isolation**；单独满足门槛不足以提升；
- 5 个隔离候选全部 `isolated`：SkyCaptioner-V1（8.29B + 32B 融合 + vLLM）、
  SkyCaptioner GGUF（12 档量化，mmproj 未核实）、InternVL2.5-8B、
  MiniCPM-V-2_6-int4（约 7GB，依赖明显旧）、Qwen3-VL-4B 官方 GGUF+mmproj
  （组合明确但仍属 P1 隔离实验）；
- 基准报告落 `benchmark_reports` 表并同步为 `docs/benchmark-report-v24.md`，
  状态 **draft**，第 4 节明确列出 5 项未做的真机项，不包装成已完成。

### 30.4 页面与回归

新增 `/isolation` 三 tab 页面（能力探测 / 三轴对照与降级 / 回归门槛报告）；
`/help` 增 3 条 I5 双语条目（共 10 章 62 条）。`007_isolation_lab.sql`
为幂等新建 8 张表的迁移，版本到 7。

`pytest -q` **410 passed, 0 warnings**（387 基线 + 23 条 I5 契约锁）；
`ruff` / `lint-imports` / `py_compile` / 前端标签括号 / API 端到端冒烟全绿，
干净环境与"带真机 `HF_HOME` / `CW_CONDA_ENV_*`"两套各跑一遍。
前端检查仅剩 `SchemaForm.vue` 两处历史误报，与 v21–v23 相同、非本轮引入。

### 30.5 真机回填建议（与 v22/v23 复测合并做）

1. `/isolation` → WP14：对已装模型做能力探测，确认纯文本模型未出现在视觉列表；
   依次执行三级验收，短视频看「FFmpeg 抽帧 → 多图消息 → 文本 LLM 归并」说明；
2. WP15：单并发压测三候选的显存/延迟/质量三轴，用 1/4/8/16 帧确认真实 OOM 边界；
   模拟 7B 失败看降级链事件；
3. WP16：导入 100–200 张图片与 10–20 个视频样本，跑 100 条回归输出与质量评分；
   把证据回填后再看 §1.5 门槛与 `try_promote`，默认仍是维持隔离；
4. 报告状态从 `draft` 升到 `measured` / `accepted` 前，不要基于本页数据下结论。

至此 WP1–WP23 的用户需求与 WP14–WP16 计划项全部有代码/契约/文档落地；
剩余工作为**真机验证与回填**，不再安排新迭代，等你反馈测试结果后再调整。

## 31. v25 · 四类来源接入与缺陷修复（测试 v24 反馈轮）

本轮由用户测试 v24 的四点反馈驱动：**修前端报错 → 补需求中已说明的
云端/本地模型服务 API 支持 → 自查逻辑 bug → 全项目功能盘点**。
仍不新增 conda 环境、不改 5 份 manifest、不动 v19 任务调度器与模型 worker。

### 31.1 修复「服务与下载」页前端报错

`ServicesView.vue` 同时存在两个 `async function start`：
一个是 WSL 本机安装的「受控启动」（传 install 对象），
一个是下载任务的「启动」（传 id 字符串），`@vue/compiler-sfc` 编译期报
`Identifier 'start' has already been declared`，vite 直接弹错误遮罩。
已拆为 `startInstall(i)` 与 `startDownload(id)`，模板调用同步改名。

### 31.2 ② 四类来源（design-v2 §5.1 真正落到工作台）

- `/api/model-sources` 返回 `integrated`（5 份 manifest）/ `ollama`
  （`/api/show` 能力缓存）/ `llama_cpp`（`/props` 能力缓存）/ `cloud`
  （已启用且声明 `vision_image` 的 OpenAI 兼容 Provider）四类来源；
- **能力过滤是硬要求**：纯文本模型不出现在 ② 的视觉反推列表，
  `text_llm_only` 单独列出供文本加工/翻译/归并；清单只读 DB/manifest 缓存不触网，
  真机能力探测仍在 `/services`「重新检测」写缓存后刷新；
- 工作台 ② 改为「来源下拉 + 模型下拉」两级，切换来源清空模型与契约预览，
  展示 adapter / model_id / 多图能力 / 是否需注册 Provider；
  `needs_provider=true` 时给出到 `/services`、`/providers` 的明确指引而不是静默排队。

### 31.3 §5.4 提交契约与云端/本地 API 图像·视频反推

- ③ 存规范化键，提交时按来源序列化：Ollama 原生 `num_predict`、
  Ollama 兼容层/llama.cpp `max_tokens`、云端 `max_completion_tokens`、
  集成本地 `max_new_tokens`；`POST /api/model-sources/serialize` 可预览
  `{source_kind, provider_id, model_id, params, extensions,
  capabilities_snapshot, param_schema_version=v25.1}`，扩展字段与规范化键冲突时
  给 warning 并忽略；
- `POST /api/model-sources/vision/run` 处理**非 integrated** 来源的图像与视频反推：
  Ollama 原生 `/api/chat` 的 `messages[].images` 吃裸 base64（自动不带 `data:` 前缀），
  兼容层/llama-server 吃 `image_url` data URI；视频走 FFmpeg 抽帧 → 按帧顺序带
  时间戳的多图消息；结果写 `vision_runs`（008 迁移）+ `generations` 并按决策 4
  通过 `attach_generation_to_version` 写回 `prompt_versions`，发脱敏 SSE 事件；
- 图片路径走与 `/api/assets/preview` 同源的白名单；错误一律结构化
  （`SOURCE_NOT_FOUND` / `NO_VISION_CAPABILITY` / `PROVIDER_NOT_REGISTERED` /
  `PATH_NOT_ALLOWED` / `HTTP_ERROR` / `EMPTY_OUTPUT` …），
  记录与事件里不含 Key、base64、URL query；
- 工作台图片 tab 选外部来源后直接上传 + 反推并展示结果/版本快照；
  视频 tab 新增「使用 ② 来源反推（API）」按钮，与本地队列任务链路并存；
  ④ 对外部来源可不选（不走本地调度器）。

### 31.4 自查发现的逻辑 bug（一并修复）

| 位置 | 问题 | 修复 |
|---|---|---|
| `api/models.py` | 列表只返回 manifest 的 6 个字段，前端过滤 `m.manifest.video.supported` 永远为空 → 视频模型列表选不了 | 补 `input_mode` 与 `video`（supported/max_frames/fps/max_pixels），以 `input_mode` 为真相 |
| `IsolationView.vue` `doLadder` | 固定传 `service_kind='ollama'`，选 llama.cpp 的 1.5B GGUF 会误报 `MODEL_NOT_PROBED` | 按所选模型从能力缓存推断环境 |
| `services/model_capability.py` `probe_model` | transport 分支对 Ollama 也用 GET，而 `/api/show` 需 POST `{"name":...}`；真机探测结果仍标 `simulated` | 按来源分 GET/POST，真机探测不标桩数据 |
| `web/src/components/VideoTaskPanel.vue` | 与新模型列表字段不兼容 | 兼容 `manifest.video.supported` 与 `manifest.input_mode` 两种来源 |

### 31.5 回归与复测建议

`008_model_sources.sql` 为幂等新建 `vision_runs` 的迁移，版本到 8；
`pytest -q` **419 passed, 0 warnings**（410 基线 + 9 条 v25 契约锁）；
`ruff` / `lint-imports` / `py_compile` / `bash -n` / API 端到端冒烟全绿，
干净环境与"带真机 `HF_HOME` / `CW_CONDA_ENV_*`"两套各跑一遍；
`@vue/compiler-sfc` 对 24 个 `.vue` 逐一 `parse + compileScript +
compileTemplate` **0 错误**（正是 31.1 报错的同类检查），
36 个前端文件标签/括号静态检查仅剩 `SchemaForm.vue` 两处历史误报。

**沙盒环境说明**：本轮沙盒 `npm install` 被中断导致 `web/node_modules`
若干包 `package.json` 被删、esbuild 二进制损坏，完整 `vite build` 未在沙盒跑完；
已用同版本 esbuild 0.25.12 恢复并用 compiler-sfc 编译验证所有 SFC。
真机 node_modules 完整、交付包按惯例排除 node_modules，需在真机
`npm install` 后 `npm run dev` / `npm run build` 复核。

真机复测建议：
1. 点「服务与下载」确认不再弹编译错误遮罩，受控启动与下载启动分别生效；
2. 视频反推面板确认能列出 2 个 Qwen 视频模型；
3. `/providers` 新建一个声明 `vision_image` 的云 Provider，工作台 ② 切 `cloud`
   应出现该来源；切 `ollama` 应出现 `qwen2.5vl:3b/7b`；
4. 外部来源下填参数点「预览提交契约」，确认别名序列化正确；
   选图提交，检查反推文本与条目详情的版本快照；
5. 视频 tab 点「使用 ② 来源反推（API）」，确认抽帧 → 多图消息 → 结果写回；
6. `/help` 中英切到「模型与来源 / 参数 / FAQ」确认新增 3 条双语条目。

### 31.6 全项目功能盘点

`docs/feature-status.md` 对照 14 类原始需求逐项列出
**已实现（含版本与子系统）/ 未实现与受限制 / 待真机验证 / 后续开发计划**，
明确区分"代码已完成"与"真机已跑通"，并给出 A–D 四阶段条件性计划。

## 32. v26 · §4.3「应用于工作台」与来源/Provider 一致性

按 `docs/feature-status.md` 的 C 阶段清单继续开发：把 design-v2 §4.3
明确描述、v25 盘点里列为"未做专门的一键按钮"的功能补齐，并修两处
自查发现的来源与 Provider 一致性问题。仍不新增 conda 环境、不改 5 份
manifest、不动 v19 调度器与 worker，无新 DB 迁移（版本保持 8）。

### 32.1 「应用于工作台」一键注册

- `server/app/services/service_apply.py`：把已探测服务/模型注册成 Provider，
  随后自动出现在 ② 的模型来源里；能力以 `model_capabilities` 缓存
  （`/api/show`、`/props` 探测结果）为准，不按名称猜；
- 4 个 API：`GET /api/services/applied`（可按 service_id 过滤）、
  `POST /api/services/{id}/apply`、`DELETE /api/services/{id}/apply/{provider_id}`，
  `GET /api/services` 增 `applied` 段；
- 视觉模型注册为 `vision` Provider 并出现在 ②；`qwen2.5:7b` 等纯文本模型
  注册为 `llm` Provider，只用于文本加工/翻译/归并，不进视觉反推列表；
- 幂等：同 `adapter + base_url + model_id` 已存在就复用、不覆盖用户改名；
  撤销只删带 `applied_from_service=<service>|<model>` 归属标记的 Provider，
  绝不误删手工配置；本地服务通常无 Key，显式传入才走 KeyVault 本地加密落库，
  KeyVault 未就绪时只给结构化 warning 不阻断注册；
- **不触网、不启停进程、不新增 conda 环境**：只读 DB 里已探测的服务与能力缓存；
- `/services` 页模型列表每行新增「应用于工作台 / 移除」按钮与
  「已应用于工作台 · `ollama:qwen2.5vl:3b`」状态，`GET /api/services` 返回后自动刷新；
  重复应用、撤销、纯文本模型、llama.cpp `llama_server` 适配器都有明确提示。

### 32.2 两处一致性修正

| 位置 | 问题 | 修复 |
|---|---|---|
| `model_sources._local` | 空 `model_id` 的 Provider 被当成「任意模型已注册」，会把 `qwen2.5vl:7b` 也标为可用；请求体还会带空 `model` | 只认精确 `model_id` 匹配 |
| `provider_vision.run_vision` | Provider 配置里 `model_id` 与 ② 所选不一致（用户手写别名/中间态）时，请求体 `model` 悄悄跟了 Provider 配置 | 以 ② 选中的来源模型为准；两者皆空时结构化拒绝 `PROVIDER_MODEL_ID_EMPTY` |

`/help` 补 2 条双语（**10 章 67 条**），说明注册口径与 model_id 一致性。

### 32.3 回归与复测建议

`pytest -q` **428 passed, 0 warnings**（419 基线 + 9 条 v26 契约锁：
视觉模型注册进 ②、幂等不覆盖、纯文本只做 llm、llama.cpp 适配器、
空 model_id 不再误匹配、请求体以 ② 为准、结构化错误与撤销保护、
撤销后 `needs_provider` 复原、API 冒烟与 Key 脱敏）；
干净环境与带真机变量两套各一遍；`ruff` / `lint-imports` / `py_compile` /
`bash -n` / API 端到端冒烟全绿；`@vue/compiler-sfc` 对 **24 个 .vue**
逐一 `parse + compileScript + compileTemplate` 0 错误，
36 个前端文件标签/括号静态检查仅剩 `SchemaForm.vue` 两处历史误报。

**沙盒环境说明**：本轮尝试联网恢复被中断的 `web/node_modules`，
已恢复 `naive-ui 2.41.0` 等主要包，但 `npm install` / `vite build`
仍受沙盒进程限制未完整跑完；用 compiler-sfc 编译与静态检查兜住 SFC 正确性。
真机 node_modules 完整、交付包按惯例排除 node_modules，
需在真机 `npm install` 后 `npm run dev` / `npm run build` 复核。

真机复测建议（v25 §31.5 六步之外新增）：
1. `/services` 点「模型列表」，对 `qwen2.5vl:3b` 点「应用于工作台」，
   应出现「已应用于工作台 · `ollama:qwen2.5vl:3b`」；
2. 刷新工作台 ② 切 `ollama`，该来源 `needs_provider` 消失，选图提交应真机反推成功；
3. 对 `qwen2.5:7b` 应用，应提示注册为 llm Provider 且不出现在 ② 视觉列表；
4. 再次点「应用于工作台」应提示复用、不改用户改名；点「移除」后
   ② 该来源应重新标「尚未注册 Provider」；
5. `/providers` 与导出文件里不应出现任何明文 Key。

### 32.4 盘点状态

`docs/feature-status.md` 已更新到 v26：需求追踪 #6 补齐一键注册，
2.9 节新增注册子系统，3.1 移除该"未做"项，回归数与结论同步，
C 阶段计划去掉已完成的注册项。

## 33. v27 · 当前运行环境检测、分段归并闭环与视频模型扩容准备

按用户 v26 真机反馈与需求追踪更新继续开发。仍不新增 DB 迁移（版本保持 8）、
不改 5 份在用 manifest、不动 v19 调度器的图片链路。

### 33.1 「重新检测」只探当前运行环境 PATH

用户口径：运行环境是 Windows 就检测 Windows 的 ollama / llama.cpp，是 Linux（WSL Ubuntu）
就检测 Linux 的，只要把可执行文件目录加进系统 PATH 即可。v26 的问题是
上卡片读 `local_services` 表（只由 HTTP 端点探测写入），下卡片读 `service_installs`，
两边没打通 → 装了也显示「未检测到本地服务（标 degraded，可手动刷新）」。

- `services/runtime_context.py`：`platform.system()` + `/proc/sys/kernel/osrelease` 判定
  当前环境（含 WSL 识别），给出 PATH 提示与边界说明；
- `services/service_sync.py`：重新检测时把本机安装态 upsert 成 `local_services` 行，
  `health=installed`（端口在监听则 `ok`），且**不把已 ok 的行降级**；
- `GET /api/services` 与 `POST /api/services/probe` 统一走
  「安装态 → 上卡片服务行 → HTTP 端点探测」三步，返回 `runtime` / `sync` / `applied`；
- `/services` 页显示当前运行环境、PATH 提示、降级原因；空态文案改成
  「当前运行环境 PATH 未检测到 …」，按钮提示带「发现 N 个本地服务（M 个来自 PATH 安装态）」；
- 本机安装检测标题由「WSL Ubuntu 本机安装检测」改为「本机安装检测」，
  `host_context` 仍兼容 `wsl_local`（本环境可受控启停），不启停其它系统进程。

### 33.2 视频反推答疑与实现完善

| 疑问 | 结论 / 改动 |
|---|---|
| 视频面板为何只有 2 个模型 | 抽帧要组成多图消息，只有 `qwen25-vl-3b-fp16` / `awq` 的 manifest 声明 `video_frames`；新增 `GET /api/videos/model-options` 返回 supported/excluded 及排除原因，面板「为何只有这些模型」可展开查看 |
| 抽出的多帧如何做 LLM 归并 | v21 只有 `POST /api/videos/merge` 手填 segments；v27 补 `segmented` 建任务（每段一条 item 与局部描述）、`GET /api/videos/task-segments/{task_id}`、`POST /api/videos/merge-from-task`（自动取各条目当前版本快照），scheduler 完成时若选了文本 LLM 自动归并；无 LLM 降级拼接并标 `degraded` |
| ② 四类来源的数字与模型名怎么来的 | 新增 `GET /api/model-sources/explain`（只读 DB/manifest）：counts 即 `by_source` 条目数、逐类 derivation、条目 id/label、能力缓存行；工作台「计数怎么来的」可展开 |
| 实现逻辑是否有问题 | 修两处：cloud Provider 仅声明 `vision_image` 时不再默认 `multi_image=true`（`max_frames` 回落 1），`run_vision` 多图默认改为拒绝；`model` 字段以 ② 所选为准（v26 已修） |

`video_frames.py` 新增 `segment_no/start_s/end_s`：FFmpeg 加 `-ss/-t`，帧时间戳带段起始偏移，
帧目录 `segNN` 隔离；不传时与 v21 逐字节同行为。

### 33.3 视频模型扩容准备（调查 + 环境 + 下载脚本）

调查结论写入 `docs/video-model-deployment.md`：**Ollama 没有原生视频输入**
（`/api/chat` 的 `images` 只吃 base64 图像；适配器矩阵明确拒绝音频/视频），
**llama.cpp 也没有视频文件输入，但能吃多图帧**（需 `--mmproj`）；
`video_url` 只是部分 OpenAI 兼容服务的扩展。据此逐模型判定
MiniCPM int4 / SkyCaptioner / Qwen3-VL / InternVL / JoyCaption 抽帧的 Ollama·llama.cpp 支持矩阵。

- `scripts/create_video_env.sh`：一键建 `cw-video`（python 3.10）环境，
  装 MiniCPM int4 官方依赖组（torch 2.1.2 / transformers 4.40.0 / bnb 0.43.1 等），
  支持 `--mirror` / `--torch-index` / `--skycaptioner` / `--dry-run`，**拒绝在已有两环境上操作**；
- `scripts/download_video_models.py`：`--list` / `--model` / `--mirror` / `--dest` / `--dry-run`，
  镜像按 `endpoint=` 逐次传（不改导入期常量 `HF_ENDPOINT`），`allow_patterns` 控制体积，
  断点续传交给 `huggingface_hub`；含 mmproj 缺失时的明确警告；
- `models/video_candidates/` 与 `scripts/enable_video_model.sh`：MiniCPM int4 的候选
  manifest + worker 骨架、SkyCaptioner GGUF 的登记说明，都**不在 registry 扫描路径**；
  权重就绪后手动启用，② 的 `integrated` 计数由 5 变 6 属预期变化。
  SkyCaptioner 走 llama.cpp GGUF 降级路径，不注册 integrated 来源。

真机跑通 `cw-video` 后请发 `pip list`，按 `docs/conda-env-packages.md` §6 登记；
未实测前不写进权威清单。

### 33.4 回归与复测建议

`pytest -q` **441 passed, 0 warnings**（428 基线 + 13 条 v27 契约锁）；
干净环境与带真机变量两套各一遍；`ruff` / `lint-imports` / `py_compile` / `bash -n` /
API 端到端冒烟全绿；24 个 `.vue` 的 `parse + compileScript + compileTemplate` 0 错误，
36 个前端文件标签/括号静态检查仅剩 `SchemaForm.vue` 两处历史误报。
`/help` 补 3 条双语 → 10 章 **70 条**。

真机复测建议（与 v25 §31.5、v26 §32.3 合并）：
1. WSL Ubuntu 里 `which ollama`、`which llama-server` 确认在 PATH，重启 uvicorn；
2. `/services` 点「重新检测」→ 上卡片应出现 2 行（installed 或 ok），不再弹 n-empty；
   下方显示当前运行环境与降级原因；
3. 视频面板勾「为何只有这些模型」看 2 个可用 / 3 个被排除及原因；
4. 勾选「分段局部描述 + 文本 LLM 归并」、选 `qwen2.5:7b` 对应的 llm Provider 提交
   一段 >30s 视频 → 查看任务 →「查看分段」→「归并分段描述」，检查归并文本进版本快照；
5. 工作台 ② 勾「计数怎么来的」核对四类来源 derivation；
6. `bash scripts/create_video_env.sh --dry-run` → `python scripts/download_video_models.py --list`
   → 按需下载 MiniCPM int4 → `bash scripts/enable_video_model.sh minicpm-v-2-6-int4` → 重启。

## 34. v28 · 模型列表排障、设置持久化、草稿持久化与抽帧策略真实性

针对 v27 真机反馈的四点处理；不动 5 份在用 manifest、不改 v21 分段任务主干、
不新增 conda 环境或 DB 迁移（版本保持 8）。

### 34.1 「模型列表」404 / ModuleNotFoundError

**根因**：`LocalServiceManager._get()` / `manage()` 在函数体内 `import httpx`，
而服务端解释器不一定装了这个可选包；`models()` 把异常类名当 `ok=False` 的 reason，
API 再把它转成 404，前端就显示 `Error: ModuleNotFoundError`。
安装态检测不依赖 httpx，所以「重新检测」正常、点模型列表才炸——与现象完全对上。

**修复**：本机回环 HTTP 探测与模型管理改用标准库 `urllib.request`，零可选依赖；
`/api/services/{id}/models` 失败改为返回 **200 + 结构化原因**（`ok=false`、
`error_code=SERVICE_MODELS_UNAVAILABLE`、`hint` 指向受控启动/端点检查），
前端据 `r.ok` 显示原因与提示，不再把底层异常类名抛给用户。

### 34.2 设置页补上 `services.local_probe.custom_paths`

`SettingsView` 新增「本机服务探测」区块：启用开关、Ollama / llama.cpp 非标路径
（可填**可执行文件全路径或所在目录**）、两类候选端点；保存时提交 `services` 段。
后端 `_find_binary` 支持目录型路径（在目录里找 `ollama` / `llama-server` 等已知名），
`SettingsService.update` 是深合并，不会覆盖其它设置段；store 对旧数据补默认段。
标准做法仍是把可执行文件目录加入系统 PATH 后重启服务，非标路径只是补充。

**v29 优先级修正**：真机回归发现 PATH 里若已有同名二进制（如 `/snap/bin/ollama`），
v28 的 `_find_binary` 会先走 `shutil.which()` 抢先返回，导致设置页填的非标路径不生效
（`test_settings_custom_paths_persist_and_take_effect` 在装了 snap 版 ollama 的机器上失败）。
现在查找顺序改为 **显式配置 > 当前运行环境 PATH > 常见固定路径**：用户在设置里填的
`custom_paths` 是显式选择，必须压过 PATH 里偶然存在的同名二进制；同时把该用例改为
不依赖真机 PATH（monkeypatch `which` 返回 `/snap/bin/ollama`），并补 5 条优先级契约锁。

### 34.3 持久化盘点与 UI 草稿

| 数据 | 落库位置 | 状态 |
|---|---|---|
| 设置（含新增探测配置、双语偏好、生成存储策略） | `app_settings`（JSON 深合并 + 启动自动加载） | ✅ |
| Provider 配置 / 云 Key | `providers` 表 + KeyVault 本机加密（`api_key` 提交后前端清空，不进列表/日志/事件） | ✅ 本轮加回归锁 |
| 队列、主题、模板、预设、镜像、下载任务、服务安装态、能力缓存 | 各自 DB 表 | ✅ |
| 生成结果、条目版本快照、资产引用、分段归并结果 | `generations` / `prompt_versions` / `item_assets` / `video_segments` | ✅ |
| 工作台 ②③④ 选择、参数、扩展字段；视频抽帧/分段参数 | **本轮新增** `settings.ui.drafts.{workbench,video}` | ✅ |

草稿用 400ms 防抖写回，恢复时校验来源/模型/队列/LLM Provider 是否仍存在，
不恢复依赖 schema 动态生成的表单值；可用 `ui.remember_drafts=false` 关闭。
**草稿不存密钥、图片、文件内容**；Provider 表单的 `api_key` 仍只进 KeyVault。

### 34.4 关键帧 / 场景变化的原理与实现核查

三种策略都由 ffmpeg 滤镜真实执行，不是占位：

| 策略 | 滤镜 | 原理 |
|---|---|---|
| 固定 FPS | `fps=<fps>` | 按时间轴等间隔重采样，不看画面内容 |
| 关键帧 | `select='eq(pict_type,I)'` | 读码流帧类型标记选 I 帧（GOP 关键帧），不做像素比对 |
| 场景变化 | `select='gt(scene,0.4)'` | ffmpeg `scene` 滤镜逐帧算相邻帧像素差异分数(0..1)，取 >0.4 的帧 |

**v27 的两处不足已修**：`_run` 丢弃 stderr 导致 `showinfo` 输出完全没用上；
帧时间戳一律按 `1/fps` 均匀估算，对关键帧/场景变化是假时间。现在三个策略都带
`showinfo`，从 `pts_time` 还原真实帧时间并回报 `ts_source=showinfo_pts`；
解析失败才退化为均匀估算并给 warning；**选不出任何帧**（如短片无 I 帧、静帧多）
返回 `NO_FRAMES_EXTRACTED` 与换策略提示，不再静默成功。`-ss` 分段时避免重复叠加偏移。
`/api/videos/tools` 新增 `strategy_info`，视频面板直接显示当前策略的原理与滤镜。

### 34.5 回归与复测建议

`pytest -q` **457 passed, 0 warnings**（441 基线 + 11 条 v28 契约锁 + 5 条 v29 优先级锁：
零 httpx 依赖、结构化失败、custom_paths 落库生效、UI 草稿互不覆盖、
Provider 配置与密钥重启恢复、三种策略滤镜与 showinfo、pts 解析、
关键帧真实 pts、0 帧结构化错误、分段偏移不翻倍、前端契约、
显式目录/文件压过 PATH、PATH 回退、COMMON 兜底、`_probe_path` 助手）；
干净环境与带真机变量两套各一遍；`ruff` / `lint-imports` / `py_compile` /
`bash -n` / 24 个 `.vue` 的 compiler-sfc 编译 / API 冒烟全绿。
`/help` 补 3 条双语 → 10 章 **73 条**。

真机复测：
1. 启动 Ollama 服务后 `/services` 点「重新检测」→「模型列表」应列出模型；
   服务没起时应显示「服务未响应」+ 受控启动提示，而不是 404 或模块名；
2. 设置 → 本机服务探测，填一个非标目录保存 → 重启 →「重新检测」应识别；
3. 工作台切 ② 来源、改 ③ 参数、选 ④ 队列 → 刷新页面应恢复；
   `/providers` 建 Provider 后重启 uvicorn，配置与 Key 应仍在且列表不显明文；
4. 视频面板切换三种抽帧策略看原理说明，用关键帧/场景变化跑一段视频，
   检查 `frames.txt` 时间戳不再等间隔；静帧视频用场景变化应得到明确报错提示。

## 35. v30 · 视频面板渲染修复、② 下拉联动与前端导入检查

真机反馈：v28/v29 的「视频反推（3B 多图帧）」① 区域相对 v27 整块空白，
② 两个下拉选择/弹出层异常；v27 正常，`pytest` 全绿、前端 SFC 编译也全绿。

### 35.1 根因（为何一层层检查都没抓到）

v28 给 `VideoTaskPanel.vue` 的 `<script setup>` 加了 `watch([...], saveDraft, {deep:true})`
做草稿持久化，**却没有把 `watch` 加进 `import { computed, onMounted, ref } from 'vue'`**。
`<script setup>` 里的自由变量不会被编译器自动导入，运行时 setup() 抛
`ReferenceError: watch is not defined` → 组件整块不渲染（① 空白）；
未捕获的 setup 异常还会干扰父组件同批次的渲染与 teleport 菜单状态，
表现为 ② 两个 `n-select` 弹出层错乱、选择不生效。

`@vue/compiler-sfc` 只做语法编译、标签/括号检查只数括号、pytest 只跑后端，
三者都不校验「用了但没导入」的自由变量——这次回归正好从这三层缝里溜过去。

### 35.2 修复与加固

| 项 | 内容 |
|---|---|
| 根因 | 补 `watch` 导入；`store` / `restoring` / `FRAME_STRATEGY_VALUES` 前置到所有 watch 注册之前，消除后置 `let` 的时序隐患；`onMounted` 加 try/catch/finally，初始化部分失败也绝不吞掉后续 watch |
| ① 标签记忆 | `n-tabs` 绑定 `activeTab`，写入 `settings.ui.drafts.workbench.active_tab`；刷新/重启后回到用户上次选的「图片反推 / 视频反推」标签，不再看起来像"内容缺失" |
| ② 下拉联动 | 新增 `watch(modelOptions)`：来源/清单变化后若当前模型不属于新选项就清空并复位 schema/信息卡，避免错配旧值；草稿 watch 改 `flush:'post'` |
| 静态检查 | 新增 `scripts/check_frontend_imports.py`：扫描 36 个前端文件的 `<script setup>` 与 `.ts`，被当作函数调用的 Vue API 必须出现在 vue import 中；负向用例证明它能抓到"漏导入 watch" |
| 设置项补齐 | 设置页新增「界面与策略」：帮助语言、记住表单草稿、生成结果默认存储策略（均持久化）；`/help` 语言切换写回 `settings.ui.language`，启动自动加载 |
| 使用指南 | 补 2 条双语（草稿与标签记忆、② 来源与模型联动）→ 10 章 **75 条** |

### 35.3 全局核对结果

- `check_frontend_imports.py` 扫 36 个文件：**0 处**导入不一致（其余页面无同类问题）；
- 前端 71 个 API 调用路径与后端 87 条路由逐一对齐：**0 处**悬空调用；
- 所有 `.vue` 的 `v-model` 引用变量均有声明：**0 处**未定义；
- 持久化盘点复核：设置（含新增 3 项）、Provider 配置与加密 Key、队列、主题、模板、预设、
  生成结果、版本快照、草稿、帮助语言全部落库；`GenerationsView` 仍可逐任务覆盖存储策略。
- 未改动 5 份在用 manifest、conda 环境方案、视频模型候选与后端业务逻辑。

### 35.4 回归与复测

`pytest -q` **465 passed, 0 warnings**（457 基线 + 8 条 v30 契约锁），
干净环境与带真机变量两套各一遍；ruff / lint-imports / py_compile / bash -n /
24 个 `.vue` compiler-sfc 编译 / 36 个前端文件括号检查 / 新导入检查 / API 冒烟全绿。

真机复测：换 v30 包 → 点「视频反推（3B 多图帧）」确认 ① 出现完整面板
（上传并探测、抽帧策略、模型/队列、分段归并等）→ ② 依次切换来源与模型看是否正常联动
→ 切到视频标签后刷新页面，标签与 ②③④ 选择应恢复 → `/help` 切 English 后刷新应仍为英文。

## 36. v31 · 视频反推完整支持本地 Ollama / llama.cpp / 云端 AI API

你把真机 `ollama show` 的实际输出与判定标准给了出来：**`Capabilities` 里有
`vision` 且出现 `Projector` 才算当前已挂载视觉通道**；只有 completion/tools/insert
的就是按纯文本 LLM 加载。并确认视频反推走本地 Ollama / llama.cpp / 云端 AI API，
公共前置是「FFmpeg 抽帧 → 多帧图像 → 文本」，不是把 `.mp4` 直接喂给服务。

按这个口径排查 v30，**结论是不完美支持**，有 6 处实质缺口：

| # | v30 缺口 | v31 处理 |
|---|---|---|
| 1 | `ProviderAdapter.chat` / `translate` / `connectivity_test` 在函数体里 `import httpx`，真机两个 conda 环境实测都没装，云/本地 API 全断在 `DEPENDENCY_MISSING` | 新增 `core/http_client.py`：httpx 可用优先，否则标准库 urllib 兜底；支持 `network.proxy` 与 Provider `proxy_override`，本机回环绕过代理，socks5 不支持时给结构化 `PROXY_UNSUPPORTED`；用真实本地 HTTP 服务在「禁用 httpx」下验证 adapter 可调用 |
| 2 | `/api/services/probe` 只探端点与 PATH 安装态，`model_capabilities` 永远是启动播种的 5 条，② 的 ollama(2)/llama_cpp(2) 与真机几十个模型无关 | 新增 `service_catalog.py`：枚举 `/api/tags` 或 `/v1/models` → 逐模型 `/api/show`（POST）/`/props` 探测 → 写能力缓存；`probe` 自动带上，另有 `/api/services/catalog` 与 `/refresh` |
| 3 | `_guess_capabilities` 按名字里的 vl/vlm 猜视觉，违反你的判定标准 | `capabilities_from_probe` 改为 `vision_declared + projector_present` 双证据，产出 `vision_verified` / `needs_verification` / `projector`；`probe_model` 不再按名称猜，探测失败按纯文本处理并给提示 |
| 4 | 云端 Provider 没有能力编辑入口，无法声明 `multi_image` / `vision_video` | Provider 页新增「能力」编辑（单图视觉/多图/视频/streaming/tools）与新增表单勾选；`/services` 模型列表与「模型能力目录」卡片显示 Projector、探测来源、待复核状态 |
| 5 | 帧时间戳只有聚合串 `t=…` 列表，TimeLens 类时序定位模型需要「第 i 张图 = 第 i 帧 t=…s」 | `frame_markers` 生成逐帧编号 + 秒数，写进 Ollama 原生与兼容层提示；可选 `timestamp_style=per_frame_parts` 交错文本标记；抽帧数同时受来源 `max_frames` 与 8 帧安全阀约束，视频路径复用资产预览白名单 |
| 6 | API 路线没有长视频「分段反推 → 文本 LLM 归并」，且归并无条目时强写带 FK 的表 | 新增 `/api/model-sources/vision/run-segmented` 与 `run_segmented_vision`：每段独立抽帧推理 → `video_merge.merge_segments` 归并，无文本 LLM 降级拼接并标 degraded，无条目不写版本快照；视频面板加「分段 API 反推 + 归并」按钮与结果卡 |

### 36.1 真机模型目录与 ② 的关系

`②` 的 `integrated(5) / ollama(2) / llama_cpp(2) / cloud(0)` 现在不再是固定播种值：
`ollama` / `llama_cpp` 读 `model_capabilities` 里 `vision_image=1` 的行，
`cloud` 读 `providers` 表 enabled 且 `capabilities.vision_image=true` 的 OpenAI 兼容条目，
`integrated` 扫 `models/*/manifest.yaml` 的 `input_mode`。点「重新检测」会刷新目录，
回工作台 ② 点「刷新来源」即可看到新模型；纯文本模型（含 smolvlm2 / InternVL3
这类「原模型宣称视觉、当前未挂投影器」的标签）继续被硬过滤，只出现在
`text_llm_only` 与归并 LLM 列表。

你的模型清单里已挂载视觉的（timelens-vl、llava:7b、Qwen2-VL-7B、JoyCaption、
minicpm-v:8b-2.6-q4_K_M、qwen3-vl:8b/4b、qwen2.5vl:7b/3b、minicpm-v:8b）
在重新检测后应出现在 ② 的 ollama 来源里；`qwen2.5vl:3b/7b` 的官方标签
`show` 常不列 Projector，会标「视觉待复核」而不是直接排除，真机跑通即可确认。

### 36.2 使用指南与文档

按你的要求更新了「使用指南」页：新增 3 条双语（模型能力目录与视觉判定、
云端 Provider 能力声明、API 路线分段反推与逐帧时间戳），共 **10 章 78 条**。
`docs/dev-plan.md`、`docs/feature-status.md`、`docs/env-matrix.md`、
`docs/conda-env-packages.md` 同步到 v31；**不新增 conda 环境、不改 5 份在用 manifest、
不改视频模型候选与下载脚本**。v31 唯一新增的运行期能力是「不依赖 httpx 也能出网」，
即降低依赖要求，不增加安装负担。

### 36.3 回归与复测

`pytest -q` **476 passed, 0 warnings**（465 基线 + 11 条 v31 契约锁），
干净环境与带真机变量两套各一遍；ruff / lint-imports / py_compile / bash -n /
24 个 `.vue` compiler-sfc 编译 / 36 个前端文件 Vue API 导入一致性 / API 冒烟全绿。
契约锁含：禁用 httpx 时用真实本地 HTTP 服务调通 Ollama 原生 adapter、
vision+Projector 判定四态、目录刷新后 ② 计数与 explain 联动、
逐帧时间戳、分段 API 归并降级、视频路径白名单、前端 API 路径对齐。

真机复测（README §36.3 步骤）：
1. 换 v31 包 → 「服务与下载」点「重新检测」→ 展开「查看明细」，核对已挂载视觉 /
   待复核 / 纯文本三类与你的 `ollama show` 清单一致，Projector 显示 clip；
2. 回工作台 ② 点「刷新来源」，ollama 模型数应随真机变化，选 `qwen3-vl:4b`
   等已挂载视觉模型做图像反推；
3. 视频面板选「视频反推（3B 多图帧）」→ 上传视频 → 点「使用 ② 来源反推（API）」；
   长视频勾「分段局部描述 + 文本 LLM 归并」→ 点「分段 API 反推 + 归并」；
4. 配一个云端视觉 Provider 后到 Provider 页点「能力」勾「多图输入」，
   回 ② 刷新来源，确认视频抽帧不再返回 `MULTI_IMAGE_UNSUPPORTED`。

## 37. v32 · 按真机 24 模型截图核对目录、分类与绑定

你把 Ollama 官方库清单、真机 `ollama list`（21 个）与 6 张界面截图一起发来，
问「检测/分类是否没问题、各处绑定显示是否没问题、以后新增模型能否自动检测分类绑定」。
逐项核对后：**Ollama 侧完全正确，llama.cpp 侧有一处实质假条目，已修复。**

### 37.1 逐项核对结论

| 位置 | 截图读数 | 核对结果 |
|---|---|---|
| 服务与下载 → 模型列表 | 21 个 ollama 模型，逐个标「视觉·已挂载 / Projector: clip / /api/show」或「纯文本」；qwen2.5vl:7b/3b 标「视觉待复核」；smolvlm2 两个标签、SkyCaptioner、InternVL3、TimeLens-i1 GGUF、qwen2.5:7b、llama3.1:8b 都是纯文本 | ✅ 与你前一轮 `ollama show` 的证据口径完全一致：vision+Projector 才「已挂载」，声明 vision 无 Projector 标「待复核」，只有 completion/tools 按纯文本，**没有按名字猜** |
| 模型能力目录 | 共 24 个模型、视觉已挂载 12、待复核 2 | ✅ 12 + 2 + 8 纯文本 = 22 ollama 相关行；与 ② 的 ollama(14) 自洽（12 挂载 + 2 待复核） |
| 隔离实验 → 能力过滤 | 视觉反推列表 14 个；「8 个纯文本模型被排除」；表格 vision / 多图 / 探测源列 | ✅ 8 = 7 个 ollama 纯文本 + 1 个 llama.cpp 1.5B GGUF；表格 `qwen2.5vl:3b/7b` 在 ollama 下为 1/1 `/api/show` |
| 工作台 ② | ollama(14)，选中 qwen2.5vl:7b 显示「视觉待复核 /api/show」「多图可用」「尚未注册 Provider」+ 橙色引导横幅 | ✅ 待复核只给 warning 不硬拦（留出真机实测空间）；未注册 Provider 前置拦截正确 |
| ② 的 integrated(5) / cloud(0) / 视频面板模型下拉只有 2 个 3B worker | — | ✅ 这是**集成任务路线**（调度器 + manifest），与 ② 的 API 路线互不干扰，符合设计 |
| **② 的 llama_cpp(2)** | 隔离实验里 llama_cpp 的 qwen2.5vl:3b/7b 标 `declared` 且 vision=1 | ❌ **假条目**：llama-server 启动命令模板没有 `--mmproj`，`/props` 无证据；这两行从未被 /props 证实过 |

### 37.2 根因与 v32 修复

1. `_declared(name)` 只按名字比对 `KNOWN_MODELS`，**不区分 service_kind**：
   llama.cpp 侧探测失败时借用了同名 ollama `qwen2.5vl:3b/7b` 的播种声明，
   把没有 mmproj 的模型伪装成视觉可用 → ② 出现 `llama_cpp(2)`。
   **v32**：`_declared(name, service_kind)` 加来源隔离，跨来源不借声明。
2. `/props` 是 **server 级端点**，只反映当前 llama-server 实际加载的那一个 GGUF；
   v31 却把同一份证据套到 `/v1/models` 枚举出的每个模型上。
   **v32**：只取一次 /props，用 `model`/`model_path`/`model_alias` 匹配出「当前加载模型」，
   只有它吃 mmproj 证据；其余条目走 `listed_only=True`，标 `/v1/models` + 待复核，
   不算视觉可用、不进 ②。
3. **增减模型的一致性**：v31 只增不减，删掉的模型会永远挂在 ②。
   **v32**：本次未枚举到的行软标 `in_catalog=false`（不删行，保住历史
   generations / vision_runs 引用），② 与隔离实验的能力过滤跳过它；
   目录卡片新增「已不在目录」计数，明细行显示「仅列出·未加载」。
4. `service_apply.apply` 注册的 Provider 能力快照补 `vision_verified` /
   `needs_verification` / `projector` / `probe_source`，证据状态一路跟着绑定走。

### 37.3 你问的「以后新增模型」

**Ollama：会全自动。** `ollama pull 新模型` → 服务与下载点「重新检测」
（或 `POST /api/services/catalog/refresh`）→ `/api/tags` 枚举到新 name →
POST `/api/show` 逐模型探测 → 按 vision+Projector 分类 → 写 `model_capabilities`
→ 工作台 ② 点「刷新来源」→ 视觉模型自动出现在 ollama 来源里，点
「应用于工作台」注册 Provider 后即可用于图像/视频 API 反推。
纯文本新模型按硬过滤不进 ②，登记在 `text_llm_only` / 归并 LLM 列表，
同样可「应用于工作台」注册为 llm Provider 供分段归并。全程无需改代码、无需手填能力。

**llama.cpp：会检测，但语义与 Ollama 不同，这是 llama-server 自身的限制。**
它一次只加载一个 GGUF + 一个 mmproj，所以「新增模型」通常是换 `-m`/`--mmproj`
重启服务，而不是多个并存。v32 会：枚举 `/v1/models` → 只把 `/props` 的 mmproj
证据给当前加载的那个 → 其余标待复核。想让某个 GGUF 成为视觉来源，
必须带 `--mmproj` 启动，再「重新检测」；否则它不会出现在 ② 的 llama_cpp 来源里。

**分类粒度说明**：程序里的分类只有三态（视觉已挂载 / 待复核 / 纯文本），
目的是服务 ② 的过滤与绑定；你那份官方库表里「单图 vs 原生视频帧 / 音轨 /
8GB 可行性 / 仅云」的业务分类并未写进代码，也不需要写——Ollama/llama.cpp
路径下统一是「抽帧 → 多图 → 文本」，这些细分不影响能否被选中与调用。

### 37.4 回归与真机复测

`pytest -q` **483 passed, 0 warnings**（476 基线 + 7 条 v32 契约锁），
干净环境与带真机变量两套各一遍；ruff / lint-imports / py_compile / bash -n /
24 个 `.vue` compiler-sfc 编译 / 36 个前端文件导入一致性 / API 冒烟全绿。
v32 契约锁复盘了你的真机画像（12 挂载 / 2 待复核 / 7 纯文本 → ② ollama(14)）、
/props 只证实当前模型、跨来源不借声明、新增模型自动绑定、删除模型标 stale。

真机复测：换 v32 包 → 「服务与下载」点「重新检测」→ ② 点「刷新来源」，
**llama_cpp 应从 (2) 变为 (0)**（除非你确实用 `--mmproj` 启动了视觉 GGUF，
那时应为 (1) 且明细里能看到 `/props` 与 `Projector: mmproj`）；
ollama 仍为 (14)。再 `ollama pull` 一个新视觉模型，重复两步即可看到 (15)。

## 38. v33 · ① 视频反推完全对齐 ② 的四类来源

你测 v32 时提出：①「选择图片 / 视频」里只能选 `qwen25-vl-3b-awq` / `fp16`，
而 ② 有四类来源，觉得 ① 有必要完全像 ② 一样。这个判断是对的——v21 把两条路线
做成了「① 选集成模型提交」+「另点一个按钮用 ② 的来源走 API」，交互上是割裂的：
同一个视频反推动作有两套选择入口、两套按钮、两套结果卡片。v33 把 ① 统一成 ② 的同源选择器。

### 38.1 同源但不等于同集合

`/api/videos/model-options` 现在直接复用 `model_sources.list_sources`（与 ② 的
`/api/model-sources` 同一份数据），**只多加一层「能否承载视频抽帧多图消息」判定**：

| 来源 | 视频可用条件 | 提交路由 |
|---|---|---|
| `integrated` | manifest 声明 `video_frames` / `video.supported`（仍是 2 个 3B worker） | `scheduler`：队列 + 原任务调度器 |
| `ollama` | 显式 `multi_image` / `vision_video`（你的 14 个 ollama 视觉模型全部满足） | `api`：FFmpeg 抽帧 → 多图消息 → Ollama 原生裸 base64 |
| `llama_cpp` | 同上，且需 /props 的 mmproj 证据 | `api`：兼容层 data URI 多图消息 |
| `cloud` | 同上，只声明单图视觉的 Provider 被排除并给补能力指引 | `api`：兼容层 data URI 多图消息 |

所以 ① 的计数是 ② 的**子集**：你真机上 ② 是 `integrated(5) / ollama(14)`，
① 会是 `integrated(2) / ollama(14)`——5 个集成模型里 3 个单图 worker 明确列在
「为何是这些来源 / 模型」里，不静默放行。v31 的 `MULTI_IMAGE_UNSUPPORTED` 门槛、
v32 的 stale 过滤与 Provider 证据状态全部继承。

### 38.2 交互与联动

- ① 的来源 + 模型两个下拉与 ② 视觉一致，带 `需注册` / `待复核` 标记；
  旁边显示当前路由「本地调度器」或「云端 / 本地 API」。
- **主提交按钮按所选来源自动分发**：integrated 调 `/api/videos/tasks`，
  其余三类调 `/api/model-sources/vision/run`（勾了分段则走 `run-segmented`）。
  原来的「使用 ② 来源反推（API）」「分段 API 反推 + 归并」两个额外按钮移除，
  两套结果卡片保留（按实际路由只显示对应那张）。
- ① 选中的来源**回写 ②**（`pickSource` → `onVideoPickSource`），② 变化时 ① 跟随；
  ② 的 integrated 选项用裸 `model_id`，① 内部统一 `integrated:` 前缀，双向转换已处理，
  并加了 `suppressSourceWatch` 防止「切换来源清空模型」的 watch 把联动覆盖掉。
- 队列下拉只在 `scheduler` 路线出现；`canSubmit` 相应放宽（API 路线不需要队列）。
- 来源/模型选择加入 `settings.ui.drafts.video`，恢复时校验 id 仍在最新清单里，
  避免模型删除后草稿把 stale id 提交给后端。
- 「计数怎么来的」直接复用 ② 的 `/api/model-sources/explain`，并额外显示视频可用数。

### 38.3 回归与复测

`pytest -q` **491 passed, 0 warnings**（483 基线 + 8 条 v33 契约锁），
干净环境与带真机变量两套各一遍；ruff / lint-imports / py_compile / bash -n /
24 个 `.vue` compiler-sfc 编译 / 36 个前端文件导入一致性 / API 冒烟全绿。
v33 契约锁覆盖：四类来源与 route、① 是 ② 的子集且 capabilities 逐项一致、
单图 Cloud Provider 被排除并给原因、stale 不进 ①、真机 14 个 ollama 视觉全部可承载、
前端两级下拉 + 自动路由 + 回写 ② + 草稿字段 + API 路径对齐。
使用指南补 1 条双语 → 10 章 **80 条**。

真机复测：换 v33 包 → 工作台切「视频反推（3B 多图帧）」→ ① 来源下拉应出现
`integrated(2) / ollama(14) / llama_cpp(0) / cloud(0)` → 选 `ollama` 下任一视觉模型，
旁标变为「云端 / 本地 API」且 ② 同步变成 `ollama(n)` → 上传视频 → 点「提交视频任务」，
应直接出「云端 / 本地 API 视频反推结果」卡片，不需要再点第二个按钮。
再切回 `integrated` 选 `qwen25-vl-3b-awq`，队列下拉出现、提交走任务调度器。

## 39. v34 · 视频抽帧检测升级与用户自定义最大帧数

调研结论：FFmpeg `scene` 是相邻帧像素差异启发式，PySceneDetect 的
`AdaptiveDetector` 与 TransNetV2 ONNX 在硬切/渐变转场上更鲁棒；但**镜头边界检测
不等于视频反推选帧**——下游 VLM 要的是 8~18 帧的语义覆盖，不是切点 F1。
所以 v34 新增"检测器给候选 → 首/中/尾 + 去重 + 跳过转场 → 按时间二次解码"这一层。

### 39.1 用户确认的 5 点 + 额外需求

| 决策 | 落地 |
|---|---|
| 允许装 `scenedetect` + `opencv-python` 并回填权威清单 | `docs/conda-env-packages.md` §7 登记授权与安装命令；`install_check.py` 加可选依赖探测（不计 misses）；**本轮未实际安装，不编造版本** |
| 新策略"新增 + 旧策略保留"，界面可选 | `FRAME_STRATEGIES` 3→5：`scene_content`、`scene_transnet`；旧 3 项与 `selection=False` 旧路径逐字节保留，旧任务重跑口径不变 |
| ORT CPU/GPU EP 可选，GPU 不支持回退 CPU | `resolve_ort_ep()` 结构化回退，给 `ORT_EP_FALLBACK` warning；`ExtractResult.params.ort_ep` 进版本快照 |
| 候选 >8 按首/中/尾 + 去重 + 跳过转场 | `select_frame_times()`；32×18 灰度差 <2.0 去重、首/尾不去重、渐变转场整段跳过 |
| 帧选择质量 A/B 纳入 WP15 回归集 | `FRAME_AB_SPEC` + 报告 `frame_ab` 证据字段、`unmeasured_items` 5→6；规格已登记、**实测 0 条**，作为 draft→measured 证据之一 |
| **最大帧数用户可选** | 档位 `8/10/12/14/16/18`，默认 8；是用户最终上限，**不与 manifest/来源能力上限取 min、不静默降档** |

**边界裁决**：`max_frames` 是"最多抽取的帧数量"——候选 ≤ 它全取，> 才按选择规则
抽到它；OOM/offload 由用户调档位，程序只给提示不阻断。`transnet_v2.onnx` 随
`download_video_models.py --model transnet_v2` 按需下载，运行时只查本地、绝不在线下载。

### 39.2 实现要点

- `server/app/services/frame_detection.py`：`detect_candidates()` 统一 5 策略候选时间戳；
  `expand_shot_candidates()` 首/中/尾 + min_gap；`select_frame_times()` 全取或截断；
  `resolve_ort_ep()`；`build_ffmpeg_args_for_times()` 按 `between(t,...)` 二次解码并带
  `showinfo` 校验真实 pts。可选依赖用 `has_module()` 探测，全部走注入式 runner 便于契约回归。
- `video_frames.extract_frames(selection=True)` 走新路径，`params` 增
  `detector / ort_ep / candidate_count / selection_rule / skipped_transitions /
  dedupe_removed / ts_source`，`warnings` 增 `CANDIDATES_TRUNCATED`、
  `MAX_FRAMES_OVER_8`、`ORT_EP_FALLBACK`；全部经 `extract_payload` 进版本快照。
- 三条路线（`/api/videos/tasks`、`/api/videos/extract`、
  `/api/model-sources/vision/run[-segmented]`）统一去掉能力上限 clamp，
  保证 ① 的 integrated 与 ollama/llama_cpp/cloud 抽出的帧口径一致。
- `/api/videos/tools` 补 5 项 `strategy_info`、`detectors` 状态、`ort_eps`、
  `max_frames_choices`、`selection_rule`；`vram_ladder` 档位扩到 1/4/8/12/16/18。
- 前端 ① 抽帧控件改档位 `n-select`，`scene_transnet` 时显示 ORT EP 选择、
  权重下载提示与检测器状态；草稿白名单同步 5 策略、档位与 `ort_ep`。
- 5 份 manifest 的 `video.strategies` 同步到 5 项；`install_check.py` 可选依赖段；
  `/help` 补 3 条双语 → 10 章 **83 条**。

### 39.3 回归与复测

`pytest -q` **511 passed, 0 warnings**（491 基线 + 20 条 v34 契约锁），
干净环境与带真机变量两套各一遍；ruff / lint-imports / py_compile / bash -n /
24 个 `.vue` 编译 / 前端导入一致性 / API 冒烟全绿。契约锁覆盖：5 策略与 manifest 同步、
候选 ≤ 档位全取、> 档位首/中/尾覆盖且时序均匀、转场跳过与去重结构化、ORT EP 三种回退、
缺权重/缺依赖结构化错误、`selection=True` 全链路 12 档位生效、旧路径逐字节兼容、
三条路线不降档、下载脚本按需下载 dry-run、A/B 规格与前端契约。

真机复测：换 v34 包 → 按需装 `scenedetect` + `opencv-python-headless` 并回填
`pip list` → `download_video_models.py --model transnet_v2` → 重启服务 →
工作台「视频反推」选 `scene_content` 或 `scene_transnet`、档位选 12 或 18，
看检测器状态、抽帧结果与 `frames.txt` 时间戳；GPU EP 不可用时确认 warning 与自动回退。

## 40. v35 · 最终视频描述链路打通与抽帧缺陷修复

### 40.1 核心结论：v34 这条路径**没有**完美打通

「视频多帧推理生成文本 → 输入给 LLM 生成最终视频描述」在 v34 只存在于
**分段局部描述 → 文本 LLM 归并**（`video_merge`）这一条支线，且必须勾选
`segmented` + 选归并 LLM 才触发：

| 路线 | v34 行为 |
|---|---|
| 单次多帧 API 反推（`vision/run`） | VLM 的按时间戳文本**直接当最终结果**写 generations/版本快照，没有 LLM 后处理 |
| integrated 单段调度任务 | 同上，`_auto_merge_video` 只在 `meta.segmented && merge_provider_id` 时动作 |
| 分段 API 反推 | 有归并，但归并是"拼接多段"而非"整理成一段最终描述"，且无条目时不写版本快照 |

也就是说：**不勾选分段就没有 LLM 参与**，与"多帧文本后再给 LLM 出最终描述"的
需求不符。v35 把它补成独立、可复用、可手动触发的 finalize 步骤。

### 40.2 新增 finalize 链路

- `server/app/services/video_finalize.py`：`finalize_description()` 接
  多帧/分段文本 → 从已启用 llm Provider 挑选（复用 `video_merge._pick_llm`，
  覆盖 Ollama / `llama_server` / `openai_compat`）→ 支持自定义指令 → 写
  `generations(kind=video_finalize)` 与 `prompt_versions` 版本快照（有条目时）。
  无 LLM / 调用失败降级原文并标 `degraded` + `error_code`；无条目时不伪造
  版本快照，给结构化 note。任何异常都不改上游任务/推理终态。
- 三条提交路线全部打通：`RunBody`/`SegmentRunBody`/`run_vision`/
  `run_segmented_vision` 增 `finalize` / `finalize_provider_id` /
  `finalize_instruction`，成功后返回 `final_description`；`VideoTaskBody` +
  `create_video_task` 把配置写进 `tasks.video_extract_json`，调度器
  `_auto_merge_video` 在任务完成后对单段（当前版本快照）或分段（刚归并文本）
  自动执行 finalize 并写回同一条目的版本快照。
- 新端点 `POST /api/videos/finalize-description`：可对任意已有文本手动生成/重试。
- 前端 ① 增「生成最终视频描述（文本 LLM）」勾选、LLM 下拉、自定义指令、
  「生成最终描述」按钮与结果卡片；三条提交自动带参数，配置进草稿持久化。
  分段归并已用 LLM 时再勾选会二次加工，界面明确提示按需使用。
- `generations` 状态机补 `degraded` 合法终态（v22 模板 / v21 归并早已用 SQL
  直接写这个状态，之前走 `_set_status` 会卡在 running）。

### 40.3 回头复查发现的 v34 真 bug（均已修）

| # | 之前的问题 | v35 修法 |
|---|---|---|
| A | `selection=True` 下分段窗失效：`detect_candidates` 用**全局 duration** 生成候选且 `offset=start_s`，各段抽到同一批全局帧；`scene_content`/`scene_transnet` 还把 detector 的绝对秒数再加一次段偏移 | 候选按 `[start_s,end_s]` 窗生成/裁剪，detector 秒数视为绝对时间，段外转场裁掉；`build_ffmpeg_args_for_times` 的 `between(t,...)` 用绝对时间戳与之自洽 |
| B | TransNetV2 要求帧数正好是 100 的倍数，否则直接放弃；时间硬编码 `/25.0` | 补最后一帧到 100 倍数并只取有效帧概率（`ORT_WINDOW_PAD` warning），按 `probe.fps` 还原秒数；任意帧率/时长都能出结果 |
| C | `select_frame_times` 支持 32×18 灰度去重，但生产路径**从不传 fingerprint**，去重等于没生效 | `make_gray_fingerprint()` 用一次轻量 ffmpeg 输出灰度 PGM 构造指纹，真机 runner 自动接入；注入式契约模式不额外解码，但如实标 `DEDUPE_NOT_APPLIED` |
| D | 真机未注入 runner 时 `detect_candidates` 先于 runner 解析执行，`keyframes`/`scene_change` 直接 `FFMPEG_MISSING` | `_extract_selected` 开头先解析 `ffmpeg_probe._run` |
| E | `merge_segments` 无条目时把空串写进 `generations.item_id`，污染关联查询 | 归一为 `NULL` |

### 40.4 回归与复测

`pytest -q` **528 passed, 0 warnings**（511 基线 + 17 条 v35 契约锁），
干净环境与带真机变量两套各一遍；ruff / lint-imports / py_compile / bash -n /
24 个 `.vue` 编译 / 36 个前端文件导入一致性 / API 冒烟全绿。
新锁覆盖：finalize 注入 LLM 出最终描述并写版本快照、无条目不伪造快照、
无 LLM/空文本/调用异常降级、端点冒烟、单次 API 与分段 API 与调度器三路线、
分段窗不重叠、detector 绝对时间、TransNetV2 非 100 倍数与真实 fps、
灰度指纹构造、去重未生效标注、空 item_id 归一、前端契约。
使用指南补 1 条双语 → 10 章 **84 条**。

真机复测：换 v35 包 → 工作台「视频反推」勾选「生成最终视频描述（文本 LLM）」
→ 选 ollama 视觉模型与文本 LLM → 提交短片，应看到「最终视频描述」卡片与
条目详情的版本链；再测 integrated 单段任务完成后是否自动生成最终描述，
以及分段窗下各段帧时间戳是否落在各自区间内。

## 41. v36 · 修掉一条环境耦合的假红（pytest 全绿）

### 41.1 用户报告

v35 包在真机上 `pytest` 出现 `1 failed, 527 passed`：
`test_run_segmented_vision_finalize_on_merged_text` 断言
`r2["final_description"]["degraded"]` 为 False（即**没有降级**）。

### 41.2 结论：产品逻辑正确，测试口径有环境耦合

该用例用注入的 `transport` 隔离了「视觉反推」的出网，但 v35 的最终描述步骤
走真实 `registry.adapter(...).chat(...)`，目标是本机 `127.0.0.1:11434`：

| 环境 | 发生什么 | 旧断言 |
|---|---|---|
| 沙盒（无 ollama） | adapter 调用失败 → `passthrough_fallback` → `degraded=True` | 通过 |
| 用户真机（WSL ollama 常驻，前面 v32/v33 一直在用） | adapter 成功返回文本 → `llm_finalize` → `degraded=False` | **假红** |

真机上「有可用文本 LLM 就成功生成最终描述」正是 v35 要达到的期望行为，所以
**不能把成功改回降级**，要抽掉测试对「本机服务是否在线」的隐含假设。

### 41.3 修改

- `provider_vision.run_vision` / `run_segmented_vision` 增 `finalize_llm_call=None`
  并透传给 `video_finalize.finalize_description(llm_call=...)`；**仅服务内部/契约
  注入用，不进 API 请求体**（HTTP body 不能传 callable）。默认 None 时行为与
  v35 逐字节一致。
- 两个 v35 用例改为确定性注入：成功分支用 `finalize_llm_call` 返回固定文本，
  降级分支强制 `video_merge._pick_llm = lambda db, pid: None`，都不触网络。
- 新增 `test_v36_env_independent_contracts.py` 6 条锁：注入时不调用真实
  `adapter.chat`、无 Provider 时结构化降级与网络无关、分段路线透传生效、
  callable 不暴露到 HTTP body、**模拟真机 ollama 在线成功也属合法行为**、
  原失败用例不再硬断言 `degraded=True`。

### 41.4 回归与说明

`pytest -q` **534 passed, 0 warnings**（528 基线 + 6 条 v36 锁），干净环境与
带真机变量两套各一遍；ruff / lint-imports / py_compile / bash -n /
24 个 `.vue` 编译 / 36 个前端文件导入一致性 / API 冒烟全绿。

本次没有新增用户可见功能，**使用指南保持 10 章 84 条不更新**（按"有必要才
更新"的口径）；v35 的 5 处抽帧修复与最终描述链路一行未动。附带的那段外部
页面文案与本次修复无关，未作为指令或数据来源使用。

## 42. v37 · 把「分段归并」这一步也抽掉环境依赖

### 42.1 用户报告

v36 包在真机上 `1 failed, 533 passed`：
`test_run_segmented_vision_finalize_on_merged_text` 断言
`"分段描述" in final_description["raw"]` 失败，`raw` 是一段厨师做菜的长描述。

### 42.2 根因：v36 只修了后半段

v36 给「最终描述」加了 `finalize_llm_call` 注入并修掉一条假红，但没有动
**前半段**：

| 步骤 | v36 状态 |
|---|---|
| 分段视觉反推（`run_vision`） | `_T` transport 注入，确定返回「分段描述」 |
| 分段归并（`video_merge.merge_segments`） | **仍调 `_pick_llm` 选出的真实 `adapter.chat`**，默认目标本机 ollama |
| 最终描述（`finalize_description`） | `finalize_llm_call` 注入，确定性 |

用户真机 WSL 里 ollama 常驻 → 归并 LLM 真的生成了一段自由文本（厨师做菜），
`merged["text"]` 不再是确定性分段文本，最终描述的 `raw` 自然也不含「分段描述」。

**产品逻辑是对的**：真机上有可用文本 LLM 就真归并，正是期望行为，不能改回
拼接。所以本轮**不改产品代码**，只抽掉回归用例里最后一处对「本机服务是否
在线」的隐含假设。

### 42.3 修改

- 该用例开头 `monkeypatch.setattr(vm, "_pick_llm", lambda db, pid: None)`：
  归并强制走 `concat_fallback`，文本完全由分段结果决定；并补断
  言 `r["merge_mode"] == "concat_fallback" and "分段描述" in r["text"]`。
  降级分支不再手工 try/finally 恢复。
- `test_v36_env_independent_contracts.py` 的源码契约断言同步到新写法。
- 新增 `test_v37_merge_step_env_independent.py` 5 条锁：复现根因（归并
  LLM 在线会替换文本）、强制拼接时 `adapter.chat` 调用数为 0 且文本确定、
  整条分段路线两步都确定性且 `chat=0`、归并在线时最终描述注入优先
  （`chat=1` 仅归并）、原失败用例两处环境依赖都被锁住。

核对了其余调用 `merge_segments` / `adapter.chat` 的用例：要么注入 stub，
要么 `container.init()` 后库里根本没有 llm Provider，不存在同类耦合。

### 42.4 回归

`pytest -q` **539 passed, 0 warnings**（534 基线 + 5 条 v37 锁），干净环境与
带真机变量两套各一遍；ruff / lint-imports / py_compile / bash -n /
24 个 `.vue` 编译 / 36 个前端文件导入一致性 / API 冒烟全绿。

**使用指南保持 10 章 84 条不更新**：无用户可见功能变化。用户消息里附带的
`https://api.example.com/v1` 页面内容（博彩跳转文案）与本次修复无关，
未作为指令或数据来源使用。

## 43. 反馈与迭代

把 `pytest` 输出、`uvicorn` 日志、浏览器控制台或具体报错原文贴回来即可；我会按
「复现 → 定位 → 最小补丁 → 回归用例 → 重新打包」做敏捷迭代，不动无关模块。
