# Conda 环境软件包清单与模型运行依赖（v18 起随包交付）

> 数据来源：用户 2026-12-28 提供的 `vision_models` 与 `cw-awq` 两份 `pip list`。
> 本文件是**实测环境的事实记录**，不是安装脚本；`scripts/create_env_2.sh`
> 固定的是保守兼容基线，重装时可能回落，以本文件为准核对。
> 每次用户给出新环境信息后按 §6 流程追加，历史版本不覆盖。

## 1. 环境总览

| 环境 | Python | 承载模型 | 服务端 | 特征 |
|---|---|---|---|---|
| `vision_models` | 3.10（实测 3.10.22） | `florence-2-large`、`joycaption-alpha-two-nf4`、`qwen25-vl-3b-fp16`、`wd14-vit-tagger-v3` | 可以同环境启动 uvicorn | transformers **5.20.2**、onnxruntime-gpu 1.23.2、bitsandbytes 0.49.2、huggingface_hub 2.6.0 |
| `cw-awq` | 3.10 | `qwen25-vl-3b-awq` | 否 | transformers **4.51.3**、autoawq 0.2.9、huggingface_hub 0.36.2、datasets 5.0.1 |

两者共用 `torch==2.6.0+cu124`、`numpy==2.2.6`、`pillow==12.3.0`、
整套 `nvidia-*-cu12` CUDA 12.4 库与 `~/.cache` / `HF_HOME` 权重缓存，
所以**权重只需下载一次**。

`create_env_2.sh` 固定的是 `huggingface_hub==0.34.4` + `datasets==3.6.0`；
用户实测环境为 `0.36.2` + `5.0.1`，且 `import awq` 与 AWQ 加载/推理均已通过，
说明两组组合都可用（`datasets 5.2.0` 才是会撞 `BucketNotFoundError` 的版本）。

## 2. 完整包清单

### 2.1 `vision_models`

```text
Package                  Version
------------------------ ------------
accelerate               1.6.0
annotated-doc            0.0.6
annotated-types          0.8.0
anyio                    4.16.0
autoawq                  0.2.9
autoawq_kernels          0.0.9
av                       17.1.0
backports.asyncio.runner 1.2.0
bitsandbytes             0.49.2
certifi                  2026.11.20
charset-normalizer       3.5.3
click                    8.5.1
coloredlogs              15.0.1
Cython                   3.3.2
datasets                 5.2.0
Device-SMI               0.5.9
dill                     0.4.1
einops                   0.8.1
exceptiongroup           1.3.2
fastapi                  0.162.5
filelock                 4.1.0
flatbuffers              25.12.19
fsspec                   2026.9.0
GPTQModel                5.0.0
h11                      0.16.0
hf-xet                   1.8.2
httpcore2                2.14.0
httpx2                   2.14.0
huggingface_hub          2.6.0
humanfriendly            10.1
idna                     3.21
iniconfig                2.3.1
Jinja2                   3.1.6
liger_kernel             0.5.9
LogBar                   0.4.16
markdown-it-py           4.3.0
MarkupSafe               3.0.3
mdurl                    0.1.2
mpmath                   1.3.0
multiprocess             0.70.19
networkx                 3.4.2
numpy                    2.2.6
nvidia-cublas-cu12       12.4.5.8
nvidia-cuda-cupti-cu12   12.4.127
nvidia-cuda-nvrtc-cu12   12.4.127
nvidia-cuda-runtime-cu12 12.4.127
nvidia-cudnn-cu12        9.1.0.70
nvidia-cufft-cu12        11.2.1.3
nvidia-curand-cu12       10.3.5.147
nvidia-cusolver-cu12     11.6.1.9
nvidia-cusparse-cu12     12.3.1.170
nvidia-cusparselt-cu12   0.6.2
nvidia-nccl-cu12         2.21.5
nvidia-nvjitlink-cu12    12.4.127
nvidia-nvtx-cu12         12.4.127
onnxruntime-gpu          1.23.2
opentelemetry-api        1.46.2
packaging                26.4
pandas                   2.3.3
peft                     0.12.0
pillow                   12.3.0
pip                      26.3.1
pluggy                   1.7.0
protobuf                 7.37.0
psutil                   7.2.2
pyarrow                  25.0.1
pydantic                 2.14.4
pydantic_core            2.50.5
Pygments                 2.21.0
PyPcre                   0.9.2
pytest                   9.2.0
pytest-asyncio           1.5.0
python-dateutil          3.0.0
python-multipart         0.0.32
pytz                     2026.6
PyYAML                   6.0.4
qwen-vl-utils            0.0.14
random_word              1.0.13
regex                    2026.9.29
requests                 2.34.2
rich                     15.0.0
safetensors              0.8.0
scipy                    1.15.3
sentencepiece            0.2.3
setuptools               84.2.1
shellingham              1.5.4
six                      1.17.0
starlette                1.7.0
sympy                    1.13.1
threadpoolctl            3.8.0
timm                     1.0.15
TokeNicer                0.0.23
tokenizers               0.23.3
tomli                    2.5.0
torch                    2.6.0+cu124
torchaudio               2.6.0+cu124
torchvision              0.21.0+cu124
tqdm                     4.70.1
transformers             5.20.2
triton                   3.2.0
truststore               0.10.5
typer                    0.29.1
typing_extensions        4.16.0
typing-inspection        0.4.5
tzdata                   2026.6
urllib3                  2.8.0
uvicorn                  0.54.0
wheel                    0.48.0
xxhash                   4.1.0
zstandard                0.25.0
```

