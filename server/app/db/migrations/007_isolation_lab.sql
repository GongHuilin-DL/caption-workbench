-- 007：I5 / M5 隔离实验（WP14–WP16）。
-- 全部为新建表；不修改 5 份 manifest、不改模型 worker、不新增 conda 环境。
-- 真机数据未回填前，所有记录都必须带 simulated / measured 标记，
-- 契约测试与 API 不得把桩数据/估算值称作实测。

-- WP14：能力探测缓存（Ollama /api/show、llama.cpp /props、集成本地 manifest）
CREATE TABLE IF NOT EXISTS model_capabilities (
  id                 TEXT PRIMARY KEY,
  service_kind       TEXT NOT NULL,       -- ollama|llama_cpp|integrated
  model_name         TEXT NOT NULL,
  vision_image       INTEGER NOT NULL DEFAULT 0,
  vision_video       INTEGER NOT NULL DEFAULT 0,
  pure_text          INTEGER NOT NULL DEFAULT 1,
  multi_image        INTEGER NOT NULL DEFAULT 0,
  params_json        TEXT NOT NULL DEFAULT '{}',
  probe_source       TEXT,               -- /api/show|/props|manifest|declared
  probed_at          REAL,
  note               TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_cap_name ON model_capabilities(service_kind, model_name);

-- WP14：单图 → 多图 → 短视频三级验收
CREATE TABLE IF NOT EXISTS capability_checks (
  id           TEXT PRIMARY KEY,
  model_name   TEXT NOT NULL,
  level        TEXT NOT NULL,           -- single_image|multi_image|short_video
  ok           INTEGER NOT NULL DEFAULT 0,
  detail       TEXT,
  latency_ms   REAL,
  simulated    INTEGER NOT NULL DEFAULT 1,
  created_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_checks_model ON capability_checks(model_name, level);

-- WP15：显存 / 延迟 / 质量三轴对照记录
CREATE TABLE IF NOT EXISTS benchmark_runs (
  id             TEXT PRIMARY KEY,
  run_id         TEXT NOT NULL,
  candidate      TEXT NOT NULL,         -- local_3b|local_7b|integrated_3b
  runtime        TEXT NOT NULL,         -- ollama|llama_cpp|integrated_conda
  axis           TEXT NOT NULL,         -- vram|latency|quality
  params_json    TEXT NOT NULL DEFAULT '{}',
  vram_peak_mb   REAL,
  latency_ms     REAL,
  quality_score  REAL,
  ok             INTEGER NOT NULL DEFAULT 0,
  error_code     TEXT,
  concurrency    INTEGER NOT NULL DEFAULT 1,
  simulated      INTEGER NOT NULL DEFAULT 1,
  measured_at    REAL,
  created_at     REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bench_run ON benchmark_runs(run_id, candidate);

-- WP15：降级链事件（7B → 3B → 集成 AWQ）
CREATE TABLE IF NOT EXISTS degradation_events (
  id           TEXT PRIMARY KEY,
  from_model   TEXT,
  to_model     TEXT NOT NULL,
  reason       TEXT,
  error_code   TEXT,
  simulated    INTEGER NOT NULL DEFAULT 1,
  created_at   REAL NOT NULL
);

-- WP16：三组回归集与结果
CREATE TABLE IF NOT EXISTS regression_cases (
  id            TEXT PRIMARY KEY,
  set_kind      TEXT NOT NULL,          -- image|video|provider
  case_key      TEXT NOT NULL UNIQUE,
  title         TEXT NOT NULL,
  payload_json  TEXT NOT NULL DEFAULT '{}',
  expected_json TEXT NOT NULL DEFAULT '{}',
  created_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS regression_results (
  id           TEXT PRIMARY KEY,
  run_id       TEXT NOT NULL,
  case_id      TEXT NOT NULL REFERENCES regression_cases(id) ON DELETE CASCADE,
  candidate    TEXT NOT NULL,
  ok           INTEGER NOT NULL DEFAULT 0,
  output_json  TEXT NOT NULL DEFAULT '{}',
  error_code   TEXT,
  simulated    INTEGER NOT NULL DEFAULT 1,
  created_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reg_results ON regression_results(run_id, candidate);

-- WP16：隔离候选与决策门槛（§1.5）
CREATE TABLE IF NOT EXISTS isolation_candidates (
  id            TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  kind          TEXT NOT NULL,          -- gguf|transformers|independent_service
  status        TEXT NOT NULL DEFAULT 'isolated',  -- isolated|promoted
  gates_json    TEXT NOT NULL DEFAULT '{}',
  decision      TEXT,
  reason        TEXT,
  created_at    REAL NOT NULL,
  updated_at    REAL NOT NULL
);

-- WP16：基准报告（Markdown 落库，随包交付 docs/benchmark-report-v24.md 同源）
CREATE TABLE IF NOT EXISTS benchmark_reports (
  id           TEXT PRIMARY KEY,
  title        TEXT NOT NULL,
  summary_json TEXT NOT NULL DEFAULT '{}',
  report_md    TEXT NOT NULL,
  status       TEXT NOT NULL DEFAULT 'draft',  -- draft|measured|accepted
  created_at   REAL NOT NULL
);
