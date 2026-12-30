"""下载中心 API（WP21）：创建 / 取消 / 续传 / 进度事件。"""
from __future__ import annotations

import threading

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.container import container

router = APIRouter(tags=["downloads"])


class DownloadBody(BaseModel):
    source_kind: str
    repo_id: str | None = None
    revision: str | None = None
    model_tag: str | None = None
    mirror_id: str | None = None
    endpoint: str | None = None
    allow_patterns: list[str] | None = None
    token_ref: str | None = None
    target_dir: str | None = None


@router.post("/api/services/downloads")
def create_download(body: DownloadBody) -> dict:
    r = container.download_manager.create(body.model_dump())
    if not r.get("ok"):
        raise HTTPException(400, r.get("reason", "创建失败"))
    return r


@router.get("/api/services/downloads")
def list_downloads() -> dict:
    return {"items": container.download_manager.list()}


@router.get("/api/services/downloads/{did}")
def get_download(did: str) -> dict:
    t = container.download_manager.get(did)
    if not t:
        raise HTTPException(404, "download not found")
    return t


@router.delete("/api/services/downloads/{did}")
def cancel_download(did: str) -> dict:
    r = container.download_manager.cancel(did)
    if not r.get("ok"):
        raise HTTPException(400, r.get("reason", "取消失败"))
    return r


@router.post("/api/services/downloads/{did}/resume")
def resume_download(did: str) -> dict:
    r = container.download_manager.resume(did)
    if not r.get("ok"):
        raise HTTPException(400, r.get("reason", "续传失败"))
    return r


@router.post("/api/services/downloads/{did}/start")
def start_download(did: str) -> dict:
    """后台线程执行；注入式回归直接调 DownloadManager 方法，不接受外部代码。"""
    t = container.download_manager.get(did)
    if not t:
        raise HTTPException(404, "download not found")
    if t["status"] not in ("pending", "paused"):
        raise HTTPException(400, f"当前状态 {t['status']} 不可启动")
    mgr = container.download_manager

    def _run():
        if t["source_kind"] == "ollama_library":
            mgr.run_ollama_pull(did)
        else:
            mgr.run_hf_download(did)

    threading.Thread(target=_run, daemon=True, name=f"dl-{did[:8]}").start()
    return {"ok": True, "id": did, "started": True,
            "source_kind": t["source_kind"]}


@router.get("/api/services/downloads/{did}/events")
def download_events(did: str, since_id: int = 0) -> dict:
    rows = container.db.query(
        "SELECT id, type, data_json, created_at FROM events "
        "WHERE topic='download' AND entity_id=? AND id>? ORDER BY id",
        (did, since_id))
    import json
    return {"items": [{"id": r["id"], "type": r["type"],
                       "data": json.loads(r["data_json"] or "{}"),
                       "created_at": r["created_at"]} for r in rows]}
