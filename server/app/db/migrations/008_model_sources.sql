-- 008：工作台 ② 四类来源接入（design-v2 §5.1 / §5.4）。
-- 不改 5 份 manifest、不改 conda worker、不动 v19 任务调度器：
-- 云端 / 本地模型服务 API 的图像与视频反推走独立记录表，结果复用
-- generations + asset_gallery.attach_generation_to_version 写回版本快照。

CREATE TABLE IF NOT EXISTS vision_runs (
  id                      TEXT PRIMARY KEY,
  generation_id           TEXT,
  source_id               TEXT NOT NULL,       -- integrated:<id>|ollama:<name>|llama_cpp:<name>|cloud:<pid>
  source_kind             TEXT NOT NULL,       -- integrated|ollama|llama_cpp|cloud
  provider_id             TEXT,
  model_id                TEXT NOT NULL,
  mode                    TEXT NOT NULL,       -- single_image|multi_image|video_frames
  item_id                 TEXT,
  image_count             INTEGER NOT NULL DEFAULT 0,
  capabilities_snapshot_json TEXT NOT NULL DEFAULT '{}',
  param_schema_version    TEXT NOT NULL DEFAULT 'v25.1',
  params_json             TEXT NOT NULL DEFAULT '{}',
  extensions_json         TEXT NOT NULL DEFAULT '{}',
  request_url_redacted    TEXT,
  text                    TEXT,
  status                  TEXT NOT NULL,       -- succeeded|failed|degraded
  error_code              TEXT,
  warnings_json           TEXT NOT NULL DEFAULT '{}',
  latency_ms              REAL,
  simulated               INTEGER NOT NULL DEFAULT 0,
  created_at              REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_vision_runs_source ON vision_runs(source_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_vision_runs_item ON vision_runs(item_id, created_at DESC);
