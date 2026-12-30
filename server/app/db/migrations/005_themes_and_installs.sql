-- 005：用户新增需求 1（自定义主题暗亮标记）与需求 2（WSL Ubuntu 本机安装检测）
ALTER TABLE themes ADD COLUMN is_dark INTEGER NOT NULL DEFAULT 1;

-- 二进制/安装态探测结果（与 local_services 的「HTTP 端点」分开：
-- 这里记录 WSL Ubuntu 本机是否装了 ollama / llama.cpp，不扫描内网、不启停进程）
CREATE TABLE IF NOT EXISTS service_installs (
  id             TEXT PRIMARY KEY,
  kind           TEXT NOT NULL,          -- ollama | llama_cpp
  host_context   TEXT NOT NULL,          -- wsl_local | windows_http
  binary_path    TEXT,
  version        TEXT,
  running        INTEGER NOT NULL DEFAULT 0,
  endpoint       TEXT,
  start_command  TEXT,
  health         TEXT NOT NULL DEFAULT 'unknown',   -- installed|running|not_installed|degraded
  note           TEXT,
  detected_at    REAL NOT NULL
);
