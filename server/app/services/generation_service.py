"""generations 状态机（I4 / WP11、WP12、WP22）。

覆盖：
- WP11 来源选择器（raw / normalized / rendered / user_edits）+ 复制 / 翻译 / LLM 加工；
  结果自动关联回条目（决策 4）；
- WP12 异步任务：不重复提交、轮询间隔 15s、task_id 与结果链接 24h 写入；
- WP22 storage_policy 四态、倒计时 / expired / 立即转存；
  到期后条目详情仍显示关联与版本。
"""
from __future__ import annotations

import json
import time
import uuid

from app.providers.adapters.async_task import POLL_INTERVAL_S, RESULT_TTL_S, expires_at, redact_url
from app.services import asset_gallery, instructions, translation

STORAGE_POLICIES = ("always_local", "url_only", "url_then_local", "auto")
TERMINAL = ("succeeded", "failed", "cancelled", "expired", "degraded")
VALID_TRANSITIONS = {
    "pending": ("running", "failed", "cancelled"),
    # v35：degraded 是「结果可用但经过降级」的合法终态（v22 模板与 v21 归并
    # 早已用 SQL 直接写这个状态），补进状态机避免 record 卡在 running。
    "running": ("succeeded", "failed", "cancelled", "expired", "degraded"),
    "succeeded": ("expired",),
    "failed": ("pending",),          # 重试：新建 pending 记录由调用方决定
    "cancelled": (), "expired": (), "degraded": (),
}

SOURCE_LAYERS = ("raw", "normalized", "rendered", "user_edits")


def _gen(db, gid: str) -> dict | None:
    rows = db.query("SELECT * FROM generations WHERE id=?", (gid,))
    return dict(rows[0]) if rows else None


def _set_status(db, gid: str, status: str, **fields) -> bool:
    g = _gen(db, gid)
    if g is None:
        return False
    if status != g["status"] and status not in VALID_TRANSITIONS.get(g["status"], ()):
        return False
    sets, vals = ["status=?", "updated_at=?"], [status, time.time()]
    if status in TERMINAL:
        sets.append("finished_at=?")
        vals.append(time.time())
    for k, v in fields.items():
        sets.append(f"{k}=?")
        vals.append(v)
    vals.append(gid)
    db.execute(f"UPDATE generations SET {', '.join(sets)} WHERE id=?", tuple(vals))
    return True


def new_generation(db, *, kind: str, item_id: str | None = None,
                   provider_id: str | None = None,
                   storage_policy: str = "always_local",
                   source_version_id: str | None = None,
                   target_template_id: str | None = None,
                   grammar_family: str | None = None,
                   task_type: str | None = None,
                   llm_mode: str | None = None) -> str:
    if storage_policy not in STORAGE_POLICIES:
        storage_policy = "always_local"
    gid, now = uuid.uuid4().hex, time.time()
    db.execute(
        "INSERT INTO generations(id,item_id,kind,provider_id,status,storage_policy,"
        " storage_state,source_version_id,target_template_id,grammar_family,task_type,"
        " llm_mode,param_schema_version,poll_interval_s,created_at,updated_at) "
        "VALUES(?,?,?,?, 'pending', ?,?,?,?,?,?,?,?,?,?,?)",
        (gid, item_id, kind, provider_id or "", storage_policy,
         "pending", source_version_id, target_template_id, grammar_family,
         task_type, llm_mode, "1", POLL_INTERVAL_S, now, now))
    return gid


def source_selector(db, item_id: str) -> dict:
    """来源选择器：列出该条目可用的来源层与版本。"""
    rows = db.query(
        "SELECT * FROM prompt_versions WHERE item_id=? ORDER BY version_no DESC", (item_id,))
    versions = []
    for r in rows:
        v = dict(r)
        layers = []
        if v.get("raw"):
            layers.append("raw")
        if v.get("params_json"):
            layers.append("normalized")
        if v.get("text_en") or v.get("text_zh"):
            layers.append("rendered")
        if v.get("origin") in ("user_edit", "generation", "video_merge"):
            layers.append("user_edits")
        versions.append({"version_id": v["id"], "version_no": v["version_no"],
                         "origin": v["origin"], "is_current": bool(v["is_current"]),
                         "layers": layers or ["rendered"],
                         "preview": (v.get("text_zh") or v.get("text_en")
                                     or v.get("raw") or "")[:200]})
    return {"item_id": item_id, "layers": list(SOURCE_LAYERS),
            "versions": versions, "default_version_id": versions[0]["version_id"]
            if versions else None}