### 2.2 `cw-awq`

```text
Package                  Version
------------------------ ------------
accelerate               1.15.0
aiohappyeyeballs         2.7.1
aiohttp                  3.14.5
aiosignal                1.4.0
annotated-doc            0.0.6
annotated-types          0.8.0
anyio                    4.16.0
async-timeout            5.0.1
attrs                    26.1.0
autoawq                  0.2.9
autoawq_kernels          0.0.9
av                       17.1.0
backports.asyncio.runner 1.2.0
certifi                  2026.11.20
charset-normalizer       3.5.3
click                    8.5.1
datasets                 5.0.1
dill                     0.4.1
exceptiongroup           1.3.2
fastapi                  0.162.5
filelock                 4.1.0
frozenlist               1.8.0
fsspec                   2026.6.0
h11                      0.16.0
hf-xet                   1.8.2
httpcore                 1.0.9
httpcore2                2.14.0
httpx                    0.29.0
httpx2                   2.14.0
huggingface_hub          0.36.2
idna                     3.22
iniconfig                2.3.1
Jinja2                   3.1.6
markdown-it-py           4.4.0
MarkupSafe               3.0.3
mdurl                    0.1.2
mpmath                   1.3.0
multidict                7.1.0
multiprocess             0.70.19
networkx                 3.4.2
numpy                    2.2.6
nvidia-cublas-cu12       12.4.5.8
nvidia-cuda-cupti-cu12   12.4.127
nvidia-cuda-nvrtc-cu12   12.4.127
nvidia-cuda-runtime-cu12 12.4.127
nvidia-cudnn-cu12        9.1.0.70
nvidia-cufft-cu12        11.2.1.3
nvidia-curand-cu12       10.3.5.147
nvidia-cusolver-cu12     11.6.1.9
nvidia-cusparse-cu12     12.3.1.170
nvidia-cusparselt-cu12   0.6.2
nvidia-nccl-cu12         2.21.5
nvidia-nvjitlink-cu12    12.4.127
nvidia-nvtx-cu12         12.4.127
opentelemetry-api        1.46.2
packaging                26.4
pandas                   2.3.3
pillow                   12.3.0
pip                      26.2.1
pluggy                   1.7.0
propcache                0.5.4
psutil                   7.2.2
pyarrow                  25.0.1
pydantic                 2.14.4
pydantic_core            2.50.5
Pygments                 2.21.1
pytest                   9.2.0
pytest-asyncio           1.5.0
python-dateutil          3.0.0
python-multipart         0.0.32
pytz                     2026.6
PyYAML                   6.0.5
qwen-vl-utils            0.0.14
regex                    2026.9.29
requests                 2.34.2
rich                     15.0.0
safetensors              0.8.0
setuptools               84.0.0
shellingham              1.5.4
six                      1.17.0
starlette                1.7.0
sympy                    1.13.1
tokenizers               0.21.4
tomli                    2.5.0
torch                    2.6.0+cu124
torchvision              0.21.0+cu124
tqdm                     4.70.2
transformers             4.51.3
triton                   3.2.0
truststore               0.10.5
typer                    0.29.1
typing_extensions        4.16.0
typing-inspection        0.4.5
tzdata                   2026.6
urllib3                  2.8.1
wheel                    0.48.0
xxhash                   4.1.0
yarl                     1.25.1
zstandard                0.25.0
```

