# 功能/非功能需求与实施计划（v1.1 整合要点）

> 本文件为工程内随包交付的需求摘要；完整原文以项目基线文档/对话交付稿为准。

## 功能需求（§4 要点）

- **模型管理**：内置 P0/P1 模型清单，P2 可配置启用；双轨接入（manifest + 三 schema +
  worker.py/adapter.py）；卸载语义 = 终止 Worker 进程；空闲超时卸载、keep_alive 可配；
  按任务模型以 conda env 内 python 绝对路径 spawn（不依赖 activate），LRU 常驻；
  Manifest 声明 vram_estimate_mb / offload_supported；六态状态机 UI 可见。
- **参数与解码**：JSON Schema 驱动动态表单，按当前后端二次裁剪（params_matrix）；
  保存用户/默认/生效三份参数（含 system prompt）；batch 默认 WD14=8、其余强制 1
  （manifest max_batch 硬约束），OOM 自动降批并记录。
- **任务与队列**：全局串行 + 多逻辑队列；两档暂停/恢复/停止/清空/优先级/拖拽排序；
  任务 7 态、单项 6 态；提交/取消/暂停/重试失败项/重跑/置顶插队/删除/排序/过滤/分页；
  视频任务额外字段：帧数、采样 FPS、分辨率、抽帧策略。
- **持久化与文件**：12 张表；每项保存生成文本、原文件、缩略图/首帧、hash、模型形态、
  conda env、参数、seed、耗时、GPU 信息、显存峰值、错误堆栈、批次与重跑来源；
  文件三模式（复制默认/硬链接/符号链接）+ hash 去重 + 引用计数保护；
  导出 JSON/CSV/Markdown。
- **翻译 / LLM / 模板 / 代理 / 主题 / 集成**：Provider 插件化、缓存限流回退；
  本地 LLM 优先（llama.cpp server → Ollama/LM Studio/vLLM）、云端 OpenAI 兼容可选；
  全局 GPU 锁串行；模板引擎 + 版本 diff；代理 HTTP/HTTPS/SOCKS5 全云 API 覆盖；
  内置主题 CSS variables；本机 HTTP API 默认 127.0.0.1 + 可选 API Key；
  ComfyUI 节点包（阻塞式 /api/comfyui/run 优先）。

## 非功能需求（§5 要点）

- 性能：WD14 <1s / Florence-2 <5s / Qwen-AWQ <15s / JoyCaption NF4 <60s（热态）；
  加载时间单独度量入库；Worker 心跳 5s、30s 静默判死；默认采样 FPS ≤1、分辨率 ≤512p。
- 可靠性：启动时 running → failed(INTERRUPTED)、pending 保留；OOM 重试阶梯
  （图像：降批 → 逐项单图；视频：帧数减半 → 分辨率降档 → 逐段失败）；SQLite WAL、事务提交。
- 可用性：动态表单、空状态引导、错误 Toast + 堆栈、删除确认列出影响范围；
  快捷键 Ctrl+Enter/P/K（P1）；长任务顶部状态条。
- 安全性：默认仅本机 + 可选 API Key；密钥加密存储、日志脱敏；用户脚本信任模式、
  working_dir 限制、禁止 shell 拼接、路径白名单。
- 兼容性：Windows 11 原生为主，WSL2 Ubuntu 为 bnb/NF4 备选；ffmpeg 安装向导检测。

## 架构（§6）

Vue 3 前端 → FastAPI 主服务（调度/持久化/API）→ SQLite(WAL) + 文件存储 +
全局串行调度器 + GPU 锁 + Worker 管理器（JSONL over stdio）；
主服务不导入推理依赖；hello 握手校验 model_id/version/adapter_version/protocol。
后端顺序：VLM = llama.cpp → torch CUDA；Tagger = ONNX Runtime GPU → torch CUDA
（Ollama 自 P1 起进入顺序）。前端 Vue 3 + Vite + Pinia + Naive UI，12 路由。

## 风险对策（§7 摘要）

8GB OOM → 量化优先/batch=1/分级重试/CPU offload；conda 冲突 → Worker 子进程隔离；
gated NF4 → 本工程改走主仓在线 NF4 量化（零 token 依赖）；SkyCaptioner mmproj →
P1 前置验证 + 降级路径；翻译/云 API 不稳定 → Provider 插件化 + 代理 + 连通性测试；
本地 LLM 争显存 → 全局 GPU 锁；用户脚本安全 → 信任模式 + 目录白名单；
版本漂移 → 参数快照 + env.lock hash；误删 → 软删除 + 引用计数。

## 里程碑与验收（§8/§9）

P0 核心骨架（6 周）→ P1 全模型与任务管理（5 周）→ P2 翻译/LLM/代理/集成 →
P3 体验与扩展。P0 验收 AC-01~21：模型覆盖、参数与复现、队列语义、视频帧数/分辨率受控、
翻译与 LLM 代理下可用、代理全路径、ComfyUI 节点与本机 API、删除默认不删文件。

## 附录 A：模型清单（v1.1）

- 图像 P0：WD14 wd-vit-tagger-v3（ONNX）、Florence-2-large、Qwen2-VL-2B-Instruct、
  Qwen2.5-VL-3B-Instruct（AWQ 默认 + 全量）、JoyCaption Alpha Two NF4
- 图像 P1：JoyCaption Beta One NF4 / Alpha Two FP16 / BLIP / CLIP Interrogator
- 视频 P0：MiniCPM-V-2.6 Int4、Qwen2.5-VL-3B 多图帧；视频 P1：SkyCaptioner GGUF Q4 等
- 已剔除：Penguin-VL-2B、WeMM-Video-2B（不存在）

## 附录 B：修订记录（B2 v1.1 摘要）

视频 P0 收敛为 MiniCPM-V-2.6 Int4 + Qwen2.5-VL-3B 多图帧；JoyCaption 定位为
英文直出 + 翻译/LLM 中文化；Ollama 移 P1；batch 默认 WD14=8 其余 1；
Qwen2.5-VL-3B 双形态 AWQ 默认；SkyCaptioner 为 7B 基座且需自备 mmproj；
JoyCaption 主仓 fancyfeast；前端栈 Vue 3 + Vite + Pinia + Naive UI。
