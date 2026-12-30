"""翻译服务（WP4）：云翻译 Provider 优先，无 Key / 离线时 LLM 兜底。

不安装本地 LibreTranslate；结果写 generations 并进版本快照链路（决策 4）。
"""
from __future__ import annotations

import time
import uuid


def _pick(db, kind: str, provider_id: str | None):
    if provider_id:
        rows = db.query("SELECT * FROM providers WHERE id=? AND enabled=1", (provider_id,))
    else:
        rows = db.query("SELECT * FROM providers WHERE kind=? AND enabled=1 ORDER BY created_at",
                        (kind,))
    return dict(rows[0]) if rows else None


def translate_text(db, registry, text: str, target_lang: str = "zh-CN",
                   provider_id: str | None = None,
                   llm_provider_id: str | None = None,
                   item_id: str | None = None) -> dict:
    """返回 {ok, text, provider_id, mode, degraded, generation_id, error_code}。"""
    gid = uuid.uuid4().hex
    now = time.time()
    db.execute(
        "INSERT INTO generations(id,item_id,kind,provider_id,status,created_at,updated_at) "
        "VALUES(?,?, 'translate', ?, 'running', ?, ?)",
        (gid, item_id, provider_id or "", now, now))

    row = _pick(db, "translate", provider_id)
    mode = "cloud_translate"
    llm_fallback = False
    if row is None or registry.secret(row["id"]) is None:
        llm_fallback = True
        mode = "llm_fallback"
        row = _pick(db, "llm", llm_provider_id)
    if row is None:
        db.execute("UPDATE generations SET status='failed', error_code='NO_PROVIDER', "
                   "updated_at=?, finished_at=? WHERE id=?",
                   (time.time(), time.time(), gid))
        return {"ok": False, "generation_id": gid, "mode": mode,
                "error_code": "NO_PROVIDER",
                "error_message": "无可用云翻译 Provider，且没有可兜底的 LLM Provider",
                "degraded": llm_fallback}

    adapter = registry.adapter(row["id"])
    key = registry.secret(row["id"])
    result = adapter.translate(text, target_lang, key) if adapter else None
    ok = bool(result and result.ok)
    out_text = ""
    if ok:
        out_text = str((result.data or {}).get("text") or "")
        # LLM 兜底走 chat 时返回 response，需从常见结构里取文本
        if not out_text and isinstance((result.data or {}).get("response"), dict):
            resp = result.data["response"]
            try:
                out_text = resp["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError):
                out_text = resp.get("message", {}).get("content", "") \
                    if isinstance(resp.get("message"), dict) else ""
    db.execute(
        "UPDATE generations SET status=?, provider_id=?, error_code=?, error_detail=?, "
        "updated_at=?, finished_at=? WHERE id=?",
        ("succeeded" if ok else "failed", row["id"],
         None if ok else (result.error_code if result else "NO_ADAPTER"),
         None if ok else (result.error_message if result else "Adapter 不可用"),
         time.time(), time.time(), gid))
    return {"ok": ok, "text": out_text, "generation_id": gid,
            "provider_id": row["id"], "mode": mode, "degraded": llm_fallback,
            "error_code": None if ok else (result.error_code if result else "NO_ADAPTER")}
