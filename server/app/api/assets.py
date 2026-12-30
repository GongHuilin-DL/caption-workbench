"""资产画廊 API（I4 / WP13）。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.core.container import container
from app.services import asset_gallery

router = APIRouter(tags=["assets"])


class RegisterBody(BaseModel):
    item_id: str
    path: str | None = None
    remote_url: str | None = None
    role: str = "generated"
    generation_id: str | None = None


@router.get("/api/items/{item_id}/assets")
def item_assets(item_id: str, role: str | None = None) -> dict:
    if not container.db.query("SELECT 1 FROM items WHERE id=?", (item_id,)):
        raise HTTPException(404, "item not found")
    return asset_gallery.gallery(container.db, item_id, role)


@router.post("/api/assets")
def register(body: RegisterBody) -> dict:
    if not container.db.query("SELECT 1 FROM items WHERE id=?", (body.item_id,)):
        raise HTTPException(404, "item not found")
    if not body.path and not body.remote_url:
        raise HTTPException(400, "需要 path 或 remote_url")
    a = asset_gallery.register_asset(
        container.db, item_id=body.item_id, path=body.path,
        remote_url=body.remote_url, role=body.role,
        origin_generation_id=body.generation_id)
    if body.generation_id:
        container.db.execute("UPDATE generations SET asset_id=? WHERE id=?",
                            (a["id"], body.generation_id))
    return a


@router.get("/api/assets/{asset_id}")
def get_asset(asset_id: str) -> dict:
    a = asset_gallery.asset_row(container.db, asset_id)
    if not a:
        raise HTTPException(404, "asset not found")
    return a


@router.get("/api/assets/{asset_id}/preview")
def preview(asset_id: str):
    p, media = asset_gallery.preview_path(container.db, asset_id, container.settings)
    if p is None:
        raise HTTPException(404, media)
    return FileResponse(str(p), media_type=media,
                        headers={"Cache-Control": "private, max-age=300"})
