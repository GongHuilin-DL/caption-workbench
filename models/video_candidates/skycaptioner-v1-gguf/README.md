# SkyCaptioner-V1（GGUF）候选登记 — 不提供 conda worker

**为什么这里没有 manifest.yaml / worker.py**：按「本地模型优先 Ollama → llama.cpp →
都不支持才集成」的总策略，SkyCaptioner 在 RTX 4070 8GB 上的可行路径是
**llama.cpp + 社区 GGUF**（Q4_K_M 4.7GB / IQ4_XS 4.3GB + 8K KV≈0.5GB），
而不是 transformers 集成。官方完整流程（8.29B 全量 31.83GB + vLLM +
Qwen2.5-32B-Instruct 字幕融合）单卡跑不动，故只登记下载规格，不注册 integrated 来源。

启用步骤（权重本地都没有，请先下载）：

```bash
python scripts/download_video_models.py --model skycaptioner-v1-gguf --mirror hf-mirror-com --dry-run
python scripts/download_video_models.py --model skycaptioner-v1-gguf --mirror hf-mirror-com
# 必须确认 mmproj：脚本会在下载后打印「找到 N 个投影文件」或明确警告
# 用 llama-server 起服务：
llama-server -m <q4_k_m.gguf> --mmproj <mmproj.gguf> --host 127.0.0.1 --port 8080 -c 8192 -ngl 99
```

之后在 `/services` 点「重新检测」→ 用 `/api/show`、`/props` 做能力探测 →
「应用于工作台」一键注册 → ② 的 `llama_cpp` 来源出现该模型 →
视频反推走 FFmpeg 抽帧 + 多图消息（与 3B 多图帧 P0 共用链路）。

**待核实**：GGUF 仓是否随附可用 mmproj；若 `/props` 探测不到多模态投影，
该模型只能作为纯文本 LLM 使用，绝不伪装成视觉来源。
真机跑通后把 `cw-video` / llama.cpp 构建与 `pip list`（若有）发回，
按 `docs/conda-env-packages.md` §6 登记。

详见 `docs/video-model-deployment.md` §2、§5。
