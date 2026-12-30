from __future__ import annotations

import json
import mimetypes
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.core.container import container
from app.core.paths import data_dir
from app.core.security import is_path_allowed
from app.services.files import object_digest_of, objects_dir, thumb_path

router = APIRouter(tags=["items"])


def _d(row) -> dict:
    return dict(row)


def _guess_media(path: Path, name: str) -> str:
    """对象文件名是 sha256 digest（无扩展名），需按文件头嗅探。

    上传链路的 objects/<xx>/<digest> 没有后缀，mimetypes 会返回 None；
    若直接回 application/octet-stream，浏览器 <img> 不一定渲染。
    """
    mt = mimetypes.guess_type(name)[0]
    if mt:
        return mt
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError:
        return "application/octet-stream"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:2] == b"BM":
        return "image/bmp"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return "application/octet-stream"


def _image_status(item_id: str) -> dict:
    """v17：解析条目源图是否可展示。

    只读、不暴露任意本地文件：允许根与创建任务的白名单完全一致
    （data/ + objects/ + paths.allowed_source_dirs），symlink 模式下
    resolve() 后的真实目标也必须落在这些根内。
    """
    rows = container.db.query("SELECT source_ref FROM items WHERE id=?", (item_id,))
    if not rows:
        raise HTTPException(404, "item not found")
    ref = rows[0]["source_ref"]
    base = {"url": f"/api/items/{item_id}/image",
            "thumb_url": f"/api/items/{item_id}/image?thumb=1",
            "filename": Path(ref).name if ref else "",
            "size_bytes": None, "media_type": "application/octet-stream",
            "available": False}
    if not ref:
        return {**base, "reason": "该条目没有源图引用"}
    try:
        p = Path(ref).resolve()
    except OSError as e:
        return {**base, "reason": f"源文件路径无法解析：{e}"}
    extra = container.settings.get("paths.allowed_source_dirs") or []
    allowed = [data_dir(), objects_dir()] + [Path(d) for d in extra]
    if not is_path_allowed(p, allowed):
        return {**base, "reason": "源图不在允许的目录内（或为 mock 占位引用），出于安全不展示"}
    if not p.is_file():
        return {**base, "reason":
                f"源文件已不存在：{p.name}（可能已被删除、移动或符号链接断开）"}
    try:
        st = p.stat()
        size = st.st_size
    except OSError:
        size = None
    return {**base, "available": True, "size_bytes": size,
            "media_type": _guess_media(p, p.name), "_path": p}


@router.get("/api/items/{item_id}/image-status")
async def item_image_status(item_id: str) -> dict:
    s = _image_status(item_id)
    s.pop("_path", None)
    s.pop("_thumb", None)
    return s


@router.get("/api/items/{item_id}/image")
async def item_image(item_id: str, thumb: bool = False):
    s = _image_status(item_id)
    p: Path | None = s.get("_path")
    if p is None:
        raise HTTPException(404, s.get("reason") or "源图不可用")
    serve = p
    media = s["media_type"]
    if thumb:
        digest = object_digest_of(str(p))
        if digest:
            tp = thumb_path(digest)
            if tp.is_file():
                serve, media = tp, "image/jpeg"
    return FileResponse(str(serve), media_type=media,
                        headers={"Cache-Control": "private, max-age=300"})


@router.get("/api/items/{item_id}")
async def get_item(item_id: str) -> dict:
    rows = container.db.query("SELECT * FROM items WHERE id=?", (item_id,))
    if not rows:
        raise HTTPException(404, "item not found")
    item = _d(rows[0])
    trow = container.db.query(
        "SELECT id, model_id, kind, status, backend, seed, created_at "
        "FROM tasks WHERE id=?",
        (item["task_id"],),
    )
    task = _d(trow[0]) if trow else None
    versions = []
    for r in container.db.query(
        "SELECT * FROM prompt_versions WHERE item_id=? ORDER BY version_no DESC",
        (item_id,),
    ):
        v = _d(r)
        try:
            v["params"] = json.loads(v["params_json"] or "null")
        except Exception:
            v["params"] = None
        try:
            v["tags"] = json.loads(v["tags_json"]) if v["tags_json"] else None
        except Exception:
            v["tags"] = None
        v.pop("params_json", None)
        v.pop("tags_json", None)
        versions.append(v)
    return {"item": item, "task": task, "versions": versions}
