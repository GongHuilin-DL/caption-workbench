# v24 · I5 隔离实验基准报告（草稿）

> **状态：draft**。本轮用户真机环境仍在准备，未做单并发压测、8GB OOM 边界实测、
> 100 条回归输出或质量评分；报告中不含真机结论。API `POST /api/isolation/report`
> 会按当前 DB 记录生成同源报告并落 `benchmark_reports` 表，状态同为 `draft`。

## 1. WP14 能力探测与三级验收

- 已登记能力缓存：5 条，对应 design-v2 §0.2 用户已装资产，
  `probe_source=declared`（声明，不是真机探测结果）。
- 三级验收 `single_image → multi_image → short_video` 严格递进，前一级不过不进下一级；
  未注入结果时记「未执行」，不伪装通过；所有记录 `simulated=1`。
- **能力过滤**：`qwen2.5vl:3b` / `qwen2.5vl:7b` 进视觉列表；
  `qwen2.5:7b` / `llama3.1:8b` / `qwen2.5-1.5b-instruct-q4_k_m.gguf` 只进文本列表，
  3 条都带排除原因。1.5B GGUF 目录无 mmproj，明确不能做视觉反推。
- 短视频走 3B 多图帧（FFmpeg 抽帧 8 帧 / 1 FPS / `max_pixels=401408` /
  `max_new_tokens=512` → 多图消息 → 文本 LLM 归并）；Ollama 视觉不提供原生视频输入，
  验收结果与说明里都显式标注这一点。
- 请求层参数序列化：Ollama `num_predict`、llama.cpp `max_tokens`、
  集成本地 `max_new_tokens`；`-c` / `-ngl` / `--mmproj` 等启动层字段从请求体移除并给
  warning（需 Win 侧重启生效）。

## 2. WP15 三轴对照与降级

- 三轴：显存 / 延迟 / 质量；候选 `local_3b`（Ollama 3B）、`local_7b`（Ollama 7B）、
  `integrated_3b`（`qwen25-vl-3b-awq` / `cw-awq`，仅作对照，不混进服务列表）。
- 单并发强制：`concurrency != 1` 直接拒绝（`SINGLE_CONCURRENCY_REQUIRED`），
  8GB 下 7B 与集成 3B 都按单并发对照。
- 8GB OOM 边界沿用 WP5 的 1/4/8/16 帧估算阶梯（预算 8192 MB × 0.80），
  `estimated=true` / `measured=false`；真机边界待用户压测回填。
- 降级链 **7B → 3B → 集成 AWQ**，链尾不再降级并给结构化终态；事件写
  `degradation_events`，`simulated=1`。
- 建议（§7.2）：`keep_alive=0` 用完即卸；Ollama `num_gpu=99`、8GB 下 7B 建议降层或改 3B，
  llama.cpp 对应 `-ngl`（启动层，需 Win 侧重启）；torch worker 与 Ollama 视觉模型 /
  ComfyUI 默认不同时常驻，沿用 v19 GPU 锁；CPU offload 只解决能否启动，
  与高帧数/高分辨率/多并发互斥。

## 3. WP16 回归集与隔离评估

- 三组回归集规格（§6.3）：图片 100–200 张（动漫/真人/文字/复杂空间关系/高分辨率）、
  视频 10–20 个 5–60s（静态镜头/快速运动/转场/多主体）、Provider 协议样本 8 个
  （无图/单图/多图/视频/流式/错误认证/限流/超时）。
- 只登记规格与协议样本槽位，**图片/视频集不生成假样本**，`imported_samples=0`；
  回归结果未提供的用例记「未执行」，`passed` 不虚增。
- §1.5 决策门槛 16 条：模型 revision 或本地路径、环境锁定文件、预处理参数、
  manifest 版本、100 条回归输出、GGUF 的 llama.cpp commit / 主权重 / mmproj / 启动参数、
  离线加载、单图冷启动、连续 20 次无显存增长、异常图片不崩溃、最大像素边界、
  batch=1/2 显存峰值、输出可解析。
- 当前 **0/16 满足**；附加条件「Ollama/llama.cpp 明确不支持」与
  「回归集证明质量收益」均不成立，决策 **maintain_isolation**。
- 5 个隔离候选全部 `isolated`：SkyCaptioner-V1（8.29B，官方需 32B 融合 + vLLM）、
  `mradermacher/SkyCaptioner-V1-GGUF`（12 档量化，mmproj 未核实）、InternVL2.5-8B
  （trust_remote_code、旧依赖）、MiniCPM-V-2_6-int4（约 7GB，依赖明显旧于现有环境）、
  Qwen3-VL-4B 官方 GGUF + mmproj（组合明确但仍属 P1 隔离实验）。
- 提升默认只在门槛全满足且两个附加条件同时成立时允许；否则写回拒绝原因，
  新 conda 环境仍不创建（§7.2）。

## 4. 未做的真机项（不得包装成已完成）

1. 单并发压测、连续 20 次无显存增长、batch=1/2 显存峰值；
2. 1/4/8/16 帧阶梯的真实 OOM 边界；
3. 100–200 张图片与 10–20 个视频样本导入及 100 条回归输出；
4. 质量评分与「回归集证明质量收益」证据；
5. SkyCaptioner / InternVL / MiniCPM 的隔离评估实测。

## 5. 决策口径

只有 §1.5 全部门槛满足，且 Ollama/llama.cpp 明确不支持、回归集证明质量收益时，
才把候选提升进集成分支；否则维持隔离实验状态，不新增 conda 环境、
不改 5 份 manifest、不改模型 worker。真机压测与回归输出回填后，
报告状态才可从 `draft` 升为 `measured` / `accepted`。
