# 仓库骨架与 Worker 协议规范 v1.0（P0 整合版要点）

## 1. Monorepo 结构

```
caption-workbench/
├─ server/    FastAPI 主服务【禁止 import torch/transformers/onnxruntime】
│  ├─ app/{core,db,api,scheduler,workers,services,models,schemas}
│  ├─ tests/
│  └─ pyproject.toml  (ruff + pytest + import-linter 契约)
├─ web/       Vue 3 + Vite + Pinia + Naive UI
├─ models/    模型包（一个形态 = 一个 model_id = 一个 conda env）
├─ data/      运行期数据（gitignore）：db/objects/thumbs/outputs/logs
├─ docs/      需求、协议、决策记录、基线
└─ scripts/   env bootstrap / 下载 / 自检 / 基线汇总
```

`model_id` 为 kebab-case：`wd14-vit-tagger-v3`、`florence-2-large`、`qwen25-vl-3b-awq`、
`qwen25-vl-3b-fp16`、`joycaption-alpha-two-nf4`。

## 2. 环境解析

Manifest 声明 `conda_env_name`；主服务解析
`python_executable = <conda_base>/envs/<env>/python(.exe)` 绝对路径直接 spawn，
禁用 `conda activate`、禁用 shell 拼接。`env.lock/` 文件 hash 记入
`prompt_versions.env_lock_hash`，支撑版本漂移验收。

## 3. Worker 协议 v1（JSONL over stdio）

帧规则：每行一个完整 JSON 对象，UTF-8；信封
`{"v":1,"type":"...","id":"<correlation|null>","ts":<float>,"payload":{...}}`；
主版本号不同即不兼容，拒绝握手。

| 方向 | type | payload 要点 |
|---|---|---|
| 主→Worker | hello | protocol_version, model_id, model_version, adapter_version |
| | load | params_snapshot(含 system prompt), backend, device_prefs, max_vram_mb, offload_cfg |
| | infer | request_id, inputs[{path}|{frames}], params, seed |
| | cancel | request_id（协作式，ack 后安全点停止） |
| | unload / ping / shutdown | — |
| Worker→主 | hello_ack | protocol_version, model_id/version, adapter_version, capabilities, schemas_hash |
| | ready | actual_vram_mb, load_seconds |
| | progress | request_id, stage, percent |
| | result | request_id, outputs, vram_peak_mb, timings |
| | error | request_id\|null, code ∈ OOM/LOAD_FAILED/INVALID_INPUT/TIMEOUT/CANCELLED/INTERNAL, message, detail |
| | heartbeat | 每 5s，uptime_s + vram_mb；主服务 30s 静默判死 |
| | log / bye | level+message / exit_reason |

语义：request_id 全局唯一；无 request_id 的 error 视作载入期错误并立即解除
ready/hello_ack 等待（A2）；流内有序；退出码 0=正常卸载、1=错误退出，被 kill 由主服务按崩溃处理；
`error.code=OOM` 由 Worker 映射 `torch.cuda.OutOfMemoryError`，主服务据此走降批/降帧阶梯。

**输出结构**：`result.outputs` 统一为 `{"items": [...]}` 批量数组（与
`output.schema.json` 一致），单图也是 1 元素数组；每项含 `text_raw`，可选
`caption_en / text_zh / negative / rating / tags[]`。

## 4. Manifest 模板要点

`id / display_name / version / category / hf_repo / tasks / max_batch /
backends{preferred,fallback,params_matrix} / env{conda_env_name,worker_entry,lock_files,adapter_version} /
resources{vram_estimate_mb,offload_supported,load_timeout_s,infer_timeout_s} /
defaults{params,decode,system_prompt,keep_alive_s} / security{working_dir,trust_required}`。

## 5. JSON Schema 约定

三份 Schema：params / decode / output。`x-ui` 扩展：`widget / group / order / unit /
help / visible_when / backend_scope`。Schema 变更须递增模型包 `version`；
前端按 `(model_id, version, backend)` 三元组缓存渲染。

## 6. 质量门禁

- import-linter：`server.app.*` 禁止导入 `torch|transformers|onnxruntime|llama_cpp|bitsandbytes`。
- ruff（server）、ESLint+Prettier（web）；pytest markers：unit/integration/e2e。
- Git：`main` 受保护 + `feature/*`；conventional commits。
- 配置版本：`app_settings` 携带 `schema_version`，启动时执行迁移链。
