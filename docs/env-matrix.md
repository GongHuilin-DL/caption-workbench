# P0 模型运行环境矩阵（2 环境方案）

> **v18 起 manifest 即权威源**：5 份 `models/<id>/manifest.yaml` 已直接写为
> `vision_models` × 4 + `cw-awq` × 1，`python_version: "3.10"`，直接启动
> uvicorn 即可，**不再需要** `CW_CONDA_ENV_OVERRIDE` / `CW_CONDA_ENV_MAP`。
> 完整 `pip list` 与逐模型软件包见 `docs/conda-env-packages.md`（随包交付）。
>
> 依据：v3/v4 本机实测日志 + 用户 2026-12-28 提供的两个环境 `pip list`
> （`vision_models`：transformers 5.20.2 / torch 2.6.0+cu124 /
> onnxruntime-gpu 1.23.2 / bitsandbytes 0.49.2 / huggingface_hub 2.6.0；
> `cw-awq`：transformers 4.51.3 / autoawq 0.2.9 / huggingface_hub 0.36.2；
> 均 Python 3.10）。

## 结论：2 个环境即可覆盖全部 5 个真模型

| 环境 | 用途 | 关键基线 |
|---|---|---|
| **vision_models**（已有，主环境） | 4 个模型 + 服务端 | `transformers==5.20.2`、`torch==2.6.0+cu124`、`onnxruntime-gpu==1.23.2`、`bitsandbytes==0.49.2`、`nvidia-cudnn-cu12==9.1.0.70`、`nvidia-cublas-cu12==12.4.5.8`、`pillow`、`huggingface_hub==2.6.0` |
| **cw-awq**（仅 1 个模型） | qwen25-vl-3b-awq | `torch==2.6.0+cu124`、`transformers==4.51.3`、`autoawq==0.2.9`、`autoawq_kernels==0.0.9`、`huggingface_hub==0.36.2`、`datasets==5.0.1`（用户实测；`create_env_2.sh` 固定保守组合 `0.34.4`/`3.6.0`，两者均可用）、`accelerate==1.15.0`、`qwen-vl-utils==0.0.14`、`pillow`、`pyyaml` |

服务端解释器与 `vision_models` 可以是同一个（用户当前即如此）。

## 逐模型基本环境与实测状态

| 模型 | 运行时依赖 | transformers 要求 | manifest `conda_env_name` | 早期实测 |
|---|---|---|---|---|
| qwen25-vl-3b-fp16 | torch / accelerate / qwen-vl-utils / pillow | ≥4.49，v5 原生可用 | `vision_models` | ✅ completed，17.3s，6624 MB |
| wd14-vit-tagger-v3 | onnxruntime-gpu ≥1.17 + CUDA 12.* + cuDNN 9.* + libcublasLt.so.12 + numpy / pillow | **不依赖 transformers** | `vision_models` | ⚠️ CUDA EP 已生效，但预处理布局错（v4 修） |
| florence-2-large | torch / einops / timm / sentencepiece / accelerate | v5 原生 `Florence2ForConditionalGeneration` + `Florence2Processor`，**必须配 native 权重**（见下节） | `vision_models` | ⚠️ v6 用 legacy 权重在 v5 下推理报 attention mask 错；v7 起强制区分权重格式 |
| joycaption-alpha-two-nf4 | torch / bitsandbytes NF4 / accelerate / sentencepiece | v5 仍提供 `LlavaForConditionalGeneration` | `vision_models` | ⚠️ v6 报错显示主 repo 缺 4 个权重分片；v7 自检与加载前检查均覆盖 |
| qwen25-vl-3b-awq | autoawq 0.2.9 + autoawq_kernels + torch 2.6.0 / accelerate / qwen-vl-utils | **必须 4.51.3**（autoawq 最后验证组合，v5 移除 `no_init_weights`） | **`cw-awq`** | ❌ 早期 `ImportError: cannot import name 'no_init_weights'`；v6 起已跑通 |

逐模型的完整软件包清单见 `docs/conda-env-packages.md` §4。

### 为什么 AWQ 必须单独一个环境