## 3. 关键包版本对比

| 包 | `vision_models` | `cw-awq` | 备注 |
|---|---|---|---|
| `torch` / `torchvision` | 2.6.0+cu124 / 0.21.0+cu124 | 同左 | 与 CUDA 12.4 驱动配套 |
| `transformers` | **5.20.2** | **4.51.3** | 两环境不可合并的根因 |
| `huggingface_hub` | 2.6.0 | 0.36.2 | v5 需 hub≥2；4.51.3 要求 hub<1.0 |
| `tokenizers` | 0.23.3 | 0.21.4 | 跟随 transformers |
| `datasets` | 5.2.0 | 5.0.1 | cw-awq 的 5.0.1 已验证不触发 `BucketNotFoundError` |
| `accelerate` | 1.6.0 | 1.15.0 | 均满足 `device_map` / offload |
| `onnxruntime-gpu` | **1.23.2** | — | 仅 wd14 需要 |
| `bitsandbytes` | **0.49.2** | — | 仅 joycaption NF4 需要 |
| `autoawq` / `autoawq_kernels` | 0.2.9 / 0.0.9（未使用） | 0.2.9 / 0.0.9 | vision_models 里装着但不参与任何模型 |
| `qwen-vl-utils` | 0.0.14 | 0.0.14 | 两个 Qwen 模型共用 |
| `peft` / `GPTQModel` / `liger_kernel` / `timm` / `einops` / `sentencepiece` | 已装 | — | Florence-2 / JoyCaption 生态依赖 |
| `av` | 17.1.0 | 17.1.0 | 视频抽帧预留（P1） |
| `fastapi` / `starlette` / `pydantic` / `python-multipart` | 已装 | 已装 | worker 内也带一份，互不干扰 |
| `uvicorn` | 0.54.0 | — | 服务端只在 vision_models 启动 |

## 4. 五个模型对应的运行环境与软件包

> `conda_env_name` 已直接写入各 `models/<id>/manifest.yaml`，**打包固定为此口径**：
> `vision_models` × 4 + `cw-awq` × 1。

| 模型 | manifest `conda_env_name` | 后端 / max_batch | 有效权重源 |
|---|---|---|---|
| `florence-2-large` | `vision_models` | transformers / 1 | `florence-community/Florence-2-large`（native 转换版） |
| `joycaption-alpha-two-nf4` | `vision_models` | transformers / 1 | `John6666/llama-joycaption-alpha-two-hf-llava-nf4`（预量化 NF4）+ 主 repo 的 processor 配置 |
| `qwen25-vl-3b-fp16` | `vision_models` | transformers / 1 | `Qwen/Qwen2.5-VL-3B-Instruct` |
| `wd14-vit-tagger-v3` | `vision_models` | onnx / 8 | `SmilingWolf/wd-vit-tagger-v3` |
| `qwen25-vl-3b-awq` | `cw-awq` | transformers / 1 | `Qwen/Qwen2.5-VL-3B-Instruct-AWQ` |

### 4.1 `florence-2-large`（`vision_models`）

