CREATE TABLE queues (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL UNIQUE,
  priority    INTEGER NOT NULL DEFAULT 0,
  state       TEXT NOT NULL DEFAULT 'active',
  sort_order  INTEGER NOT NULL DEFAULT 0,
  created_at  REAL NOT NULL,
  updated_at  REAL NOT NULL
);

CREATE TABLE tasks (
  id                    TEXT PRIMARY KEY,
  queue_id              TEXT NOT NULL REFERENCES queues(id),
  model_id              TEXT NOT NULL,
  model_package_version TEXT,
  kind                  TEXT NOT NULL,
  status                TEXT NOT NULL DEFAULT 'pending',
  priority              INTEGER NOT NULL DEFAULT 0,
  batch_no              INTEGER NOT NULL DEFAULT 1,
  backend               TEXT,
  seed                  INTEGER,
  user_params_json      TEXT,
  default_params_json   TEXT,
  effective_params_json TEXT NOT NULL,
  video_extract_json    TEXT,
  error_code            TEXT,
  error_detail          TEXT,
  vram_peak_mb          REAL,
  started_at            REAL,
  finished_at           REAL,
  duration_ms           INTEGER,
  rerun_of_task_id      TEXT REFERENCES tasks(id),
  created_at            REAL NOT NULL,
  updated_at            REAL NOT NULL
);

CREATE TABLE items (
  id                 TEXT PRIMARY KEY,
  task_id            TEXT NOT NULL REFERENCES tasks(id),
  idx                INTEGER NOT NULL,
  kind               TEXT NOT NULL,
  status             TEXT NOT NULL DEFAULT 'pending',
  current_version_id TEXT,
  error_code         TEXT,
  error_detail       TEXT,
  vram_peak_mb       REAL,
  started_at         REAL,
  finished_at        REAL,
  duration_ms        INTEGER,
  retry_of_item_id   TEXT REFERENCES items(id),
  created_at         REAL NOT NULL,
  updated_at         REAL NOT NULL
);

CREATE TABLE images (
  id               TEXT PRIMARY KEY,
  item_id          TEXT NOT NULL REFERENCES items(id),
  object_hash      TEXT NOT NULL,
  thumb_path       TEXT,
  first_frame_path TEXT,
  width            INTEGER,
  height           INTEGER,
  size_bytes       INTEGER,
  mime             TEXT,
  ref_count        INTEGER NOT NULL DEFAULT 1,
  created_at       REAL NOT NULL
);

CREATE TABLE prompt_versions (
  id                TEXT PRIMARY KEY,
  item_id           TEXT NOT NULL REFERENCES items(id),
  parent_version_id TEXT REFERENCES prompt_versions(id),
  version_no        INTEGER NOT NULL,
  origin            TEXT NOT NULL,
  model_id          TEXT,
  backend           TEXT,
  conda_env         TEXT,
  env_lock_hash     TEXT,
  params_json       TEXT,
  seed              INTEGER,
  text_en           TEXT,
  text_zh           TEXT,
  negative          TEXT,
  tags_json         TEXT,
  raw               TEXT,
  vram_peak_mb      REAL,
  duration_ms       INTEGER,
  is_current        INTEGER NOT NULL DEFAULT 0,
  created_at        REAL NOT NULL
);

CREATE TABLE translations (
  id          TEXT PRIMARY KEY,
  item_id     TEXT REFERENCES items(id),
  version_id  TEXT REFERENCES prompt_versions(id),
  provider    TEXT NOT NULL,
  src_lang    TEXT,
  dst_lang    TEXT,
  input_text  TEXT,
  output_text TEXT,
  status      TEXT,
  error       TEXT,
  latency_ms  INTEGER,
  created_at  REAL NOT NULL
);

CREATE TABLE llm_runs (
  id          TEXT PRIMARY KEY,
  item_id     TEXT REFERENCES items(id),
  version_id  TEXT REFERENCES prompt_versions(id),
  backend     TEXT,
  model       TEXT,
  base_url    TEXT,
  mode        TEXT,
  input_text  TEXT,
  output_text TEXT,
  params_json TEXT,
  status      TEXT,
  error       TEXT,
  latency_ms  INTEGER,
  created_at  REAL NOT NULL
);

CREATE TABLE model_configs (
  model_id            TEXT PRIMARY KEY,
  manifest_version    TEXT NOT NULL,
  enabled             INTEGER NOT NULL DEFAULT 1,
  user_params_json    TEXT,
  default_params_json TEXT,
  backend             TEXT,
  keep_alive_s        INTEGER,
  state               TEXT NOT NULL DEFAULT 'unloaded',
  last_error          TEXT,
  updated_at          REAL NOT NULL
);

CREATE TABLE app_settings (
  key        TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at REAL NOT NULL
);

CREATE TABLE themes (
  id         TEXT PRIMARY KEY,
  name       TEXT NOT NULL UNIQUE,
  css_json   TEXT NOT NULL,
  builtin    INTEGER NOT NULL DEFAULT 0,
  updated_at REAL NOT NULL
);

CREATE TABLE provider_configs (
  id                  TEXT PRIMARY KEY,
  kind                TEXT NOT NULL,
  provider            TEXT NOT NULL,
  display_name        TEXT,
  config_json         TEXT NOT NULL,
  proxy_override_json TEXT,
  enabled             INTEGER NOT NULL DEFAULT 1,
  created_at          REAL NOT NULL,
  updated_at          REAL NOT NULL
);

CREATE TABLE events (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  topic      TEXT NOT NULL,
  entity_id  TEXT,
  type       TEXT NOT NULL,
  data_json  TEXT,
  created_at REAL NOT NULL
);

CREATE INDEX idx_tasks_queue_status ON tasks(queue_id, status, priority);
CREATE INDEX idx_items_task ON items(task_id, idx);
CREATE INDEX idx_versions_item ON prompt_versions(item_id, version_no);
CREATE INDEX idx_events_topic ON events(topic, id);
