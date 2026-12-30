from __future__ import annotations

import json
import time
import uuid


def record_inference_results(db, task_row, items, result, spec) -> None:
    """每张图的推理输出写一条 prompt_versions（origin=inference，is_current=1）。

    三份参数快照结构：{"user":…, "default":…, "effective":…}
    """
    outputs_items = (result.get("outputs") or {}).get("items") or []
    if not outputs_items:
        return
    now = time.time()
    vram = result.get("vram_peak_mb")
    dur_s = (result.get("timings") or {}).get("infer")
    duration_ms = int(float(dur_s) * 1000) if dur_s else None  # F51/F65：秒→毫秒
    manifest = spec.manifest
    backend = manifest.preferred_backend if manifest else "mock"
    conda_env = manifest.conda_env_name if manifest else None
    env_lock_hash = manifest.env_lock_hash if manifest else None
    defaults = ({"params": manifest.defaults["params"],
                 "decode": manifest.defaults["decode"],
                 "system_prompt": manifest.defaults["system_prompt"]} if manifest else {})
    try:
        user_params = json.loads(task_row["user_params_json"] or "{}")
    except Exception:
        user_params = {}
    try:
        effective = json.loads(task_row["effective_params_json"] or "{}")
    except Exception:
        effective = {}
    seed = effective.get("seed")
    snapshot = json.dumps({"user": user_params, "default": defaults,
                           "effective": effective}, ensure_ascii=False)

    for it, out in zip(items, outputs_items):
        if not isinstance(out, dict):
            continue
        vid = uuid.uuid4().hex
        row = db.query(
            "SELECT COALESCE(MAX(version_no),0)+1 AS n FROM prompt_versions WHERE item_id=?",
            (it["id"],),
        )[0]
        text_raw = out.get("text_raw") or ""
        text_en = out.get("caption_en") or out.get("text_en")
        tags = out.get("tags")
        if text_en is None and tags is not None:
            text_en = text_raw
        text_zh = out.get("text_zh")
        negative = out.get("negative")
        extra = {k: v for k, v in out.items()
                 if k not in ("text_raw", "caption_en", "text_en", "text_zh",
                              "negative", "tags")}
        db.execute("UPDATE prompt_versions SET is_current=0 WHERE item_id=?", (it["id"],))
        db.execute(
            "INSERT INTO prompt_versions(id, item_id, version_no, origin, model_id,"
            " backend, conda_env, env_lock_hash, params_json, seed, text_en, text_zh,"
            " negative, tags_json, raw, vram_peak_mb, duration_ms, is_current, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (vid, it["id"], row["n"], "inference", task_row["model_id"], backend,
             conda_env, env_lock_hash, snapshot, seed, text_en, text_zh, negative,
             json.dumps(tags, ensure_ascii=False) if tags is not None else None,
             json.dumps({"text_raw": text_raw, **extra}, ensure_ascii=False),
             vram, duration_ms, 1, now),
        )
        db.execute("UPDATE items SET current_version_id=?, updated_at=? WHERE id=?",
                   (vid, now, it["id"]))