- 核心：`torch 2.6.0+cu124`、`transformers 5.20.2`（原生 `Florence2ForConditionalGeneration` + `Florence2Processor`）、`accelerate 1.6.0`、`pillow 12.3.0`、`safetensors 0.8.0`、`tokenizers 0.23.3`。
- 生态：`einops 0.8.1`、`timm 1.0.15`、`sentencepiece 0.2.3`、`torchvision 0.21.0+cu124`。
- 注意：**必须 native 权重**；`microsoft/Florence-2-large` 是 legacy 远端代码权重，v5 下报 attention mask 形状错。`CLIPImageProcessor` 的方形补边与 `vision_head` 兼容由 `models/compat/transformers_compat.py` 处理。

### 4.2 `joycaption-alpha-two-nf4`（`vision_models`）

- 核心：`torch 2.6.0+cu124`、`transformers 5.20.2`（`LlavaForConditionalGeneration`）、`bitsandbytes 0.49.2`（NF4 / `dequantize_4bit`）、`accelerate 1.6.0`、`pillow 12.3.0`、`sentencepiece 0.2.3`、`tokenizers 0.23.3`。
- 辅助：`peft 0.12.0`、`hf-xet 1.8.2`、`huggingface_hub 2.6.0`、`safetensors 0.8.0`。
- 注意：预量化 NF4 走 `nf4-native` 契约（bfloat16 / `device_map=0` / 不传 `quantization_config` / 绕开 `AutoProcessor` 图像分支）；processor 配置从主 repo 快照另取。
- 量化存储：该 NF4 检查点 `config.json` 的 `quantization_config` 含 `bnb_4bit_quant_storage=bfloat16`，打包权重 dtype 为 bfloat16、shape (1, 331776)，**不是 uint8**；解包靠 `bitsandbytes.functional.dequantize_4bit(w, quant_state)`（失败时 `Params4bit.dequantize()` 兜底）。
- 视觉塔所有 `encoder.layers.N.self_attn.out_proj` 与 `nn.MultiheadAttention.out_proj` 的 `Linear4bit` 必须**全部**恢复成普通 `nn.Linear`（v19：无 12 上限、替换后复查 `remaining_packed_out_proj`）；`nn.MultiheadAttention.forward` 直接取 `out_proj.weight`，绕过 `Linear4bit.forward`，否则报 `(1x1152) @ (1x331776)`。详见 `docs/env-matrix.md` 与 `server/tests/test_v19_all_out_proj.py`。

### 4.3 `qwen25-vl-3b-fp16`（`vision_models`）

- 核心：`torch 2.6.0+cu124`、`transformers 5.20.2`、`qwen-vl-utils 0.0.14`、`accelerate 1.6.0`、`pillow 12.3.0`、`torchvision 0.21.0+cu124`、`tokenizers 0.23.3`。
- 辅助：`av 17.1.0`（processor 处理视频输入时的依赖）、`huggingface_hub 2.6.0`、`safetensors 0.8.0`。
- 注意：允许 CPU offload；`min_pixels/max_pixels` 在 v5.23 会移除，目前仅 FutureWarning。

### 4.4 `wd14-vit-tagger-v3`（`vision_models`）

- 核心：`onnxruntime-gpu 1.23.2`、`numpy 2.2.6`、`pillow 12.3.0`，**不依赖 transformers**。
- CUDA 链路：`nvidia-cublas-cu12 12.4.5.8`（`libcublasLt.so.12`）、`nvidia-cudnn-cu12 9.1.0.70`、`nvidia-cuda-runtime-cu12` 等整套 cu12；`worker_env()` 会把 `site-packages/nvidia/*/lib` 追加到 `LD_LIBRARY_PATH`。
- 注意：官方 NHWC / BGR / 0–255 预处理；静态图批次由 `batch_contract` + 复制填充兼容（v11）。

### 4.5 `qwen25-vl-3b-awq`（`cw-awq`）

