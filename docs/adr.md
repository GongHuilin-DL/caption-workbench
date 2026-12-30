# 架构决策记录（P0 整合版）

| # | 决策 | 状态 |
|---|---|---|
| ADR-1 | 设置存 DB（app_settings key='app' JSON）而非独立 json 文件 | 采纳 |
| ADR-2 | SSE v0 = 轮询 events 表（0.5s）+ since_id/Last-Event-ID 续传，心跳为 heartbeat 事件 | 采纳 |
| ADR-3 | 默认端口 8321，绑定 127.0.0.1；CORS 先只放行 localhost:5173 | 采纳 |
| ADR-4 | 输出结构统一为 outputs.items[]（协议文本的单条 outputs 由本工程实现为 1 元素数组） | 采纳 |
| ADR-5 | OOM 阶梯连续减半至 1（W6 收敛为一次降批 + 逐项） | 暂定 |
| ADR-6 | mock 注册表代码内置，真模型由 models/<id>/manifest.yaml 驱动 | 采纳 |
| ADR-7 | 置顶实现 = priority 顶到队列 MAX+1，不抢占运行中 | 采纳 |
| ADR-8 | 立即暂停中断项记 cancelled + PAUSED_BY_USER，恢复不自动重跑 | 采纳 |
| ADR-9 | JoyCaption 走主仓在线 NF4 量化（磁盘 16GB 换零 token 依赖），兼容离线预量化目录 | 采纳 |
| ADR-10 | SchemaForm 仅支持一层平铺参数；按后端二次裁剪由 params_matrix 在 P1 收敛 | 采纳 |
| ADR-11 | 上传即 hash 去重入 objects/；引用计数权威来源 = images 行数 | 采纳 |
| ADR-12 | 删除为硬删除；清空队列只清 pending；删文件需显式勾选且引用计数为 0 | 采纳 |
| ADR-13 | 白名单默认根 = data/，扩展存 paths.allowed_source_dirs | 采纳 |
| ADR-14 | 恢复：running → failed(INTERRUPTED)，同任务 pending 项保留，不做断点续跑 | 采纳 |
| ADR-15 | Playwright 冒烟为 UI 级，不依赖模型权重 | 采纳 |
| ADR-16 | 参数三层合并：manifest 默认 ← 模型级 config ← 任务参数；生效快照含 system prompt | 采纳 |
| ADR-17 | migrations.py 改名 runner.py，避免与 migrations/ 目录同名歧义 | 采纳 |

## 本轮整合额外修复（相对最后一批交付）

见 README.md「本次整合修复清单」。
