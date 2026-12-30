"""SSE 事件写入 + 惰性保留清理（C 级遗留：events 清理）。

事件表会被 SSE 客户端用作可续传日志（since_id），所以清理只按 id 裁掉
足够老的行，不做 VACUUM、不重置自增 id，续传语义保持不变。
"""
import json
import time

_DEFAULT_RETENTION = 5000
_CLEANUP_EVERY = 100          # 每 N 次 emit 检查一次，避免逐条 DELETE
_count = 0


def retention_rows(db) -> int:
    """从 app_settings 读 system.event_retention；异常/非法值回落默认值。"""
    try:
        rows = db.query("SELECT value_json FROM app_settings WHERE key = ?", ("app",))
        if rows:
            v = json.loads(rows[0]["value_json"]).get("system", {}).get("event_retention")
            if isinstance(v, int) and v > 0:
                return v
    except Exception:
        pass
    return _DEFAULT_RETENTION


def prune_events(db, keep: int | None = None) -> int:
    """只保留最近 keep 条事件，返回删除行数。"""
    keep = keep if keep is not None else retention_rows(db)
    rows = db.query("SELECT MAX(id) AS m FROM events")
    m = rows[0]["m"] if rows else None
    if not m:
        return 0
    cutoff = m - keep
    if cutoff <= 0:
        return 0
    return db.execute("DELETE FROM events WHERE id <= ?", (cutoff,)).rowcount


def emit(db, topic: str, entity_id: str | None, etype: str, data: dict | None = None) -> None:
    global _count
    db.execute(
        "INSERT INTO events(topic, entity_id, type, data_json, created_at) VALUES(?,?,?,?,?)",
        (topic, entity_id, etype, json.dumps(data or {}, ensure_ascii=False), time.time()),
    )
    _count += 1
    if _count % _CLEANUP_EVERY == 0:
        try:
            prune_events(db)
        except Exception:
            pass        # 清理失败绝不影响事件写入
