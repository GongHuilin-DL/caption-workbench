# 视频反推模型部署调查与扩容设计（v27）

> 硬件基线：i7-13620H / RTX 4070 **8GB** / 32GB DDR5 / Win11 + WSL Ubuntu；
> 现有 2 个 conda 环境（`vision_models` transformers 5.20.2、`cw-awq` transformers 4.51.3）；
> 策略：**本地模型优先 Ollama → llama.cpp → 都不支持才集成进项目**（onnx / transformers / AWQ / bnb）。
> 视频首版 P0 仍是「3B 多图帧」，本文只在既有功能上做扩容准备，**不改 5 份在用 manifest**。

## 1. 结论先行

1. **Ollama 没有原生视频输入**：`/api/chat`、`/api/generate` 的 `images` 只接受 base64 图像列表；
   官方 0.7.0 新引擎支持的是「视觉多模态模型」（Qwen2.5-VL、Gemma3、Llama4、Mistral Small 3.1），
   不是视频流。第三方适配器矩阵里 Ollama 当前适配器同样「图片沿用、音频/视频明确拒绝」。
   → **任何模型都不能靠 Ollama 吃视频文件**；Ollama 只能承担「抽帧后的多图消息」，
   这正是 v21/v27 已实现的 3B 多图帧路径。
2. **llama.cpp 也没有「视频文件」输入，但能吃多图帧**：libmtmd / `llama-server` 的
   `--mmproj` 提供多模态投影，官方 GGUF 仓给出 `llama-server -hf <repo>:Q4_K_M` 直下用法；
   `video_url` 只是部分 OpenAI 兼容服务的扩展，不是 llama.cpp/Ollama 协议。
   → llama.cpp 可以承担「多图帧消息」，但**必须有与主权重匹配的 mmproj**，
   且仍需外部 FFmpeg 抽帧（项目已有 `video_frames.py`）。
3. 因此「视频反推模型是否支持 Ollama/llama.cpp」的判定统一为三态：
   `native_video`（原生视频）→ **全部否**；`multi_image`（多图帧可用）→ 看是否有
   GGUF+mmproj 或 Ollama 视觉模型；`needs_integration`（必须集成）→ 走 transformers/onnx。
4. 8GB 卡上 **MiniCPM-V-2_6-int4 与 SkyCaptioner 官方全量流程都属集成路径**：
   前者官方依赖组是 transformers 4.40.0 / torch 2.1.2 / bnb 0.43.1（与两个现有环境都冲突，
   需要新 conda 环境）；后者官方 8.29B、31.83GB safetensors + vLLM 批量推理 + Qwen2.5-32B 字幕融合，
   单卡跑不动完整流程，但社区 GGUF 量化（Q4_K_M 4.7GB / IQ4_XS 4.3GB）给了 llama.cpp 降级路径。

## 2. 需求表逐模型判定