def resolve_source(db, item_id: str, layer: str = "rendered",
                   version_id: str | None = None) -> dict:
    """取来源文本：优先指定版本，否则当前版本。"""
    if layer not in SOURCE_LAYERS:
        return {"ok": False, "error_code": "INVALID_LAYER",
                "error_message": f"来源层必须是 {SOURCE_LAYERS}"}
    if version_id:
        rows = db.query("SELECT * FROM prompt_versions WHERE id=? AND item_id=?",
                        (version_id, item_id))
    else:
        rows = db.query("SELECT * FROM prompt_versions WHERE item_id=? AND is_current=1",
                        (item_id,))
        if not rows:
            rows = db.query("SELECT * FROM prompt_versions WHERE item_id=? "
                            "ORDER BY version_no DESC LIMIT 1", (item_id,))
    if not rows:
        return {"ok": False, "error_code": "NO_SOURCE", "error_message": "条目暂无版本快照"}
    v = dict(rows[0])
    text = (v.get("text_en") or v.get("text_zh") or v.get("raw") or "")
    if layer == "raw":
        text = v.get("raw") or text
    elif layer == "normalized":
        text = v.get("params_json") or text
    return {"ok": True, "layer": layer, "text": text,
            "version_id": v["id"], "version_no": v["version_no"]}


def _link_to_item(db, gid: str, item_id: str | None, text: str,
                  gen_kind: str) -> dict | None:
    """决策 4：结果自动关联回条目（写版本快照）。"""
    if not item_id:
        return None
    return asset_gallery.attach_generation_to_version(
        db, item_id=item_id, generation_id=gid, text=text)


def copy_generation(db, *, item_id: str, layer: str = "rendered",
                    version_id: str | None = None) -> dict:
    src = resolve_source(db, item_id, layer, version_id)
    gid = new_generation(db, kind="copy", item_id=item_id,
                         source_version_id=src.get("version_id"))
    if not src["ok"]:
        _set_status(db, gid, "failed", error_code=src["error_code"],
                    error_detail=src["error_message"])
        return {"ok": False, "generation_id": gid, **src}
    _set_status(db, gid, "running")
    _set_status(db, gid, "succeeded", output_text=src["text"])
    return {"ok": True, "generation_id": gid, "text": src["text"],
            "layer": layer, "version": _link_to_item(db, gid, item_id, src["text"], "copy")}


def translate_generation(db, registry, *, item_id: str, target_lang: str = "zh-CN",
                         layer: str = "rendered", provider_id: str | None = None) -> dict:
    src = resolve_source(db, item_id, layer)
    gid = new_generation(db, kind="translate", item_id=item_id,
                         source_version_id=src.get("version_id"))
    if not src["ok"]:
        _set_status(db, gid, "failed", error_code=src["error_code"])
        return {"ok": False, "generation_id": gid, **src}
    _set_status(db, gid, "running")
    r = translation.translate_text(db, registry, src["text"], target_lang,
                                   provider_id=provider_id, item_id=item_id)
    if r.get("ok"):
        _set_status(db, gid, "succeeded", provider_id=r.get("provider_id") or "",
                    output_text=r.get("text") or "",
                    result_payload_json=json.dumps({"mode": r.get("mode")},
                                                   ensure_ascii=False))
        return {"ok": True, "generation_id": gid, "text": r["text"],
                "mode": r.get("mode"),
                "version": _link_to_item(db, gid, item_id, r["text"], "translate")}
    _set_status(db, gid, "failed", error_code=r.get("error_code"),
                error_detail=r.get("error_message"))
    return {"ok": False, "generation_id": gid, "error_code": r.get("error_code"),
            "error_message": r.get("error_message")}