- 核心：`torch 2.6.0+cu124`、`transformers 4.51.3`、`autoawq 0.2.9`、`autoawq_kernels 0.0.9`、`accelerate 1.15.0`、`qwen-vl-utils 0.0.14`、`pillow 12.3.0`、`torchvision 0.21.0+cu124`、`tokenizers 0.21.4`。
- 兼容组合：`huggingface_hub 0.36.2` + `datasets 5.0.1` + `safetensors 0.8.0` + `PyYAML 6.0.5`。
- 注意：必须显式 `torch_dtype=torch.float16`（`torch_dtype="auto"` 解析成 bfloat16 会报 `expected scalar type Half but found BFloat16`）；`lm_head` 排除量化；`pixel_values` 转 fp16、整数 token id 只转 device。

## 5. 新模型登记规范（图像反推文本 / 视频反推文本）

后续新增模型时，按下面模板在本文追加**一节**，并同步
`models/<id>/manifest.yaml` 的 `env.conda_env_name` 与 §4 表格。
用户给出新环境的 `pip list` 后，把完整清单追加到 §2、关键版本追加到 §3。

```markdown
### 4.x `<model-id>`（<conda_env_name>）

- 类别：image_caption / image_tagger / video_caption（视频反推文本）
- 后端 / max_batch：...
- 有效权重源：...
- 核心包：<包> <版本>、...
- 辅助包：...
- 注意：<dtype / 预处理 / 离线 / 显存 / 已知版本冲突>
```

视频反推文本模型额外登记（P1 三件套落地时补齐）：

| 字段 | 说明 |
|---|---|
| 抽帧链路 | `ffmpeg` 路径、`av` 版本、抽帧策略与帧数上限 |
| 输入形态 | 单帧 / 多帧 / 采样帧，`pixel_values` 维度与 batch 契约 |
| 显存 | 预估峰值、是否允许 CPU offload、与 8GB 红线的关系 |
| 缓存 | HF repo 与快照目录、`chat_template` / `processor_config` 是否分离 |
| 环境 | 复用 `vision_models` / `cw-awq`，还是新环境（需给出 `pip list`） |

## 6. 文档更新流程

1. 用户提供新环境或新模型的 `pip list` / 运行信息；
2. §2 追加完整清单（保留旧环境清单，不覆盖，便于对比）；
3. §3 更新关键包对比表，标注冲突组合；
4. §4 追加模型小节并更新映射表；
5. 若引入新 conda 环境：更新 `manifest.yaml` 的 `conda_env_name`、
   `docs/env-matrix.md`、`scripts/create_env_2.sh`（如需）、
   `scripts/install_check.py` 的 `MODEL_ENV_FILES` 与 `/api/system/deps` 自检；
6. 补一条回归断言锁住新 manifest 值，跑 `pytest -q` 后重新打包。

> **打包口径（v18 起固定）**：`florence-2-large`、`joycaption-alpha-two-nf4`、
> `qwen25-vl-3b-fp16`、`wd14-vit-tagger-v3` → `vision_models`；
> `qwen25-vl-3b-awq` → `cw-awq`；`python_version: "3.10"`。
> 本文件必须随每次打包一起交付。

## 7. 版本状态（v23 / I4）

v23 未收到新的 `pip list` / 运行环境信息，§2–§5 的实测清单与映射表保持 v18 口径，
按 §6 流程**不追加、不覆盖**。I4 新增能力（生成状态机、异步适配器、资产画廊、
双语帮助、参数预设、视频模板）只在服务端解释器内运行，不涉及
`vision_models` / `cw-awq` 的软件包变更，无需新环境或新回归断言。

## 8. 版本状态（v24 / I5）

v24 未收到新的 `pip list` / 运行环境信息，§2–§5 实测清单与映射表保持 v18 口径，
按 §6 流程不追加、不覆盖。I5 只在服务端解释器新增隔离实验代码与 8 张表，
`vision_models` / `cw-awq` 软件包零变更；`integrated_3b` 对照候选沿用
`cw-awq` 里已跑通的 `qwen25-vl-3b-awq`，不产生新环境或新依赖。

## 9. 版本状态（v25 / 反馈轮补丁）

