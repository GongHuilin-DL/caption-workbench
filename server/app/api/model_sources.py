"""工作台 ② 四类来源与云端/本地 API 视觉反推（design-v2 §5.1 / §5.4）。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.container import container
from app.services import model_sources, provider_vision

router = APIRouter(tags=["model-sources"])


def _manifests() -> dict:
    return container.worker_manager.registry.scan()


class SerializeBody(BaseModel):
    source_id: str
    params: dict = {}
    extensions: dict = {}


class RunBody(BaseModel):
    source_id: str
    image_paths: list[str] = []
    video_path: str | None = None
    extract: dict = {}
    item_id: str | None = None
    instruction: str = ""
    params: dict = {}
    extensions: dict = {}
    # v35：多帧推理文本 → 文本 LLM → 最终视频描述（可选，默认关闭）
    finalize: bool = False
    finalize_provider_id: str | None = None
    finalize_instruction: str = ""


@router.get("/api/model-sources")
def list_sources() -> dict:
    return model_sources.list_sources(container.db, _manifests())


@router.get("/api/model-sources/explain")
def explain_sources() -> dict:
    """② 下拉计数与模型名的来源说明（只读 DB/manifest，不触网）。"""
    return model_sources.explain(container.db, _manifests())


@router.post("/api/model-sources/serialize")
def serialize(body: SerializeBody) -> dict:
    r = model_sources.serialize(container.db, body.source_id, body.params,
                                body.extensions, _manifests())
    if not r["ok"]:
        raise HTTPException(404, r["error_message"])
    return r


@router.post("/api/model-sources/vision/run")
def run(body: RunBody) -> dict:
    return provider_vision.run_vision(
        container.db, container.provider_registry, source_id=body.source_id,
        image_paths=body.image_paths, video_path=body.video_path,
        extract=body.extract, item_id=body.item_id, instruction=body.instruction,
        params=body.params, extensions=body.extensions,
        manifests=_manifests(), settings=container.settings,
        finalize=body.finalize, finalize_provider_id=body.finalize_provider_id,
        finalize_instruction=body.finalize_instruction)


class SegmentRunBody(RunBody):
    segment_seconds: float = 30.0
    merge_provider_id: str | None = None
    max_segments: int = 8


@router.post("/api/model-sources/vision/run-segmented")
def run_segmented(body: SegmentRunBody) -> dict:
    """v31：长视频 API 反推的分段局部描述 → 文本 LLM 归并。"""
    if not body.video_path:
        return {"ok": False, "error_code": "VIDEO_PATH_REQUIRED",
                "error_message": "分段 API 反推需要 video_path"}
    return provider_vision.run_segmented_vision(
        container.db, container.provider_registry, source_id=body.source_id,
        video_path=body.video_path, extract=body.extract, item_id=body.item_id,
        instruction=body.instruction, params=body.params,
        extensions=body.extensions, manifests=_manifests(), settings=container.settings,
        segment_seconds=body.segment_seconds,
        merge_provider_id=body.merge_provider_id,
        finalize=body.finalize, finalize_provider_id=body.finalize_provider_id,
        finalize_instruction=body.finalize_instruction,
        max_segments=max(1, min(8, body.max_segments)))


@router.get("/api/model-sources/vision/history")
def history(limit: int = 50) -> dict:
    return provider_vision.history(container.db, limit)