def llm_generation(db, registry, *, item_id: str, instruction_key: str,
                   layer: str = "rendered", provider_id: str | None = None) -> dict:
    src = resolve_source(db, item_id, layer)
    gid = new_generation(db, kind="instruction", item_id=item_id,
                         llm_mode=instruction_key,
                         source_version_id=src.get("version_id"))
    if not src["ok"]:
        _set_status(db, gid, "failed", error_code=src["error_code"])
        return {"ok": False, "generation_id": gid, **src}
    _set_status(db, gid, "running")
    r = instructions.run_instruction(db, registry, src["text"], instruction_key,
                                     provider_id, item_id)
    if r.get("ok"):
        _set_status(db, gid, "succeeded" if not r.get("degraded") else "succeeded",
                    provider_id=r.get("provider_id") or "",
                    output_text=r.get("text") or "",
                    result_payload_json=json.dumps({"degraded": bool(r.get("degraded")),
                                                    "mode": instruction_key},
                                                   ensure_ascii=False))
        return {"ok": True, "generation_id": gid, "text": r["text"],
                "degraded": bool(r.get("degraded")),
                "version": _link_to_item(db, gid, item_id, r["text"], "instruction")}
    _set_status(db, gid, "failed", error_code=r.get("error_code"))
    return {"ok": False, "generation_id": gid, **r}


# ---- WP12 异步任务 ----

def submit_async(db, registry, *, item_id: str, provider_id: str, prompt: str,
                 params: dict | None = None, storage_policy: str = "always_local",
                 target_template_id: str | None = None,
                 adapter=None, dedupe_key: str | None = None) -> dict:
    """不重复提交：同 provider + item + dedupe_key 的未终态任务直接复用。"""
    key = dedupe_key or prompt[:120]
    rows = db.query(
        "SELECT * FROM generations WHERE kind='async_gen' AND item_id=? AND provider_id=? "
        "AND status NOT IN ('succeeded','failed','cancelled','expired') "
        "AND remote_task_id IS NOT NULL ORDER BY created_at DESC", (item_id, provider_id))
    # 相同 prompt 也有更严格的去重：用 output_text 暂记 dedupe 指纹
    if rows and any(r["output_text"] == key for r in rows):
        g = next(r for r in rows if r["output_text"] == key)
        return {"ok": True, "generation_id": g["id"],
                "remote_task_id": g["remote_task_id"], "reused": True,
                "note": "已存在同参数未终态任务，未重复提交"}
    gid = new_generation(db, kind="async_gen", item_id=item_id,
                         provider_id=provider_id, storage_policy=storage_policy,
                         target_template_id=target_template_id)
    a = adapter or (registry.adapter(provider_id) if registry else None)
    if a is None or not hasattr(a, "submit"):
        _set_status(db, gid, "failed", error_code="NO_ASYNC_ADAPTER",
                    error_detail="Provider 不是 async_task/comfyui 适配器")
        return {"ok": False, "generation_id": gid,
                "error_code": "NO_ASYNC_ADAPTER"}
    _set_status(db, gid, "running", output_text=key)
    try:
        key_value = registry.secret(provider_id) if registry else None
        if getattr(a, "name", "") == "comfyui":
            workflow = (params or {}).get("workflow") or {}
            result = a.submit(workflow, "caption-workbench", key_value)
        else:
            result = a.submit(prompt, params or {}, key_value)
    except Exception as e:
        _set_status(db, gid, "failed", error_code="SUBMIT_EXCEPTION",
                    error_detail=type(e).__name__)
        return {"ok": False, "generation_id": gid, "error_code": "SUBMIT_EXCEPTION"}
    if not result or not result.ok:
        _set_status(db, gid, "failed",
                    error_code=(result.error_code if result else "NO_RESULT"),
                    error_detail=(result.error_message if result else ""))
        return {"ok": False, "generation_id": gid,
                "error_code": (result.error_code if result else "NO_RESULT")}
    d = result.data or {}
    exp = d.get("expires_at") or expires_at()
    _set_status(db, gid, "running", remote_task_id=d.get("task_id"),
                expires_at=exp, poll_interval_s=POLL_INTERVAL_S,
                result_payload_json=json.dumps({"async_header": d.get("async_header"),
                                                "endpoint_hint": d.get("endpoint_hint")},
                                               ensure_ascii=False))
    return {"ok": True, "generation_id": gid, "remote_task_id": d.get("task_id"),
            "reused": False, "expires_at": exp, "poll_interval_s": POLL_INTERVAL_S,
            "async_header": d.get("async_header"), "endpoint_hint": d.get("endpoint_hint")}