AutoAWQ 0.2.9 已停止维护，官方注明最后验证配置为 **Torch 2.6.0 + Transformers
4.51.3**；它从 `transformers.modeling_utils` 导入私有符号 `no_init_weights`，
而 transformers 5.x 已移除该符号，实测报错
`ImportError: cannot import name 'no_init_weights' from 'transformers.modeling_utils'`。
同时 autoawq 安装时会把 transformers 强制降级到 4.47.1，与 v5 环境直接冲突——
因此不可能在 `vision_models` 里同时跑 AWQ 与 Florence-2/Qwen-FP16。

好消息是 autoawq 0.2.9 的发布说明里正好包含 "Add Qwen2.5-VL"，与本项目
`qwen25-vl-3b-awq` 完全对应，单独环境即可跑通，不需要第三个环境。

## 启动方式（v18：manifest 即权威源）

```bash
# WSL / Linux，在启动 uvicorn 的同一个 shell；无需任何 CW_CONDA_ENV_* 变量
conda activate vision_models       # 服务端解释器
uvicorn app.main:app --host 127.0.0.1 --port 8321
```

5 份 manifest 已写死：`florence-2-large` / `joycaption-alpha-two-nf4` /
`qwen25-vl-3b-fp16` / `wd14-vit-tagger-v3` → `vision_models`，
`qwen25-vl-3b-awq` → `cw-awq`。`/api/models`、`/api/system/deps`、
`install_check.py` 都按此解析，模型管理页显示的即真实环境名。

**兼容后门（仅在临时联调时用）**：`CW_CONDA_ENV_MAP[model_id]` >
`CW_CONDA_ENV_OVERRIDE` > manifest 声明的 `conda_env_name`。
注意沿用 v4~v17 的旧命令 `export CW_CONDA_ENV_OVERRIDE=vision_models`
会把 AWQ 也拉回 `vision_models`，触发
`ImportError: cannot import name 'no_init_weights'`；
`install_check.py` 检测到这种冲突会打 `[WARN]`。
mock 模型始终走服务端解释器，不受任何覆盖影响。

## 创建/修复第二个环境

```bash
bash scripts/create_env_2.sh       # WSL / Linux；已存在则自动进入"修复模式"
```

脚本只创建/修复 `cw-awq`，不会动 `vision_models`。要点：
1. 先装 torch 2.6.0+cu124（与 `vision_models` 一致，共享 HF 权重缓存）；
2. 再装 autoawq 0.2.9（它会把 transformers 降到 4.47.1）；
3. **最后**把 transformers 固定回 4.51.3，并同时固定
   `huggingface_hub==0.34.4` 与 `datasets==3.6.0`。

### v4 `create_env_2.sh` 的坑（v5 已修）

实测报错：
```
ImportError: cannot import name 'BucketNotFoundError' from 'huggingface_hub.errors'
  at datasets/arrow_dataset.py:74 → ... → awq/quantize/quantizer.py → import awq
```

三方约束撞车，不是 CUDA 或 torch 问题：

| 包 | 声明 |
|---|---|
| `transformers==4.51.3` | `huggingface-hub<1.0,>=0.30.0` |
| `autoawq==0.2.9` | `datasets>=2.20`（**无上界**）、`huggingface_hub>=0.26.5` |
| `datasets==5.2.0`（被无上界拉进来） | `from huggingface_hub.errors import BucketNotFoundError` |

`BucketNotFoundError` 只存在于 `huggingface_hub>=2.x`，但 transformers 4.51.3
把 hub 压在 `<1.0`（实测解析到 0.34.4，无该符号）→ `import awq` 直接失败。
修法就是**把 datasets 压回与 hub<1.0 兼容的 3.6.0**，并显式固定 hub 版本；
v5 的脚本会检测已有环境并进入修复模式，不必重建：

```bash
bash scripts/create_env_2.sh
# 等价于：conda run -n cw-awq python -m pip install \
#   transformers==4.51.3 huggingface_hub==0.34.4 datasets==3.6.0
conda run -n cw-awq python -c "import torch,transformers,huggingface_hub,datasets,awq; print('ok')"
```