| 模型（需求表） | 参数/基座 | Ollama | llama.cpp | 8GB 结论 | 推荐部署 |
|---|---|---|---|---|---|
| **Qwen2.5-VL-3B 多图帧（P0）** | 3.75B | ✅ 多图（已装 `qwen2.5vl:3b`） | 需 GGUF+mmproj | ✅ 已跑通 | **已实现**：FFmpeg 抽帧 → 集成 3B / Ollama / llama.cpp / 云 API 多图消息 |
| **MiniCPM-V-2_6-int4（P0 候选）** | ~8B int4，官方 tag 含 video/multi-image | ❌ 无官方 Ollama 模型；`trust_remote_code` 自定义代码 Ollama 不加载 | ❌ 无官方 GGUF/mmproj | ⚠️ 权重约 7GB + KV/激活需 offload | **集成**：新环境 `cw-video` + transformers 4.40.0 + bnb 0.43.1，`trust_remote_code=True`，`model.chat(msgs=[帧列表+问题])` |
| **SkyCaptioner-V1（GGUF Q4）** | 8.29B（GGUF 头 7.62B），qwen2_5_vl | ❌ | ⚠️ 社区 GGUF 12 档，但**未核实随附可用 mmproj** | ⚠️ Q4_K_M 4.7GB + 8K KV≈0.5GB + runtime≈0.5GB 可塞进 8GB | **先 llama.cpp 降级尝试**：下载 GGUF + 找/转换 mmproj，用 `/props` 探测；失败则标 `unverified` 不伪装可用 |
| **Qwen2.5-VL-7B / Qwen3-VL（P1）** | 7B / 4B | `qwen2.5vl:7b` 已装（多图，非视频） | ✅ Qwen3-VL-4B 官方 GGUF 仓有 `llama-server -hf …:Q4_K_M`、llama-cpp-python 用法；需 mmproj | Qwen3-VL-4B Q4_K_M≈2.5GB + mmproj-Q8_0≈0.45GB 最舒服 | **优先 llama.cpp**：官方 GGUF + mmproj → `/props` 探测 → 注册 Provider（§4.3 一键注册）→ ② 出现 llama_cpp 来源 |
| **InternVL2 / 2.5-8B（P2）** | 8B | ❌ 无官方 Ollama 视觉仓 | ⚠️ 社区 GGUF 常有但 mmproj 口径不一 | ⚠️ 需 Q4 + offload | 维持 P2 隔离；先查 GGUF/mmproj，无则集成（写「为什么 Ollama/llama.cpp 不行」） |
| **JoyCaption 抽帧多图（P2）** | 8B NF4 | ❌ | ❌ 无 GGUF | ❌ 8GB 勉强 | 已由 v10–v19 的 NF4 契约覆盖，抽帧复用其多图消息即可，不单独扩容 |

**统一事实**：`video_url` 的 base64/Data URL 扩展属于部分 OpenAI 兼容服务，
不能推断 Ollama 原生或 llama.cpp 支持；客户端不做隐式转码、语音识别或抽帧，
所以本项目自己的 FFmpeg 抽帧层（`video_frames.py`）是所有视频路径的公共前置。

## 3. 新增环境与脚本（本轮交付）

| 文件 | 作用 |
|---|---|
| `scripts/create_video_env.sh` | 一键建 `cw-video`（python 3.10）conda 环境，装 MiniCPM int4 官方依赖组；`--skycaptioner` 追加 vLLM 组；支持 `--mirror` / `--torch-index` / `--dry-run`，**不碰已有两环境** |
| `scripts/download_video_models.py` | 视频模型下载清单：`--list` / `--model` / `--mirror` / `--dest` / `--dry-run`；镜像用 `endpoint=` 逐次传（不改 `HF_ENDPOINT` 进程常量），断点续传交给 `huggingface_hub` |
| `scripts/enable_video_model.sh` | 权重就绪后把候选 manifest 从 `models/video_candidates/` 复制进 `models/` 并提示重启；未启用时 registry 只看到原来的 5 个模型 |
| `models/video_candidates/*` | MiniCPM int4 / SkyCaptioner 的候选 manifest + worker 骨架（**不在 registry 扫描路径**，不占 ② 的来源计数） |

下载清单（`python scripts/download_video_models.py --list`）：

- `minicpm-v-2-6-int4`：`openbmb/MiniCPM-V-2_6-int4`（transformers 集成路径）
- `skycaptioner-v1`：`Skywork/SkyCaptioner-V1`（官方全量，31.83GB，8GB 卡不建议全下）
- `skycaptioner-v1-gguf`：`mradermacher/SkyCaptioner-V1-GGUF`，默认只取 `IQ4_XS`/`Q4_K_M` 档 + mmproj 检查
- `qwen3-vl-4b-gguf`：`Qwen/Qwen3-VL-4B-Instruct-GGUF` 或官方 Thinking-GGUF 仓（主权重 + mmproj，llama.cpp 首选）

脚本只登记规格与命令，**不预置任何 Key、不自动下载几 GB 权重**；
`--dry-run` 只打印 repo / endpoint / patterns，便于你先核对再执行。

## 4. 启用顺序（不影响现有功能）

1. `bash scripts/create_video_env.sh --dry-run` 看命令 → 去掉 `--dry-run` 建 `cw-video`；
2. `python scripts/download_video_models.py --list` → `--model minicpm-v-2-6-int4 --mirror hf-mirror-com --dry-run` → 实下；
3. `bash scripts/enable_video_model.sh minicpm-v-2-6-int4` → 重启 uvicorn，`/api/models` 出现第 6 个模型，
   ② 的 `integrated` 计数由 5 变 6（**这是启用后的预期变化，不是回归**）；
