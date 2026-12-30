# P0 性能基线（v1.1 §5.1 回填）

**口径**：热态（模型已加载，不含加载时间）；Qwen/Florence/JoyCaption batch=1；
WD14 记 batch=8；输入 512×512 JPEG；每模型连续 ≥20 张取中位。

| 指标 | WD14（目标 <1s） | Florence-2（<5s） | Qwen2.5-VL-3B-AWQ（<15s） | JoyCaption NF4（<60s） |
|---|---|---|---|---|
| 冷加载 (s) | 待回填 | 待回填 | 待回填 | 待回填 |
| 热态单图中位 (s) | 待回填 | 待回填 | 待回填 | 待回填 |
| 显存峰值 (MB) | 待回填（≤8192） | 待回填 | 待回填 | 待回填 |
| provider / device | 待回填 | 待回填 | 待回填 | 待回填 |

> 实测：跑完后执行 `python scripts/baseline_report.py`，把
> `docs/baseline-report.generated.md` 数据粘贴进上表并注明测量日期与驱动版本。
> 注意自动汇总的是任务墙钟耗时（含加载），回填热态值需配合 `model_load_info` 事件剔除。