期望输出：`torch 2.6.0+cu124`、`transformers 4.51.3`、`huggingface_hub 0.34.4`、
`datasets 3.6.0`、`awq ok`（`import awq` 会打印一条 DeprecationWarning，正常）。

## qwen-awq 加载/推理的两个必选配置（v6）

`cw-awq` 里模型能加载成功但一提交任务就
`RuntimeError: expected scalar type Half but found BFloat16`，根因不在环境缺包，
而在 `Qwen2.5-VL-3B-Instruct-AWQ/config.json` 里 `"torch_dtype": "bfloat16"`：

- `torch_dtype="auto"` 会被解析成 config 的 bfloat16；
  `AwqHfQuantizer.update_torch_dtype` 只警告不纠正，AWQ 的 `scales` 因此保持
  bfloat16，而 AWQ GEMM kernel 只接受 float16（transformers PR #37383 同因）。
- 同一份 config 的 `modules_to_not_convert` 只有 `["visual"]`，量化器便不再
  调用 `get_keys_to_not_convert`；`tie_word_embeddings: true` 的 lm_head 仍被
  转成 `WQLinear_GEMM`，但权重里没有 `lm_head.qweight/qzeros/scales` →
  随机初始化。即使 dtype 修好，输出也是乱码。

v6 的 AWQ worker 因此固定三件事：显式 `torch_dtype=torch.float16`、
加载前把 `lm_head` 加进 `modules_to_not_convert`（先查权重索引确认确实没有
lm_head 量化键）、加载后兜底把非 float16 的 `scales` 转成 float16；推理时
`pixel_values` 转 float16 而整数 token id 只转 device。
`model_load_info` 事件的 `dtype` / `awq` 字段回报这些修正是否生效
（`skip_lm_head` / `scales_cast` / `modules_to_not_convert`）。

加载日志里这两行属已知且无害：`torch.bfloat16 is not supported for AWQ
CUDA/XPU kernels yet. Casting to torch.float16`（autoawq 的行为）、
`Using a slow image processor as use_fast is unset`（4.51 的提示）。

## 权重与离线

5 个 repo 的缓存由 `scripts/download_models.py` 负责，两个环境共享同一份
hub 缓存（默认 `~/.cache/huggingface/hub`，也可在启动服务的 shell 设
`HF_HOME` 或 `HF_HUB_CACHE` 指到已有缓存，例如 `/mnt/h/whisper-models/hub`；
`/api/system/deps`、`install_check.py`、`check_snapshots.py` 三者口径一致）。v3 起 worker 默认注入 `HF_HUB_OFFLINE=1` /
`TRANSFORMERS_OFFLINE=1` / `HF_HUB_DISABLE_XET=1`，v4 起把 repo 先解析成本地
snapshot 目录再交给 `from_pretrained`，避免任何联网校验。首次下载权重时在启动
服务的 shell 设 `CW_OFFLINE=0`。

缓存根目录按 `HF_HUB_CACHE` → `HF_HOME/hub` → `~/.cache/huggingface/hub` 的顺序探测。
本机权重在 `/mnt/h/whisper-models/hub`，所以在启动 uvicorn 的 shell 里设：

```bash
export HF_HOME=/mnt/h/whisper-models      # 等价于 HF_HUB_CACHE=/mnt/h/whisper-models/hub
```

### `IncompleteSnapshotError` 与"缓存缺 8 个文件"

huggingface_hub 2.x 的 `snapshot_download(local_files_only=True)` 会对缓存树里
**所有**文件做完整性校验，缺 `.gitattributes` / `LLAMA_LICENSE` / `*.md` 之类
附带文件就抛 `IncompleteSnapshotError`，哪怕权重与配置齐全。v5 的
`resolve_offline_snapshot()` 用 `allow_patterns=必需文件` 把校验范围收紧，并直接
扫描 `snapshots/*/` 找含 `config.json` + 权重的目录；纯本地目录交给
`from_pretrained` 不再触发任何 hub 校验。

先跑自检看快照里到底有什么、缺哪些关键文件：

