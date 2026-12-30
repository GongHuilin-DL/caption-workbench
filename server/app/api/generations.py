"""生成链路 API（I4 / WP11、WP12、WP22）。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.container import container
from app.services import generation_service as gs
from app.services.events import emit

router = APIRouter(tags=["generations"])


class SourceBody(BaseModel):
    item_id: str
    layer: str = "rendered"
    version_id: str | None = None


class TranslateBody(SourceBody):
    target_lang: str = "zh-CN"
    provider_id: str | None = None


class LlmBody(SourceBody):
    instruction_key: str = "polish"
    provider_id: str | None = None


class AsyncBody(BaseModel):
    item_id: str
    provider_id: str
    prompt: str
    params: dict = {}
    storage_policy: str = "always_local"
    target_template_id: str | None = None
    dedupe_key: str | None = None


class TransferBody(BaseModel):
    local_path: str | None = None


def _need_item(item_id: str) -> None:
    if not container.db.query("SELECT 1 FROM items WHERE id=?", (item_id,)):
        raise HTTPException(404, "item not found")


@router.get("/api/generations")
def list_generations(item_id: str | None = None, status: str | None = None,
                     limit: int = 50) -> dict:
    return gs.list_generations(container.db, item_id, status, limit)


@router.get("/api/generations/policies")
def policies() -> dict:
    return {"policies": list(gs.STORAGE_POLICIES),
            "terminal": list(gs.TERMINAL),
            "poll_interval_s": 15, "result_ttl_s": 24 * 3600}


@router.get("/api/generations/{gid}")
def get_generation(gid: str) -> dict:
    g = gs._gen(container.db, gid)
    if not g:
        raise HTTPException(404, "generation not found")
    if g.get("remote_url"):
        from app.providers.adapters.async_task import redact_url
        g["remote_url"] = redact_url(g["remote_url"])
    return {"generation": g, "storage": gs.storage_view(container.db, gid)}


@router.get("/api/items/{item_id}/sources")
def sources(item_id: str) -> dict:
    _need_item(item_id)
    return gs.source_selector(container.db, item_id)


@router.get("/api/items/{item_id}/sources/resolve")
def resolve(item_id: str, layer: str = "rendered",
            version_id: str | None = None) -> dict:
    _need_item(item_id)
    return gs.resolve_source(container.db, item_id, layer, version_id)


@router.post("/api/generations/copy")
def copy_gen(body: SourceBody) -> dict:
    _need_item(body.item_id)
    r = gs.copy_generation(container.db, item_id=body.item_id, layer=body.layer,
                           version_id=body.version_id)
    emit(container.db, "generation", r.get("generation_id", ""), "generation_created",
         {"kind": "copy", "item_id": body.item_id, "ok": r.get("ok")})
    return r


@router.post("/api/generations/translate")
def translate_gen(body: TranslateBody) -> dict:
    _need_item(body.item_id)
    return gs.translate_generation(container.db, container.provider_registry,
                                   item_id=body.item_id,
                                   target_lang=body.target_lang, layer=body.layer,
                                   provider_id=body.provider_id)


@router.post("/api/generations/llm")
def llm_gen(body: LlmBody) -> dict:
    _need_item(body.item_id)
    return gs.llm_generation(container.db, container.provider_registry,
                             item_id=body.item_id,
                             instruction_key=body.instruction_key,
                             layer=body.layer, provider_id=body.provider_id)


@router.post("/api/generations/async")
def async_gen(body: AsyncBody) -> dict:
    _need_item(body.item_id)
    if body.storage_policy not in gs.STORAGE_POLICIES:
        raise HTTPException(400, f"storage_policy 必须是 {gs.STORAGE_POLICIES}")
    r = gs.submit_async(container.db, container.provider_registry,
                        item_id=body.item_id, provider_id=body.provider_id,
                        prompt=body.prompt, params=body.params,
                        storage_policy=body.storage_policy,
                        target_template_id=body.target_template_id,
                        dedupe_key=body.dedupe_key)
    emit(container.db, "generation", r.get("generation_id", ""), "async_task_submitted",
         {"reused": r.get("reused"), "item_id": body.item_id, "ok": r.get("ok"),
          "remote_task_id": r.get("remote_task_id")})
    return r


@router.post("/api/generations/{gid}/poll")
def poll_gen(gid: str) -> dict:
    return gs.poll_generation(container.db, container.provider_registry, gid)


@router.get("/api/generations/{gid}/storage")
def storage(gid: str) -> dict:
    return gs.storage_view(container.db, gid)


@router.post("/api/generations/{gid}/transfer")
def transfer(gid: str, body: TransferBody) -> dict:
    r = gs.transfer_now(container.db, gid, local_path=body.local_path)
    if r.get("ok"):
        emit(container.db, "generation", gid, "generation_transferred",
             {"storage_state": r.get("storage_state")})
    return r


@router.post("/api/generations/{gid}/cancel")
def cancel(gid: str) -> dict:
    return gs.cancel_generation(container.db, gid)