4. 视频面板 `GET /api/videos/model-options` 会因新 manifest 声明 `video_frames` 而多一个可选项；
   若候选 manifest 未声明（SkyCaptioner 走 llama.cpp 来源），它会继续出现在 `excluded` 里并写明原因；
5. 真机跑通后按 `docs/conda-env-packages.md` §6 把 `cw-video` 的 `pip list` 发我，
   我追加环境清单、manifest 环境映射与回归断言；**未实测前不写进权威清单**。

## 5. 待真机核实（不写成既成事实）

- SkyCaptioner GGUF 仓是否随附可用 `mmproj`；若无，`--props` 探测失败即标 `unverified`，
  走降级路径而不是伪造视觉能力；
- MiniCPM int4 在 4070 8GB 上 `model.chat` 多图帧的实际显存峰值与 offload 表现；
- Qwen3-VL-4B 官方 GGUF 主权重与 mmproj 的确切文件名/量化档；
- `cw-video` 的 torch/CUDA 组合与 WSL Ubuntu 驱动兼容（脚本默认 cu121 系官方测过组合，
  可 `--torch-index` 覆盖 cu124）；
- 官方 SkyCaptioner 流程的 Qwen2.5-32B-Instruct 字幕融合模型在 8GB 卡上不可行，
  只能用系统里已有的 `qwen2.5:7b` / 云 LLM 做轻量归并（v27 分段归并链路已支持）。

## 6. 与既有设计的衔接

- §4.3「应用于工作台」：llama.cpp/ollama 视频帧模型探测后一键注册 → ② 出现来源；
- §5.1 四类来源：新 GGUF 模型只增加 `llama_cpp` 来源条目，不动 `integrated` 的 5 份在用 manifest；
- WP15/WP16 隔离实验：新模型先 `isolated`，压测/回归集证明收益后再讨论设为默认；
- 决策 4：视频反推结果（含分段归并）自动关联回条目并进版本快照，扩容模型沿用同一套写入链路。

## 7. v28 抽帧策略实现核查（对应用户第 4 问）

三种策略一直是 ffmpeg 滤镜真实执行，非占位：`fixed_fps` 用 `fps=` 等间隔重采样；
`keyframes` 用 `select='eq(pict_type,I)'` 读码流 I 帧标记（不做像素比对）；
`scene_change` 用 `select='gt(scene,0.4)'` 按 ffmpeg `scene` 滤镜的相邻帧像素差异分数选帧。

v27 的两处缺陷在 v28 修正：`ffmpeg_probe._run` 丢弃 stderr，导致 `showinfo` 输出
完全没被利用；帧时间戳一律按 `1/fps` 均匀估算，对不规则的关键帧/场景变化是假时间。
现在三策略统一带 `showinfo`，从 `pts_time` 还原真实帧时间并回报 `ts_source`；
解析失败才退化为均匀估算且给 warning，选不出任何帧返回 `NO_FRAMES_EXTRACTED`
并给出换策略提示。`/api/videos/tools` 的 `strategy_info` 暴露原理，视频面板直接展示。

## v31 注记 · 与本地/云端 API 路线的关系

v31 已把「重新检测」接到真机模型目录（`/api/tags` + `/api/show` 或 `/v1/models` + `/props`），
并按「Capabilities 含 vision 且出现 Projector」判定视觉通道是否挂载。本清单里的
MiniCPM int4 / SkyCaptioner / Qwen3-VL-4B 等候选，凡已用 Ollama 或 llama.cpp
部署并挂了 mmproj 的，无需 `enable_video_model.sh` 与 `cw-video` 环境：
重新检测后会自动出现在工作台 ② 的 ollama / llama_cpp 来源里，直接走
FFmpeg 抽帧 → 多图消息 → 文本（长视频分段再经文本 LLM 归并）。
只有需要 transformers/onnx/vLLM 原生视频输入的模型才走本清单的集成路径。
（v34 仅新增抽帧策略与 ORT EP，环境方案与视频模型部署口径仍不变。）