def poll_generation(db, registry, gid: str, *, adapter=None, now: float | None = None) -> dict:
    """轮询守卫：间隔 15s、不重复提交、24h 过期检查。adapter 可注入。"""
    g = _gen(db, gid)
    if g is None:
        return {"ok": False, "error_code": "NOT_FOUND"}
    now = now or time.time()
    if g["status"] in ("succeeded", "failed", "cancelled", "expired"):
        return {"ok": True, "skipped": True, "reason": "已终态，不再轮询",
                "status": g["status"]}
    if g.get("expires_at") and now > g["expires_at"]:
        _set_status(db, gid, "expired", error_code="TASK_EXPIRED",
                    error_detail="task_id / 结果链接已超过 24h")
        return {"ok": True, "skipped": True, "reason": "24h 已过期", "status": "expired"}
    interval = g.get("poll_interval_s") or POLL_INTERVAL_S
    if g.get("last_poll_at") and now - g["last_poll_at"] < interval:
        return {"ok": True, "skipped": True, "reason": f"未到 {interval:g}s 轮询间隔",
                "seconds_to_next": round(interval - (now - g["last_poll_at"]), 1)}
    if not g.get("remote_task_id"):
        return {"ok": False, "error_code": "NO_REMOTE_TASK",
                "error_message": "没有 remote_task_id，拒绝盲轮询"}
    db.execute("UPDATE generations SET last_poll_at=?, poll_count=poll_count+1, "
               "updated_at=? WHERE id=?", (now, now, gid))
    a = adapter or (registry.adapter(g["provider_id"]) if registry else None)
    if a is None or not hasattr(a, "poll"):
        return {"ok": False, "error_code": "NO_ASYNC_ADAPTER"}
    result = a.poll(g["remote_task_id"], registry.secret(g["provider_id"]))
    if not result or not result.ok:
        return {"ok": False, "error_code": (result.error_code if result else "POLL_FAILED")}
    d = result.data or {}
    status = str(d.get("task_status") or "UNKNOWN")
    urls = d.get("urls") or []
    if status in ("SUCCEEDED", "succeeded", "SUCCESS"):
        policy = g.get("storage_policy") or "always_local"
        state = ("local_pending" if policy in ("always_local", "url_then_local", "auto")
                 else "url_only")
        exp = d.get("expires_at") or expires_at()
        _set_status(db, gid, "succeeded", storage_state=state,
                    remote_url=redact_url(urls[0]) if urls else None,
                    expires_at=exp,
                    result_payload_json=json.dumps(
                        {"urls_redacted": d.get("raw_urls_redacted") or
                         [redact_url(u) for u in urls], "status": status},
                        ensure_ascii=False))
        return {"ok": True, "status": status, "generation_id": gid,
                "storage_state": state, "urls_redacted":
                d.get("raw_urls_redacted") or [redact_url(u) for u in urls],
                "expires_at": exp, "poll_count": (g.get("poll_count") or 0) + 1}
    if status in ("FAILED", "failed", "ERROR"):
        _set_status(db, gid, "failed", error_code="REMOTE_FAILED")
        return {"ok": True, "status": status, "generation_id": gid}
    return {"ok": True, "status": status, "generation_id": gid,
            "running": True, "poll_count": (g.get("poll_count") or 0) + 1}