```bash
python scripts/check_snapshots.py                         # 只报告
HF_ENDPOINT=https://hf-mirror.com python scripts/check_snapshots.py --complete joycaption
```

补齐方式二选一：① 启动服务的 shell 设 `CW_OFFLINE=0`（必要时配镜像）并跑
`python scripts/download_models.py --only joycaption`；② 把已有完整快照目录
填到 设置 → 模型配置 → `model_path` 跳过 hub 解析。缓存里已有
`models--John6666--llama-joycaption-alpha-two-hf-llava-nf4`（预量化 NF4）时，
也可把它的 snapshot 目录填到 `model_path`，省掉加载时在线 NF4 量化。

### Florence-2：legacy 权重不能配 transformers>=5（v7）

`microsoft/Florence-2-large` 是 `trust_remote_code` 时代的权重
（`pytorch_model.bin` + `modeling_florence2.py` / `processing_florence2.py`），
只能配 transformers 4.4x（社区实测 4.45.0 可跑）。在 `vision_models` 的
transformers 5.20.2 下强加载会出现两类症状：

- LOAD REPORT 报 `language_model.model.{encoder,decoder}.embed_tokens.weight`
  与 `language_model.lm_head.weight` **MISSING**（tied embeddings 随机初始化）；
- `generate` 阶段 `Attention mask should be of size (1, 1, 1951, 1951),
  but is torch.Size([1, 1, 14, 14])`（旧远端代码与 v5 的 masking API 冲突）。

官方转换版权重在 `florence-community/Florence-2-large`，v5 原生
`Florence2ForConditionalGeneration` + `AutoProcessor` 直接可用。补齐步骤：

```bash
HF_ENDPOINT=https://hf-mirror.com python scripts/download_models.py --only florence2-native
python scripts/check_snapshots.py        # 看 [florence2-native] 段拿到 snapshot 路径
```

把该 snapshot 目录填到 设置 → 模型配置 → `model_path`（或把 `hf_repo` 覆盖为
`florence-community/Florence-2-large` 并设 `CW_OFFLINE=0` 让服务下载）。
v7 的 worker 会**自动优先**扫描缓存里的 native 替代快照，命中即直接用，不必手填；
只有全是 legacy 且 transformers>=5 时，才在加载期报出带上述命令的明确诊断，
不再让裸 attention mask 错误飘到 UI。

`check_snapshots.py` 会打印每个快照的格式（`legacy` / `native` / `unknown`），
其中 legacy 段直接给出改用 native 的提示。方形补边与 `pixel_values` 非方形兜底
（v5 修）在两条路径下都保留。

