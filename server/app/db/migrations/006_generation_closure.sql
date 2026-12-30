-- 006：I4 / M4 条目详情闭环（WP11–WP13、WP17、WP20、WP22）。
-- 只加列 / 加表，不破坏 v22 既有链路。

-- WP11/WP12：异步任务状态机与 24h 结果链接
ALTER TABLE generations ADD COLUMN remote_task_id TEXT;
ALTER TABLE generations ADD COLUMN poll_interval_s REAL NOT NULL DEFAULT 15;
ALTER TABLE generations ADD COLUMN last_poll_at REAL;
ALTER TABLE generations ADD COLUMN poll_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE generations ADD COLUMN source_version_id TEXT;
ALTER TABLE generations ADD COLUMN output_text TEXT;
ALTER TABLE generations ADD COLUMN result_payload_json TEXT;

CREATE INDEX IF NOT EXISTS idx_gen_remote_task ON generations(remote_task_id);
CREATE INDEX IF NOT EXISTS idx_gen_item ON generations(item_id);

-- WP13：资产引用计数与预览信息
ALTER TABLE assets ADD COLUMN ref_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE assets ADD COLUMN thumb_path TEXT;
ALTER TABLE assets ADD COLUMN width INTEGER;
ALTER TABLE assets ADD COLUMN height INTEGER;
ALTER TABLE assets ADD COLUMN duration_s REAL;
ALTER TABLE assets ADD COLUMN origin_generation_id TEXT;

-- WP13：生成物写回版本快照
ALTER TABLE prompt_versions ADD COLUMN generation_id TEXT;
ALTER TABLE prompt_versions ADD COLUMN assets_json TEXT;

-- WP22：预设快照可还原（另存 → 编辑 → 应用 → 快照还原）
CREATE TABLE IF NOT EXISTS param_preset_versions (
  id          TEXT PRIMARY KEY,
  preset_id   TEXT NOT NULL,
  version     INTEGER NOT NULL,
  snapshot_json TEXT NOT NULL,
  reason      TEXT,
  created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_preset_versions ON param_preset_versions(preset_id, version);