def storage_view(db, gid: str, now: float | None = None) -> dict:
    """倒计时 / expired / 四态状态。到期后关联与版本仍可读。"""
    g = _gen(db, gid)
    if g is None:
        return {"ok": False, "error_code": "NOT_FOUND"}
    now = now or time.time()
    exp = g.get("expires_at")
    left = max(0.0, exp - now) if exp else None
    expired = bool(exp and now >= exp)
    state = g.get("storage_state") or "pending"
    if expired and state != "expired" and g["status"] not in ("expired", "failed", "cancelled"):
        _set_status(db, gid, "expired", storage_state="expired",
                    error_code="URL_EXPIRED")
        state = "expired"
    versions = []
    if g.get("item_id"):
        versions = [dict(r) for r in db.query(
            "SELECT id,version_no,origin FROM prompt_versions WHERE item_id=? "
            "ORDER BY version_no DESC", (g["item_id"],))]
    return {"ok": True, "generation_id": gid, "storage_policy": g.get("storage_policy"),
            "storage_state": state, "expires_at": exp,
            "seconds_left": round(left, 1) if left is not None else None,
            "ttl_s": RESULT_TTL_S, "expired": expired,
            "remote_url_redacted": g.get("remote_url") or "",
            "item_id": g.get("item_id"),
            "relations_kept": True,
            "versions": versions,
            "can_transfer": bool(g.get("remote_url")) and state != "local"}


def transfer_now(db, gid: str, *, local_path: str | None = None) -> dict:
    """立即转存：远端 URL → 本地资产 + 写回版本快照。"""
    g = _gen(db, gid)
    if g is None:
        return {"ok": False, "error_code": "NOT_FOUND"}
    if not g.get("remote_url"):
        return {"ok": False, "error_code": "NO_REMOTE_URL",
                "error_message": "没有可转存的结果链接"}
    if local_path and g.get("item_id"):
        r = asset_gallery.register_local_file(
            db, local_path, item_id=g["item_id"], generation_id=gid)
        if r.get("ok"):
            _set_status(db, gid, "succeeded", storage_state="local",
                        asset_id=r["asset"]["id"])
            return {"ok": True, "generation_id": gid, "storage_state": "local",
                    "asset": r["asset"], "version": r["version"]}
        return r
    r = asset_gallery.transfer_to_local(db, g["remote_url"],
                                        item_id=g.get("item_id"), generation_id=gid)
    _set_status(db, gid, "succeeded", storage_state="local_pending")
    return {"ok": True, "generation_id": gid, "storage_state": "local_pending",
            "simulated": r.get("simulated"), "target_path": r.get("target_path"),
            "note": "已发起转存；真机落盘后由下载中心/资产登记回写为 local"}


def list_generations(db, item_id: str | None = None, status: str | None = None,
                     limit: int = 50) -> dict:
    where, args = "WHERE 1=1", []
    if item_id:
        where += " AND item_id=?"
        args.append(item_id)
    if status:
        where += " AND status=?"
        args.append(status)
    rows = db.query(f"SELECT * FROM generations {where} ORDER BY created_at DESC LIMIT ?",
                    tuple(args + [max(1, min(200, limit))]))
    out = []
    for r in rows:
        d = dict(r)
        # URL 永不原样出现在列表里
        if d.get("remote_url"):
            d["remote_url"] = redact_url(d["remote_url"])
        out.append(d)
    return {"items": out, "total": len(out), "policies": list(STORAGE_POLICIES)}


def cancel_generation(db, gid: str) -> dict:
    g = _gen(db, gid)
    if not g:
        return {"ok": False, "error_code": "NOT_FOUND"}
    ok = _set_status(db, gid, "cancelled", error_code="CANCELLED_BY_USER")
    return {"ok": ok, "generation_id": gid,
            "status": _gen(db, gid)["status"] if ok else g["status"]}
