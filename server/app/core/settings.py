from __future__ import annotations

import copy
import json
import threading
import time
from typing import Any

SCHEMA_VERSION = 1
_KEY = "app"

DEFAULTS: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "general": {"language": "zh-CN", "theme_id": "dark-default"},
    "paths": {
        "storage_mode": "copy",            # copy | hardlink | symlink
        "allowed_source_dirs": [],         # 路径白名单额外根目录（AC-20）
    },
    "scheduler": {
        "gpu_lock": True,
        "worker_heartbeat_s": 5,
        "worker_dead_after_s": 30,
        "load_timeout_s": 300,
        "infer_timeout_s": 120,
    },
    "models": {"keep_alive_s": 600, "idle_unload": True},
    "network": {
        "proxy": {"mode": "off", "url": "", "bypass_local": True},
        "hf_endpoint": "",
    },
    "api": {"bind": "127.0.0.1", "port": 8321, "api_key": ""},
    # C 级遗留上传限额；v17：max_files 是「单次请求」上限，前端会自动分片，
    # 默认放宽到 200 以覆盖常见批量选图（原 20 会让 23 张一次性提交 413）。
    "uploads": {"max_file_mb": 50, "max_files": 200},
    "system": {"event_retention": 5000},               # C 级遗留：events 保留条数
    # v20 / I1：帮助双语、生成结果存储策略、KeyVault 主密钥来源
    "ui": {"toast_level": "info", "language": "zh",
           # v28：工作台/视频面板的表单草稿（不含任何密钥、文件、图片），
           # 与 Provider 的加密 Key 分开持久化
           "remember_drafts": True, "drafts": {}},  # zh | en | follow-browser
    "generation": {"storage_policy": "always_local"},  # always_local|url_only|url_then_local|auto
    "keyvault": {"passphrase_env": "CW_KEYVAULT_PASSPHRASE", "key_file": "keyvault.key"},
    "services": {
        "probe_timeout_s": 3,
        "candidate_endpoints": {
            "ollama": ["http://127.0.0.1:11434"],
            "llama_cpp": ["http://127.0.0.1:8080"],
        },
        # v22：WSL Ubuntu 本机安装探测（不扫描内网、不改 Win 侧环境）
        "local_probe": {
            "enabled": True,
            "custom_paths": {"ollama": [], "llama_cpp": []},
        },
    },
}

_MIGRATIONS: list[tuple[int, Any]] = []


def _deep_merge(dst: dict, src: dict) -> dict:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge(dst[k], v)
        else:
            dst[k] = v
    return dst


def _get_by_path(d: dict, path: str) -> Any:
    cur: Any = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


class SettingsService:
    def __init__(self, conn) -> None:
        self._conn = conn
        self._lock = threading.RLock()
        self._data: dict[str, Any] = {}

    def load(self) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT value_json FROM app_settings WHERE key = ?", (_KEY,)
        ).fetchone()
        if row:
            stored = json.loads(row["value_json"])
            self._migrate(stored)
            self._data = _deep_merge(copy.deepcopy(DEFAULTS), stored)
            self._persist()  # B8：迁移/默认补全后回写
        else:
            self._data = copy.deepcopy(DEFAULTS)
            self._persist()
        return self._data

    def _migrate(self, stored: dict) -> None:
        ver = stored.get("schema_version", 1)
        for from_ver, fn in _MIGRATIONS:
            if ver <= from_ver:
                fn(stored)
                ver = SCHEMA_VERSION
        stored["schema_version"] = SCHEMA_VERSION

    def _persist(self) -> None:
        self._conn.execute(
            "INSERT INTO app_settings(key, value_json, updated_at) VALUES(?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, "
            "updated_at = excluded.updated_at",
            (_KEY, json.dumps(self._data, ensure_ascii=False), time.time()),
        )
        self._conn.commit()

    def all(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)

    def get(self, dot_path: str | None = None) -> Any:
        return self._data if dot_path is None else _get_by_path(self._data, dot_path)

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            _deep_merge(self._data, copy.deepcopy(patch))
            self._data["schema_version"] = SCHEMA_VERSION
            self._persist()
            return self.all()

    def reset(self) -> dict[str, Any]:
        with self._lock:
            self._data = copy.deepcopy(DEFAULTS)
            self._persist()
            return self.all()