> **v19 全量恢复（用户 v16 实测收口）**：v16 的 `order[:12]` 上限让
> 24+ 个 SigLIP `encoder.layers.N.self_attn.out_proj` 分批修复，日志出现
> "运行时自愈后仍失败：repaired=[...layers.12..., ...layers.13...]"——
> 加载期修 0~11、自愈修 12~23，剩下的仍在 forward 里。`previous_weight_dtype:
> torch.bfloat16` 说明该 NF4 检查点用 `bnb_4bit_quant_storage=bfloat16`
> （打包权重 shape (1, 331776)，不是 uint8），`dequantize_4bit` 配
> quant_state 已能还原真实权重。v19 去掉上限、**一次恢复全部**打包
> out_proj（≤32 个 1152×1152，bf16 ~70MB，不动 LLM 4bit 权重），
> 替换后复查 `remaining_packed_out_proj`，worker 侧
> `_restore_out_proj_fully` 循环收敛；解包链补 `Params4bit.dequantize()`
> 兜底，MHA 识别补 duck typing。
>
> **v16 全模型事实选目标 + 运行时自愈**：v15 只在名字含 `vision` 的模块下扫描，
> 且命中 `out_proj` 就停，真机出现"已恢复 out_proj 但仍报同样形状错"——
> 真凶挂在不带 vision 的路径或有多个打包层。v16 按确定性事实
> （`nn.MultiheadAttention.forward` 直取 `out_proj.weight`，绕过
> `Linear4bit.forward`）全模型扫描，合并恢复 `MHA.out_proj` / 任何
> `out_proj` 打包层 / vision / head-attention 打包层（≤12），LLM 4bit 权重
> 只列入只读 `all_packed` 诊断清单、绝不解包；`generate` 抛 mat1/mat2 时
> 再扫一次并重试一次。诊断含 `scan_mode` / `candidates` / `mha_modules` /
> `all_packed` / `vision_head_hints`，下一轮可精确指名。
>
> **v15 路径无关化**：v14 硬编码 `vision_tower.vision_model.head.attention`，
> 在 transformers 5.20.2 的重组视觉塔下不存在，恢复会被跳过并继续报同一个
> mat1/mat2 错误。v15 起遍历 `named_modules()`：优先恢复视觉塔下名为
> `out_proj` 的打包层；改过名字/层级则退到 `all-packed-vision`（最多 8 个）；
> 只动视觉塔，不解包 LLM 4bit 权重；优先用
> `bitsandbytes.functional.dequantize_4bit` 还原真实权重，失败才用官方的
> 随机初始化 Linear。`model_load_info.vision_out_proj_detail` 回报
> `scan_mode` / `candidates` / `repaired[].dequantized`，扫描不到时给
> `vision_head_hints` 便于定位。
>
> **v14 官方 4bit 必备步骤（最关键，漏了必炸）**：所有 4bit JoyCaption 实现
> 在 `from_pretrained` 后都要把 SigLIP vision head 的量化层恢复成普通 Linear：
> ```python
> attention = model.vision_tower.vision_model.head.attention
> attention.out_proj = torch.nn.Linear(attention.embed_dim, attention.embed_dim,
>                                      device=device, dtype=torch.bfloat16)
> ```
> 官方注释："it is not dynamically quantizable"。`331776 = 1152×1152/4`
> 就是该层被打包成 uint8 的字节数，transformers 不会在 forward 里解包它，
> 于是 `(1x1152) @ (1x331776)` 报 mat1/mat2 形状错误——**与 device_map、
> dtype、processor 契约是否对齐无关**。v14 起 `model_load_info` 回报
> `vision_out_proj_restored` / `vision_out_proj_detail`，两条 4bit 路径都执行。
>
> **v13 预量化 NF4 官方契约**（`John6666/...-alpha-two-hf-llava-nf4`）：
> 与"FP16 + 在线 bnb 量化"是两套不同用法，混用会在 forward 报
> `mat1 and mat2 shapes cannot be multiplied (1x1152 and 1x331776)`
> （331776 = 打包 NF4 qweight 尺寸，即量化层未解包）。
> 官方 README 要求 `torch_dtype="bfloat16"`、`device_map=0`（全 GPU、禁止
> CPU offload）、**不传** `quantization_config`（config.json 自带），并且
> **绕开 AutoProcessor 的图像分支**：PIL LANCZOS 384×384 → /255 →
> normalize([0.5],[0.5]) → bfloat16，`tokenizer.encode` 后把
> `image_token_index` 重复 `image_seq_length` 次，手工 attention_mask，
> `generate(input_ids=..., pixel_values=..., attention_mask=..., use_cache=True,
> suppress_tokens=None)`。日志里 `LANCZOS ... Falling back to BICUBIC` 即说明
> 误走了 processor 图像分支。v13 起按 `_prequantized()` 分流，
> `model_load_info` 回报 `inference_mode` / `native_dtype` / `device_map`。
>
> **v12 JoyCaption 推理期契约**：主 repo 的 chat_template 是 Llama 3.1 风格，
> 内部对 `message['content']` 调 `.replace()`，传 OpenAI 多模态 content list
> 会抛 `UndefinedError: 'list object' has no attribute 'replace'`
> （加载成功、权重 743/743 之后才炸）。官方用法是纯字符串 content，
> 图片走 `processor(text=[prompt], images=[image], return_tensors='pt')`；
> 且**只把 `pixel_values` 转模型 dtype**，整包 `.to(device, float16)` 会把
> `input_ids` 转成 half 导致 embedding 报类型错。v12 起按官方形态调用并提供
> 模板形态自适应降级、dtype 分流、decode 逐级兜底；不要在文本里手写
> `<image>`（官方警告会出现重复 image token、输出质量下降）。
>
> **v10 预量化仓库的 processor 分离**：`John6666/...-alpha-two-hf-llava-nf4`
> 的 `ad32eb70...` 快照有 2 个权重分片 + `tokenizer.json` /
> `tokenizer_config.json` / `special_tokens_map.json`，但**没有
> `preprocessor_config.json` / `processor_config.json`**，所以权重能加载
> （743/743）、`AutoProcessor` 却报 "Can't load image processor for ..."。
> 主 repo `de9952a6...` 快照（8.9M、缺 4 个分片）恰好带全套 processor 配置。
> v10 起权重从 NF4 目录加载、processor 从主 repo 目录加载
> （`resolve_processor_source`，`model_load_info` 的 `processor_path` 可见），
> 不再要求两者同目录；预量化快照也不再显式传 `BitsAndBytesConfig`
> （其 `config.json` 已有 `quantization_config`，重复传会被忽略并警告），
> 只有 FP16 在线量化才传。
>
> **v9 按真实可用性选源**：真机上 `microsoft/Florence-2-large` 只有 8.2M
> 残片（快照里的 `model.safetensors` 仅 8MB），
> `fancyfeast/...-alpha-two-hf-llava` 只有 8.9M 且缺 4 个权重分片；
> 真正完整的是 `florence-community/Florence-2-large`（1.5G native）、
> `John6666/...-alpha-two-hf-llava-nf4`（5.6G 预量化 NF4）与
> `fancyfeast/...-beta-one-hf-llava`（16G）。
> v9 起 Florence worker 显式优先 native 转换版，JoyCaption worker 在主 repo
> 不完整时**自动改用同版本 NF4 快照**（`auto_alt` 字段可见）；
> beta-one 只在显式 `hf_repo` / `model_path` 覆盖时使用，不自动顶替
> alpha-two 的配置。`check_snapshots.py` 与 `install_check.py` 均按
> 64 MiB 权重体积下限 + 分片完整性判定，并打印「程序实际使用的权重源」。
> 另外 `resolve_offline_snapshot` 显式传 `cache_dir=hub_roots()[0]`，
> 规避 huggingface_hub 在导入期固化 HF_HUB_CACHE/HF_HOME 常量导致的
> 缓存根口径分裂（v8 真机 2 个 pytest 失败的根因）。
>
> **v8 收紧自动发现口径**：替代快照的关键词匹配由 ANY 改为 AND（并配
> `florence_config_matches()` 核 config.json），不再把
> `models--openai--clip-vit-large-patch14` 这类只共享 "large" 的无关 repo 当成
> Florence 候选；JoyCaption 也不再推荐 beta-one 权重给 alpha-two 配置。
> 只接纳 `usable`（配置齐全 + 权重分片齐全）的候选作为 `model_path` 建议。

