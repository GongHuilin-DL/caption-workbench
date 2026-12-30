# P0 性能基线（自动生成）
生成时间：2026-12-28 19:15:37

> 口径提示：tasks.duration_ms 为任务墙钟耗时（含加载与调度等待），回填 §5.1 热态目标时请结合 model_load_info 事件剔除加载时间。

| 模型 | 任务数 | 耗时中位(s) | 耗时均值(s) | 耗时最大(s) | 显存峰值(MB) |
|---|---|---|---|---|---|
| florence-2-large | 2 | 32.61 | 32.61 | 61.61 | 1819.0 |
| joycaption-alpha-two-nf4 | 2 | 99.79 | 99.79 | 118.73 | - |
| qwen25-vl-3b-awq | 3 | 94.58 | 99.52 | 150.69 | 3710.0 |
| qwen25-vl-3b-fp16 | 5 | 43.75 | 105.52 | 363.83 | 6679.0 |
| wd14-vit-tagger-v3 | 8 | 1.43 | 4.32 | 12.73 | - |

## 模型加载耗时（model_load_info 事件）

| 模型 | 次数 | load_seconds 中位(s) |
|---|---|---|
| florence-2-large | 5 | 39.93 |
| joycaption-alpha-two-nf4 | 7 | 127.94 |
| mock-batch | 5 | 0.50 |
| mock-crash | 6 | 0.30 |
| mock-fast | 5 | 0.50 |
| mock-oom | 5 | 0.50 |
| mock-stall | 5 | 0.30 |
| qwen25-vl-3b-awq | 4 | 74.26 |
| qwen25-vl-3b-fp16 | 5 | 23.87 |
| wd14-vit-tagger-v3 | 6 | 7.29 |