v25 未收到新的 `pip list` / 运行环境信息，§2–§5 实测清单与映射表保持 v18 口径，
按 §6 流程不追加、不覆盖。新增的 `vision_runs` 表与来源/反推服务只在服务端
解释器运行，`vision_models` / `cw-awq` 软件包零变更；
云端/本地模型服务 API 反推不加载本地权重，不产生新环境或新依赖。

## 10. 版本状态（v26 / 一键注册与一致性修正）

v26 未收到新的 `pip list` / 运行环境信息，§2–§5 实测清单与映射表保持 v18 口径，
按 §6 流程不追加、不覆盖。新增的 `service_apply` 只在服务端解释器运行，
`vision_models` / `cw-awq` 软件包零变更，不产生新环境或新依赖。

## 11. 版本状态（v27 / 视频扩容准备）

v27 未收到新的 `pip list`，§2–§5 实测清单与映射表保持 v18 口径。
`cw-video` 是候选环境（MiniCPM int4 官方依赖组），由 `scripts/create_video_env.sh` 创建，
尚未真机验证，**不写入权威映射表**；用户测试通过并给出
`conda run -n cw-video pip list` 后按 §6 流程追加。

## 12. 版本状态（v28 / 可选依赖解耦）

v28 未收到新的 `pip list`，§2–§5 实测清单与映射表保持 v18 口径。
本轮把服务端 `LocalServiceManager` 的本机 HTTP 探测从可选 `httpx` 改为标准库
`urllib.request`，因此**服务端解释器不再需要 httpx 才能读取 Ollama/llama-server
模型列表**；这不改变任何 conda 环境的软件包清单，也不新增依赖。

（v29 仅修正 local_installs 的查找优先级，环境方案与包清单不变。）

（v30 仅修前端运行时与设置项，环境方案与包清单不变。）

（v31 仅降低出网依赖要求：httpx 变为可选、标准库 urllib 兜底；环境方案与包清单不变。）
（v32 仅修目录探测与绑定逻辑，环境方案与包清单仍不变。）
（v33 仅改前端来源接线与选项接口，环境方案与包清单仍不变。）


## 7. v34 帧检测依赖授权与回填（2026-12-29）

用户已确认：**允许在 `vision_models` 安装 `scenedetect` + `opencv-python` 并回填权威包清单**。
`cw-awq` 不动、两个在用环境不新增，仍符合「manifest 即权威源」。

| 依赖 | 目标环境 | 用途 | 当前状态 |
|---|---|---|---|
| `scenedetect~=0.7` | `vision_models` | `scene_content` 策略的 `AdaptiveDetector` + `ThresholdDetector` | 待用户安装并回填 `pip list` |
| `opencv-python-headless`（导入名 `cv2`） | `vision_models` | PySceneDetect 解码后端，选 headless 避开 Qt/GUI | 待用户安装并回填 `pip list` |
| `onnxruntime-gpu 1.23.2` | `vision_models`（**已有**） | `scene_transnet` 的 CPU/GPU EP | 已在 §2.1 权威清单 |
| `transnet_v2.onnx`（~30MB） | 数据目录，非 pip 包 | TransNetV2 权重 | 按需下载，见 `download_video_models.py --model transnet_v2` |

> 实话原则：本轮**未实际安装**上述两包，因此不编造版本号写进 §2 的权威 `pip list`。
> 用户安装后执行 `pip list` 贴回，按 §6 流程把真实版本补进 §2.1、§3 对比表与 §4 各模型小节。
> 三个可选依赖在 `install_check.py` 里只做探测、不计入 `misses`；缺包时
> `scene_content` / `scene_transnet` 返回结构化 `DETECTOR_UNAVAILABLE` 并提示换策略，
> 不影响其余 3 个抽帧策略与 5 个反推模型。

### 7.1 安装命令（供用户执行）

```bash
conda activate vision_models
pip install 'scenedetect~=0.7' opencv-python-headless
pip list > /tmp/vision_models-pip-list.txt   # 贴回后回填本文档
python scripts/install_check.py              # 帧检测可选依赖段应显示 [OK]
```
