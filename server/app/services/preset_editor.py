"""param_presets 编辑器（I4 / WP22）。

验收链路：另存 → 编辑 → 应用 → 快照可还原。
每次编辑前写 param_preset_versions 快照（含 params_json / scope_json / extensions_json），
还原不改变 id、只按快照回写并生成新版本。
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

BUILTIN_PRESETS = [
    {"id": "preset-balanced", "name": "均衡（默认）",
     "description": "通用中文描述，512 new tokens",
     "params": {"max_new_tokens": 512, "temperature": 0.7, "top_p": 0.9,
                "repetition_penalty": 1.05, "do_sample": True}},
    {"id": "preset-deterministic", "name": "可复现（贪心）",
     "description": "关闭采样，固定 seed 便于回归",
     "params": {"max_new_tokens": 512, "do_sample": False, "seed": 42}},
    {"id": "preset-8gb-safe", "name": "8GB 安全阀",
     "description": "视频/多图帧场景：max_pixels=401408、8 帧、512 tokens",
     "params": {"max_new_tokens": 512, "max_pixels": 401408, "max_frames": 8,
                "fps": 1.0},
     "scope": {"grammar_family": ["shot_motion"], "task_type": ["t2v", "i2v"]}},
    {"id": "preset-tag-sd", "name": "SD 标签串",
     "description": "77 token 上限与负向标配",
     "params": {"max_new_tokens": 77, "do_sample": False},
     "scope": {"grammar_family": ["tag_sd"]}},
]


def seed_presets(db) -> int:
    now = time.time()
    n = 0
    for p in BUILTIN_PRESETS:
        cur = db.execute(
            "INSERT OR IGNORE INTO param_presets(id,name,description,builtin,scope_json,"
            " params_json,extensions_json,param_schema_version,created_at,updated_at,"
            " version,is_default) VALUES(?,?,?,1,?,?,?,?,?,?,1,?)",
            (p["id"], p["name"], p["description"],
             json.dumps(p.get("scope") or {}, ensure_ascii=False),
             json.dumps(p["params"], ensure_ascii=False),
             json.dumps({}, ensure_ascii=False), "1", now, now,
             1 if p["id"] == "preset-balanced" else 0))
        n += cur.rowcount
    return n


def _row(r) -> dict:
    d = dict(r)
    for c in ("scope_json", "params_json", "extensions_json"):
        try:
            d[c] = json.loads(d.get(c) or ("{}" if c != "extensions_json" else "null"))
        except (json.JSONDecodeError, TypeError):
            d[c] = {} if c != "extensions_json" else None
    return d


def get(db, preset_id: str) -> dict | None:
    rows = db.query("SELECT * FROM param_presets WHERE id=?", (preset_id,))
    return _row(rows[0]) if rows else None


def list_presets(db, scope_family: str | None = None,
                 scope_task: str | None = None) -> dict:
    rows = [_row(r) for r in db.query("SELECT * FROM param_presets ORDER BY builtin DESC, name")]
    if scope_family or scope_task:
        def match(p):
            s = p["scope_json"] or {}
            fams, tasks = s.get("grammar_family") or [], s.get("task_type") or []
            if scope_family and fams and scope_family not in fams:
                return False
            if scope_task and tasks and scope_task not in tasks:
                return False
            return True
        rows = [p for p in rows if match(p)]
    return {"items": rows, "total": len(rows)}


def _snapshot(db, p: dict, reason: str) -> int:
    version = int(p.get("version") or 1)
    snap = {k: p.get(k) for k in ("name", "description", "scope_json", "params_json",
                                  "extensions_json", "param_schema_version", "version")}
    db.execute("INSERT INTO param_preset_versions(id,preset_id,version,snapshot_json,"
               " reason,created_at) VALUES(?,?,?,?,?,?)",
               (uuid.uuid4().hex, p["id"], version,
                json.dumps(snap, ensure_ascii=False), reason, time.time()))
    return version


def versions(db, preset_id: str) -> dict:
    rows = db.query("SELECT * FROM param_preset_versions WHERE preset_id=? ORDER BY version",
                    (preset_id,))
    return {"items": [{"id": r["id"], "version": r["version"], "reason": r["reason"],
                       "created_at": r["created_at"],
                       "snapshot": json.loads(r["snapshot_json"])} for r in rows],
            "total": len(rows)}


def save_as(db, *, source_id: str, name: str, description: str = "") -> dict:
    """另存：从任意预设（含内置）复制一份可编辑的用户预设。"""
    src = get(db, source_id)
    if src is None:
        return {"ok": False, "error_code": "NOT_FOUND", "error_message": "源预设不存在"}
    if db.query("SELECT 1 FROM param_presets WHERE name=?", (name,)):
        return {"ok": False, "error_code": "NAME_EXISTS", "error_message": "预设名已存在"}
    pid, now = "preset-" + uuid.uuid4().hex[:10], time.time()
    db.execute(
        "INSERT INTO param_presets(id,name,description,builtin,origin_builtin_id,scope_json,"
        " params_json,extensions_json,param_schema_version,created_at,updated_at,version,"
        " is_default) VALUES(?,?,?,0,?,?,?,?,?,?,?,1,0)",
        (pid, name, description, source_id if src["builtin"] else
         (src.get("origin_builtin_id") or source_id),
         json.dumps(src["scope_json"], ensure_ascii=False),
         json.dumps(src["params_json"], ensure_ascii=False),
         json.dumps(src.get("extensions_json"), ensure_ascii=False),
         src.get("param_schema_version") or "1", now, now))
    return {"ok": True, "preset": get(db, pid), "origin": source_id}


def edit(db, preset_id: str, patch: dict[str, Any], *, reason: str = "edit") -> dict:
    """编辑前写快照；内置预设不允许直接改（需先另存）。"""
    p = get(db, preset_id)
    if p is None:
        return {"ok": False, "error_code": "NOT_FOUND"}
    if p["builtin"]:
        return {"ok": False, "error_code": "BUILTIN_READONLY",
                "error_message": "内置预设只读，请先「另存」为自定义预设"}
    _snapshot(db, p, reason)
    allowed = {"name", "description", "params_json", "scope_json", "extensions_json",
               "is_default"}
    sets, vals = [], []
    for k, v in patch.items():
        if k not in allowed:
            continue
        if k == "name" and db.query("SELECT 1 FROM param_presets WHERE name=? AND id<>?",
                                    (v, preset_id)):
            return {"ok": False, "error_code": "NAME_EXISTS"}
        sets.append(f"{k}=?")
        vals.append(json.dumps(v, ensure_ascii=False) if k.endswith("_json")
                    else (1 if v else 0) if k == "is_default" else v)
    if not sets:
        return {"ok": True, "preset": p, "unchanged": True}
    sets += ["version=version+1", "updated_at=?"]
    vals += [time.time(), preset_id]
    db.execute(f"UPDATE param_presets SET {', '.join(sets)} WHERE id=?", tuple(vals))
    return {"ok": True, "preset": get(db, preset_id), "snapshots": versions(db, preset_id)}


def apply(db, preset_id: str, *, target: str = "model_configs",
          model_id: str | None = None) -> dict:
    """应用：把预设参数并入目标模型配置（默认层），返回生效快照。"""
    p = get(db, preset_id)
    if p is None:
        return {"ok": False, "error_code": "NOT_FOUND"}
    applied: dict = dict(p["params_json"] or {})
    if target == "model_configs" and model_id:
        rows = db.query("SELECT user_params_json FROM model_configs WHERE model_id=?",
                        (model_id,))
        if not rows:
            return {"ok": False, "error_code": "MODEL_NOT_FOUND"}
        try:
            user = json.loads(rows[0]["user_params_json"] or "{}")
        except json.JSONDecodeError:
            user = {}
        db.execute("UPDATE model_configs SET default_params_json=?, updated_at=? "
                   "WHERE model_id=?",
                   (json.dumps(applied, ensure_ascii=False), time.time(), model_id))
        return {"ok": True, "preset_id": preset_id, "target": target,
                "model_id": model_id, "params": applied,
                "effective": {**applied, **user}, "user_params": user,
                "scope": p["scope_json"]}
    return {"ok": True, "preset_id": preset_id, "target": target,
            "params": applied, "scope": p["scope_json"],
            "note": "未指定 model_id，仅返回可应用参数快照"}


def restore(db, preset_id: str, version: int) -> dict:
    """快照还原：回写历史快照并生成新版本（不删除历史）。"""
    p = get(db, preset_id)
    if p is None:
        return {"ok": False, "error_code": "NOT_FOUND"}
    rows = db.query("SELECT * FROM param_preset_versions WHERE preset_id=? AND version=?",
                    (preset_id, version))
    if not rows:
        return {"ok": False, "error_code": "VERSION_NOT_FOUND"}
    snap = json.loads(rows[0]["snapshot_json"])
    _snapshot(db, p, f"before_restore_v{version}")
    db.execute(
        "UPDATE param_presets SET name=?,description=?,scope_json=?,params_json=?,"
        " extensions_json=?,param_schema_version=?,version=version+1,updated_at=? WHERE id=?",
        (snap.get("name"), snap.get("description"),
         json.dumps(snap.get("scope_json") or {}, ensure_ascii=False),
         json.dumps(snap.get("params_json") or {}, ensure_ascii=False),
         json.dumps(snap.get("extensions_json"), ensure_ascii=False),
         snap.get("param_schema_version") or "1", time.time(), preset_id))
    return {"ok": True, "preset": get(db, preset_id), "restored_from": version,
            "snapshots": versions(db, preset_id)}
