-- 003_platform：演进阶段 I1(M1) 平台表。
-- 幂等：runner 用 schema_migrations 记录版本，这里仍全部 IF NOT EXISTS。
-- 后 7 张（templates/instructions/generations/assets/item_assets/help_registry 等）
-- 本轮只建表，供 I3/I4 的 WP 启用，不参与 I1 逻辑。

CREATE TABLE IF NOT EXISTS providers (
  id                   TEXT PRIMARY KEY,
  name                 TEXT NOT NULL,
  kind                 TEXT NOT NULL,             -- llm|translate|vision|image_gen|video_gen
  adapter              TEXT NOT NULL,             -- openai_compat|translate|ollama|llama_server|async_task|comfyui
  base_url             TEXT NOT NULL DEFAULT '',
  model_id             TEXT NOT NULL DEFAULT '',
  capabilities_json    TEXT NOT NULL DEFAULT '{}',
  proxy_override_json  TEXT,                     -- {mode,url,bypass_local}；优先于全局 network.proxy
  secret_ref           TEXT,
  enabled              INTEGER NOT NULL DEFAULT 1,
  preset_id            TEXT,
  note                 TEXT,
  created_at           REAL NOT NULL,
  updated_at           REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS provider_secrets (
  provider_id  TEXT PRIMARY KEY REFERENCES providers(id) ON DELETE CASCADE,
  enc_value    TEXT NOT NULL,
  nonce        TEXT NOT NULL,
  tag          TEXT NOT NULL,
  hint         TEXT NOT NULL DEFAULT '',        -- API 只回显 ****，绝不回明文
  updated_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS local_services (
  id                  TEXT PRIMARY KEY,
  kind                TEXT NOT NULL,            -- ollama|llama_cpp
  endpoint            TEXT NOT NULL,
  probe_url           TEXT,
  version             TEXT,
  capabilities_json   TEXT NOT NULL DEFAULT '{}',
  manage_mode         TEXT NOT NULL DEFAULT 'manual',   -- manual|managed
  config_json         TEXT,
  detected_at         REAL,
  last_probe_at       REAL,
  health              TEXT NOT NULL DEFAULT 'unknown',  -- ok|degraded|unknown|offline
  note                TEXT
);

CREATE TABLE IF NOT EXISTS param_fields (
  id                    TEXT PRIMARY KEY,
  canonical_key         TEXT NOT NULL,
  backend_alias_json    TEXT NOT NULL DEFAULT '{}',
  layer                 TEXT NOT NULL,          -- connection|startup|request|model_config|model_specific|quant_load
  type                  TEXT NOT NULL,
  default_source        TEXT,
  default_value         TEXT,
  range_json            TEXT,
  optional              INTEGER NOT NULL DEFAULT 1,
  conflicts_with_json   TEXT NOT NULL DEFAULT '[]',
  requires_json         TEXT NOT NULL DEFAULT '[]',
  visibility_when_json  TEXT,
  vram_sensitivity      TEXT NOT NULL DEFAULT 'none',
  verified              TEXT NOT NULL DEFAULT 'official',
  help_key              TEXT,
  sort_order            INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS param_presets (
  id                     TEXT PRIMARY KEY,
  name                   TEXT NOT NULL UNIQUE,
  description            TEXT,
  builtin                INTEGER NOT NULL DEFAULT 0,
  origin_builtin_id      TEXT,
  scope_json             TEXT,
  params_json            TEXT NOT NULL DEFAULT '{}',
  extensions_json        TEXT,
  param_schema_version   TEXT,
  created_at             REAL,
  updated_at             REAL,
  version                INTEGER NOT NULL DEFAULT 1,
  is_default             INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS mirrors (
  id           TEXT PRIMARY KEY,
  kind         TEXT NOT NULL,       -- hf_endpoint|independent|ollama_registry
  name         TEXT NOT NULL,
  url          TEXT NOT NULL,
  verified     TEXT NOT NULL,       -- official|community|unverified
  note         TEXT,
  enabled      INTEGER NOT NULL DEFAULT 1,
  probe_ok     INTEGER,
  probe_at     REAL,
  sort_order   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS download_tasks (
  id                    TEXT PRIMARY KEY,
  source_kind           TEXT NOT NULL,   -- ollama_library|huggingface|modelscope
  repo_id               TEXT,
  revision              TEXT,
  model_tag             TEXT,
  endpoint              TEXT,           -- 实际生效的源，写进快照
  mirror_id             TEXT,
  allow_patterns_json   TEXT,
  token_ref             TEXT,
  stage                 TEXT,
  layer_digest          TEXT,
  completed_bytes       INTEGER NOT NULL DEFAULT 0,
  total_bytes           INTEGER NOT NULL DEFAULT 0,
  files_done            INTEGER NOT NULL DEFAULT 0,
  files_total           INTEGER NOT NULL DEFAULT 0,
  status                TEXT NOT NULL DEFAULT 'pending',
  error_code            TEXT,
  error_message         TEXT,
  target_dir            TEXT,
  etag_sha256           TEXT,
  created_at            REAL NOT NULL,
  updated_at            REAL NOT NULL,
  finished_at           REAL
);

CREATE TABLE IF NOT EXISTS templates (
  id                     TEXT PRIMARY KEY,
  name                   TEXT NOT NULL,
  grammar_family         TEXT,
  task_type              TEXT,
  source_kind            TEXT,
  language               TEXT,
  input_fields_json      TEXT,
  render_syntax          TEXT,
  example                TEXT,
  negative               TEXT,
  negative_mode          TEXT,
  weight_syntax          TEXT,
  truncation_json        TEXT,
  render_mode            TEXT,
  llm_instruction_id     TEXT,
  validator_json         TEXT,
  wordbook_json          TEXT,
  prompt_extend_policy   TEXT,
  support_audio          INTEGER NOT NULL DEFAULT 0,
  reference_syntax       TEXT,
  verified               TEXT NOT NULL DEFAULT 'unverified',
  base_template_id       TEXT,
  version                INTEGER NOT NULL DEFAULT 1,
  created_at             REAL,
  updated_at             REAL
);

CREATE TABLE IF NOT EXISTS template_versions (
  id           TEXT PRIMARY KEY,
  template_id  TEXT NOT NULL REFERENCES templates(id) ON DELETE CASCADE,
  version      INTEGER NOT NULL,
  snapshot_json TEXT NOT NULL,
  created_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS instructions (
  id          TEXT PRIMARY KEY,
  key         TEXT NOT NULL UNIQUE,   -- polish|condense|expand|enrich|summarize|custom
  label       TEXT NOT NULL,
  system_zh   TEXT,
  system_en   TEXT,
  builtin     INTEGER NOT NULL DEFAULT 0,
  created_at  REAL,
  updated_at  REAL
);

CREATE TABLE IF NOT EXISTS generations (
  id                    TEXT PRIMARY KEY,
  item_id               TEXT,
  kind                  TEXT NOT NULL,
  provider_id           TEXT,
  status                TEXT NOT NULL DEFAULT 'pending',
  source_reverse_kind   TEXT,
  target_template_id    TEXT,
  target_template_version INTEGER,
  grammar_family        TEXT,
  task_type             TEXT,
  llm_mode              TEXT,
  param_schema_version  TEXT,
  validator_result_json TEXT,
  storage_policy        TEXT NOT NULL DEFAULT 'always_local',
  storage_state         TEXT,
  remote_url            TEXT,
  expires_at            REAL,
  asset_id              TEXT,
  error_code            TEXT,
  error_detail          TEXT,
  created_at            REAL NOT NULL,
  updated_at            REAL NOT NULL,
  finished_at           REAL
);

CREATE TABLE IF NOT EXISTS assets (
  id           TEXT PRIMARY KEY,
  kind         TEXT NOT NULL,       -- local|remote_url
  path         TEXT,
  media_type   TEXT,
  size_bytes   INTEGER,
  sha256       TEXT,
  created_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS item_assets (
  id           TEXT PRIMARY KEY,
  item_id      TEXT NOT NULL,
  asset_id     TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  role         TEXT NOT NULL,       -- source|frame|generated|translated
  created_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS help_registry (
  key      TEXT PRIMARY KEY,
  zh       TEXT NOT NULL,
  en       TEXT NOT NULL,
  context  TEXT,
  section  TEXT
);
