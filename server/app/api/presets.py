"""参数预设编辑器 API（I4 / WP22）。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.container import container
from app.services import preset_editor

router = APIRouter(tags=["presets"])


class SaveAsBody(BaseModel):
    source_id: str
    name: str
    description: str = ""


class EditBody(BaseModel):
    patch: dict
    reason: str = "edit"


class ApplyBody(BaseModel):
    target: str = "model_configs"
    model_id: str | None = None


class RestoreBody(BaseModel):
    version: int


@router.get("/api/presets")
def list_presets(scope_family: str | None = None,
                 scope_task: str | None = None) -> dict:
    return preset_editor.list_presets(container.db, scope_family, scope_task)


@router.get("/api/presets/{preset_id}")
def get_preset(preset_id: str) -> dict:
    p = preset_editor.get(container.db, preset_id)
    if not p:
        raise HTTPException(404, "preset not found")
    p["versions"] = preset_editor.versions(container.db, preset_id)["items"]
    return p


@router.get("/api/presets/{preset_id}/versions")
def versions(preset_id: str) -> dict:
    return preset_editor.versions(container.db, preset_id)


@router.post("/api/presets/save-as")
def save_as(body: SaveAsBody) -> dict:
    r = preset_editor.save_as(container.db, source_id=body.source_id,
                              name=body.name, description=body.description)
    if not r["ok"]:
        raise HTTPException(409 if r["error_code"] == "NAME_EXISTS" else 404,
                            r["error_message"])
    return r


@router.put("/api/presets/{preset_id}")
def edit(preset_id: str, body: EditBody) -> dict:
    r = preset_editor.edit(container.db, preset_id, body.patch, reason=body.reason)
    if not r["ok"]:
        raise HTTPException(400 if r["error_code"] == "BUILTIN_READONLY" else 404,
                            r.get("error_message", r["error_code"]))
    return r


@router.post("/api/presets/{preset_id}/apply")
def apply(preset_id: str, body: ApplyBody) -> dict:
    r = preset_editor.apply(container.db, preset_id, target=body.target,
                            model_id=body.model_id)
    if not r["ok"]:
        raise HTTPException(404, r["error_code"])
    return r


@router.post("/api/presets/{preset_id}/restore")
def restore(preset_id: str, body: RestoreBody) -> dict:
    r = preset_editor.restore(container.db, preset_id, body.version)
    if not r["ok"]:
        raise HTTPException(404, r["error_code"])
    return r
