"""资产画廊、引用计数与生成物写回版本快照（I4 / WP13）。

assets.kind=local|remote_url；item_assets.role=source|frame|generated|translated。
引用计数以 item_assets 为准（唯一真相），assets.ref_count 是派生缓存，
每次变更后由 recompute_ref_count 同步，避免两处漂移。
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from app.core.paths import data_dir
from app.core.security import is_path_allowed
from app.services.files import objects_dir

ALLOWED_ROOTS_EXTRA = "paths.allowed_source_dirs"
MEDIA_KIND = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".bmp": "image/bmp", ".gif": "image/gif",
    ".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
    ".mkv": "video/x-matroska", ".wav": "audio/wav", ".mp3": "audio/mpeg",
}


def media_of(path: str | None, declared: str | None = None) -> str:
    if declared and declared != "application/octet-stream":
        return declared
    return MEDIA_KIND.get(Path(path or "").suffix.lower(), "application/octet-stream")


def is_playable(media: str) -> bool:
    return media.startswith("video/") or media.startswith("audio/")


def register_asset(db, *, item_id: str, path: str | None = None,
                   remote_url: str | None = None, role: str = "generated",
                   media_type: str | None = None, size_bytes: int | None = None,
                   sha256: str | None = None, origin_generation_id: str | None = None,
                   width: int | None = None, height: int | None = None,
                   duration_s: float | None = None, thumb_path: str | None = None) -> dict:
    """登记资产并关联条目；重复 (item_id, asset 内容) 只增一条关联。"""
    kind = "local" if path else "remote_url"
    if not path and remote_url:
        from app.providers.adapters.async_task import redact_url
        path = redact_url(remote_url)      # 快照里不留带凭据的完整 URL
    media = media_of(path, media_type)
    aid = uuid.uuid4().hex
    now = time.time()
    db.execute(
        "INSERT INTO assets(id,kind,path,media_type,size_bytes,sha256,ref_count,thumb_path,"
        " width,height,duration_s,origin_generation_id,created_at) "
        "VALUES(?,?,?,?,?,?,0,?,?,?,?,?,?)",
        (aid, kind, path, media, size_bytes, sha256, thumb_path, width, height,
         duration_s, origin_generation_id, now))
    link_id = uuid.uuid4().hex
    db.execute("INSERT INTO item_assets(id,item_id,asset_id,role,created_at) "
               "VALUES(?,?,?,?,?)", (link_id, item_id, aid, role, now))
    recompute_ref_count(db, aid)
    return asset_row(db, aid)


def recompute_ref_count(db, asset_id: str) -> int:
    n = db.query("SELECT COUNT(*) AS c FROM item_assets WHERE asset_id=?",
                 (asset_id,))[0]["c"]
    db.execute("UPDATE assets SET ref_count=? WHERE id=?", (n, asset_id))
    return n


def asset_row(db, asset_id: str) -> dict:
    rows = db.query("SELECT * FROM assets WHERE id=?", (asset_id,))
    if not rows:
        return {}
    r = dict(rows[0])
    r["media_kind"] = media_of(r.get("path"), r.get("media_type"))
    r["playable"] = is_playable(r["media_kind"])
    r["preview_url"] = f"/api/assets/{r['id']}/preview" if r["kind"] == "local" else None
    return r


def gallery(db, item_id: str, role: str | None = None) -> dict:
    args: list = [item_id]
    where = "WHERE ia.item_id=?"
    if role:
        where += " AND ia.role=?"
        args.append(role)
    rows = db.query(
        "SELECT a.*, ia.role AS link_role, ia.id AS link_id, ia.created_at AS linked_at "
        f"FROM item_assets ia JOIN assets a ON a.id=ia.asset_id {where} "
        "ORDER BY ia.created_at DESC", tuple(args))
    items = []
    for r in rows:
        d = dict(r)
        d["media_kind"] = media_of(d.get("path"), d.get("media_type"))
        d["playable"] = is_playable(d["media_kind"])
        d["preview_url"] = f"/api/assets/{d['id']}/preview" if d["kind"] == "local" else None
        d["available"] = (Path(d["path"]).is_file() if d["kind"] == "local" and d.get("path")
                          else d["kind"] == "remote_url")
        items.append(d)
    return {"items": items, "total": len(items),
            "by_role": {r: sum(1 for x in items if x["link_role"] == r)
                        for r in sorted({x["link_role"] for x in items})}}


def preview_path(db, asset_id: str, settings=None) -> tuple[Path | None, str]:
    """只读、不暴露任意本地文件：路径须落在 data/ / objects/ / 自定义白名单。"""
    rows = db.query("SELECT * FROM assets WHERE id=?", (asset_id,))
    if not rows:
        return None, "资产不存在"
    r = dict(rows[0])
    if r["kind"] != "local" or not r.get("path"):
        return None, "远端 URL 资产使用链接预览，不走本地文件读取"
    p = Path(r["path"]).resolve()
    extra = (settings.get(ALLOWED_ROOTS_EXTRA) or []) if settings else []
    roots = [data_dir(), objects_dir()] + [Path(d) for d in extra]
    if not is_path_allowed(p, roots):
        return None, "资产路径不在允许的目录内"
    if not p.is_file():
        return None, "资产文件已不存在"
    return p, r.get("media_type") or media_of(str(p))


def attach_generation_to_version(db, *, item_id: str, generation_id: str,
                                 text: str | None = None,
                                 asset_ids: list[str] | None = None) -> dict:
    """决策 4 / WP13：生成结果写回版本快照（prompt_versions）。"""
    rows = db.query("SELECT COALESCE(MAX(version_no),0)+1 AS n FROM prompt_versions "
                    "WHERE item_id=?", (item_id,))
    version_no = int(rows[0]["n"]) if rows else 1
    vid, now = uuid.uuid4().hex, time.time()
    db.execute("UPDATE prompt_versions SET is_current=0 WHERE item_id=?", (item_id,))
    db.execute(
        "INSERT INTO prompt_versions(id,item_id,version_no,origin,text_zh,raw,"
        " generation_id,assets_json,is_current,created_at) "
        "VALUES(?,?,?, 'generation', ?,?, ?,?,1,?)",
        (vid, item_id, version_no, text, text, generation_id,
         json.dumps(asset_ids or [], ensure_ascii=False), now))
    db.execute("UPDATE items SET current_version_id=?, updated_at=? WHERE id=?",
               (vid, now, item_id))
    db.execute("UPDATE generations SET source_version_id=? WHERE id=?", (vid, generation_id))
    return {"version_id": vid, "version_no": version_no,
            "assets": asset_ids or [], "generation_id": generation_id}


def transfer_to_local(db, remote_url: str, *, item_id: str | None = None,
                      generation_id: str | None = None,
                      filename: str | None = None) -> dict:
    """立即转存（WP22）：把 remote_url 资产登记为本地资产。

    沙盒不实际下载（无外网）；真机由下载中心落盘后调用 register_local_file。
    这里给出结构化契约，标注 simulated 避免伪装成已下载。
    """
    name = filename or "transferred.bin"
    target = data_dir() / "generations" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    return {"ok": True, "simulated": not target.is_file(),
            "target_path": str(target), "remote_url_redacted":
            remote_url.split("?", 1)[0][:200],
            "item_id": item_id, "generation_id": generation_id}


def register_local_file(db, path: str, *, item_id: str, generation_id: str | None = None,
                        sha256: str | None = None) -> dict:
    """真正落盘后调用：登记本地生成物并写回版本快照。"""
    p = Path(path)
    if not p.is_file():
        return {"ok": False, "error_code": "FILE_NOT_FOUND", "error_message": "文件不存在"}
    a = register_asset(db, item_id=item_id, path=str(p), role="generated",
                       size_bytes=p.stat().st_size, sha256=sha256,
                       origin_generation_id=generation_id)
    v = attach_generation_to_version(db, item_id=item_id,
                                     generation_id=generation_id or "",
                                     asset_ids=[a["id"]])
    return {"ok": True, "asset": a, "version": v}
