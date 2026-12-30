from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

from app.services.events import emit


@dataclass
class Manifest:
    model_id: str
    version: str
    display_name: str
    category: str
    hf_repo: str
    max_batch: int
    preferred_backend: str
    conda_env_name: str | None
    worker_path: Path
    manifest_path: Path
    load_timeout_s: float
    infer_timeout_s: float
    keep_alive_s: float
    defaults: dict
    env_lock_hash: str | None
    raw: dict


class ModelRegistry:
    """扫描 <repo>/models/<id>/manifest.yaml 构建模型注册表。

    注意：本文件位于 <repo>/server/app/models/，parents[3] 才是仓库根（F30 修复）。
    """

    def __init__(self, models_dir: Path | None = None) -> None:
        self.models_dir = models_dir or Path(__file__).resolve().parents[3] / "models"
        self._cache: dict[str, Manifest] | None = None
        self.errors: list[str] = []

    def scan(self, force: bool = False) -> dict[str, Manifest]:
        if self._cache is not None and not force:
            return self._cache
        out: dict[str, Manifest] = {}
        errors: list[str] = []
        try:
            import yaml
        except ImportError:
            self.errors = ["缺少 pyyaml：pip install pyyaml 后重扫"]
            self._cache = {}
            return self._cache
        for mf in sorted(self.models_dir.glob("*/manifest.yaml")):
            try:
                raw = yaml.safe_load(mf.read_text(encoding="utf-8"))
                mid = raw.get("id") or mf.parent.name
                if mid != mf.parent.name:
                    errors.append(f"{mf}: id({mid}) 与目录名不一致")
                    continue
                env = raw.get("env", {}) or {}
                worker_path = mf.parent / env.get("worker_entry", "worker.py")
                if not worker_path.exists():
                    errors.append(f"{mf}: worker_entry 不存在")
                    continue
                res = raw.get("resources", {}) or {}
                defs = raw.get("defaults", {}) or {}
                out[mid] = Manifest(
                    model_id=mid,
                    version=str(raw.get("version", "1.0.0")),
                    display_name=raw.get("display_name", mid),
                    category=raw.get("category", "image_caption"),
                    hf_repo=raw.get("hf_repo", ""),
                    max_batch=int(raw.get("max_batch", 1)),
                    preferred_backend=(raw.get("backends", {}) or {}).get("preferred", "transformers"),
                    conda_env_name=env.get("conda_env_name"),
                    worker_path=worker_path,
                    manifest_path=mf,
                    load_timeout_s=float(res.get("load_timeout_s", 300)),
                    infer_timeout_s=float(res.get("infer_timeout_s", 120)),
                    keep_alive_s=float(defs.get("keep_alive_s", 600)),
                    defaults={
                        "params": defs.get("params", {}) or {},
                        "decode": defs.get("decode", {}) or {},
                        "system_prompt": defs.get("system_prompt"),
                    },
                    env_lock_hash=self._lock_hash(mf.parent, env.get("lock_files") or []),
                    raw=raw,
                )
            except Exception as e:
                errors.append(f"{mf}: {e}")
        self.errors = errors
        self._cache = out
        return out

    @staticmethod
    def _lock_hash(model_dir: Path, lock_files: list) -> str | None:
        if not lock_files:
            return None
        h = hashlib.sha256()
        found = False
        for lf in lock_files:
            p = model_dir / lf
            if p.exists():
                found = True
                h.update(lf.encode())
                h.update(p.read_bytes())
        return h.hexdigest()[:16] if found else None

    def get(self, model_id: str) -> Manifest | None:
        return self.scan().get(model_id)

    def ensure_seeded(self, db) -> None:
        now = time.time()
        for m in self.scan().values():
            defaults_json = json.dumps(
                {"params": m.defaults["params"], "decode": m.defaults["decode"],
                 "system_prompt": m.defaults["system_prompt"]},
                ensure_ascii=False,
            )
            db.execute(
                "INSERT OR IGNORE INTO model_configs"
                "(model_id, manifest_version, enabled, default_params_json, backend,"
                " keep_alive_s, state, updated_at) VALUES(?,?,?,?,?,?, 'unloaded', ?)",
                (m.model_id, m.version, 1, defaults_json, m.preferred_backend,
                 m.keep_alive_s, now),
            )
        if self.errors:
            emit(db, "model", None, "manifest_scan_errors", {"errors": self.errors})
        else:
            emit(db, "model", None, "manifest_models_seeded",
                 {"models": list(self.scan().keys())})
