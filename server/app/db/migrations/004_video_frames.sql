-- 004_video_frames：I2 / M2 视频反推 P0（WP5–WP7）。
-- 只加列 / 加表，不改 v19 图片链路任何既有列。

-- 每个 item 的抽帧清单（帧路径、时间戳、策略、参数），scheduler 据此把
-- frames 附到 worker request.inputs；进版本快照保证旧任务可复现。
ALTER TABLE items ADD COLUMN video_extract_json TEXT;

-- 长视频两段式分段与归并结果（WP7）
CREATE TABLE IF NOT EXISTS video_segments (
  id              TEXT PRIMARY KEY,
  item_id         TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  segment_no      INTEGER NOT NULL,
  start_s         REAL NOT NULL,
  end_s           REAL NOT NULL,
  frame_count     INTEGER NOT NULL DEFAULT 0,
  local_text      TEXT,
  merged_text     TEXT,
  status          TEXT NOT NULL DEFAULT 'pending',
  created_at      REAL NOT NULL,
  updated_at      REAL NOT NULL
);