### 缓存缺权重分片 ≠ 缺附带文件（v7 修自检假阳性）

v6 实测：JoyCaption 主 repo 快照只有 `model.safetensors.index.json`，四个
`model-0000X-of-00004.safetensors` 分片一个都没下，报
`IncompleteSnapshotError: 4 file(s) are missing (...)`；但
`check_snapshots.py` 只校验 config / preprocessor / tokenizer 三个配置文件，
打印 "✓ 关键文件齐全 / 全部关键文件齐全，可离线加载"——**假阳性**。

v7 起 `snapshot_weight_issues()` 以 index.json 的 `weight_map` 为准逐个核对分片，
缺任何一片就判 `usable=False`；自检脚本列出全部快照目录、缺失分片名与格式判定，
返回码非零。`resolve_offline_snapshot` 与 JoyCaption worker 在加载前也做同样检查，
并把"真缺权重分片"与"缺 LICENSE/README 附带文件"分开报：后者可绕过，前者必须
补下载或把 `model_path` 指向缓存里其它完整快照（脚本会自动扫出候选路径）。

## 仍需注意的环境风险

- `peft==0.12.0` 与 transformers 5.x 的组合未在本项目实测（JoyCaption 走
  `LlavaForConditionalGeneration` + `BitsAndBytesConfig`，不直接依赖 peft）；
  若 v5 报 peft 相关错误，把 peft 升到 ≥0.17 或单独放到 `cw-awq` 侧。
