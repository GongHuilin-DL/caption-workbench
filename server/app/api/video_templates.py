"""视频目标风格模板 API（I4 / WP20）。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services import video_templates as vt

router = APIRouter(tags=["video-templates"])


class RenderBody(BaseModel):
    template_id: str
    raw: str = ""
    fields: dict = {}
    mode: str = "strict_template"


class FourWayBody(BaseModel):
    raw: str = ""
    fields: dict = {}


class RefBody(BaseModel):
    template_id: str
    references: list[str] = []
    upload_order: list[str] | None = None


class BracketBody(BaseModel):
    template_id: str = "hailuo_director"
    text: str = ""


@router.get("/api/video-templates")
def list_video_templates() -> dict:
    return {"items": vt.VIDEO_IDS, "total": len(vt.VIDEO_IDS),
            "shot_motion": [t["id"] for t in vt.SHOT_MOTION_IDS],
            "four_ways": vt.FOUR_WAYS,
            "field_map": vt.SHOT_MOTION_FIELD_MAP}


@router.get("/api/video-templates/wordbooks")
def wordbooks() -> dict:
    return {"wordbooks": {tid: vt.camera_wordbook(tid) for tid in vt.VIDEO_IDS}}


@router.get("/api/video-templates/{template_id}")
def get(template_id: str) -> dict:
    if template_id not in vt.VIDEO_IDS:
        raise HTTPException(404, "video template not found")
    return {"template_id": template_id, "wordbook": vt.camera_wordbook(template_id),
            "audio": vt.filter_audio(template_id, "测试声音"),
            "field_map": vt.SHOT_MOTION_FIELD_MAP}


@router.post("/api/video-templates/render")
def render(body: RenderBody) -> dict:
    n = vt.normalize_video_reverse(body.raw, body.fields)
    r = vt.render_video_template(body.template_id, n, body.mode)
    if not r.get("ok"):
        raise HTTPException(400, r.get("error_message"))
    return r


@router.post("/api/video-templates/four-ways")
def four_ways(body: FourWayBody) -> dict:
    return vt.render_four_ways(body.raw, body.fields)


@router.post("/api/video-templates/validate-references")
def validate_refs(body: RefBody) -> dict:
    return vt.validate_reference_order(body.template_id, body.references,
                                       body.upload_order)


@router.post("/api/video-templates/validate-brackets")
def validate_brackets(body: BracketBody) -> dict:
    return vt.validate_brackets(body.template_id, body.text)