- `huggingface_hub==2.6.0` 的 Xet 缓存在离线模式下可能不完整；v4 已禁用 Xet，
  并改为本地 snapshot 加载。
- `autoawq` 会把 `WARN ...` / `INFO ENV: ...` 文本打印到 stdout，污染 worker 的
  JSONL 协议流。v4 起服务端把这类行降为 debug 的 `stdout-noise`，不影响协议。

## 版本状态（v23 / I4）

I4「条目详情闭环」未引入新的 conda 环境、模型或推理依赖：新增的
`generations` 状态机、异步适配器、资产画廊、双语帮助与预设编辑器全部运行于
服务端解释器，沿用既有 fastapi / httpx / sqlite 基线；异步生成只对接用户自行
配置的云端 Provider，不改 `vision_models` / `cw-awq` 任何包版本。
2 环境方案与上述启动方式在 v23 保持不变。

### 版本状态（v24 / I5）

I5 隔离实验同样未引入新 conda 环境、模型或推理依赖：新增的能力探测、三轴对照、
降级链、回归集与基准报告全部运行在服务端解释器，沿用既有 fastapi / httpx / sqlite
基线；`integrated_3b` 只是 `cw-awq` 的 `qwen25-vl-3b-awq` 作为对照轴，
不改 manifest 的 `conda_env_name`。2 环境方案与启动方式在 v24 保持不变。
真机单并发压测与 OOM 边界待用户回填，本文件不记录估算值为实测。

### 版本状态（v25 / 反馈轮补丁）

v25 未引入新 conda 环境、模型或推理依赖：四类来源清单与云端/本地 API 反推
全部运行在服务端解释器，沿用 fastapi / httpx / sqlite 基线；
`integrated` 来源直接复用既有 5 份 manifest 与双环境口径，
ollama / llama_cpp / cloud 来源只读 Provider 与能力缓存，不加载本地权重。
2 环境方案与启动方式在 v25 保持不变；外部来源的真机反推仍待用户环境就绪。

### 版本状态（v26 / 一键注册与一致性修正）

v26 未引入新 conda 环境、模型、推理依赖或 DB 迁移：
「应用于工作台」只读 `local_services` / `model_capabilities` / `providers` 表，
把已探测本地服务模型注册成 Provider，不加载权重、不触网、不启停进程；
两处一致性修正只在服务端请求构造层生效。
2 环境方案与启动方式保持不变，外部来源真机反推仍待用户环境就绪。

### 版本状态（v27 / 当前运行环境检测与视频扩容准备）

v27 未新增在用 conda 环境、模型或推理依赖：重新检测只读当前运行环境 PATH 与
本机回环；分段归并只走已有文本 LLM Provider；视频模型候选 manifest 不在 registry
扫描路径。新环境 `cw-video` 仅由 `scripts/create_video_env.sh` 按需创建，
**真机跑通并收到 pip list 前不登记为权威环境**；2 环境方案与启动方式不变。

### 版本状态（v28 / 模型列表排障、设置与草稿持久化）

v28 未新增 conda 环境、模型、推理依赖或 DB 迁移：服务端本机回环探测改标准库
urllib（不再要求服务端装 httpx），设置 `services.local_probe.custom_paths` 与
`ui.drafts` 都落在 `app_settings` 表，2 环境方案与启动方式保持不变。

（v29 仅修正 local_installs 的查找优先级，环境方案与包清单不变。）

（v30 仅修前端运行时与设置项，环境方案与包清单不变。）

（v31 仅降低出网依赖要求：httpx 变为可选、标准库 urllib 兜底；环境方案与包清单不变。）
（v32 仅修目录探测与绑定逻辑，环境方案与包清单仍不变。）
（v33 仅改前端来源接线与选项接口，环境方案与包清单仍不变。）
（v34 仅新增抽帧策略与 ORT EP，环境方案与视频模型部署口径仍不变。）
