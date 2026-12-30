"""Provider 配置 API（WP3/WP4）。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.container import container
from app.providers.presets import presets_payload
from app.providers.probe import connectivity_test
from app.services.translation import translate_text

router = APIRouter(tags=["providers"])


class ProviderBody(BaseModel):
    name: str
    kind: str = "llm"
    adapter: str = "openai_compat"
    base_url: str = ""
    model_id: str = ""
    capabilities: dict[str, Any] | None = None
    proxy_override: dict[str, Any] | None = None
    secret_ref: str | None = None
    enabled: bool = True
    preset_id: str | None = None
    note: str = ""
    api_key: str | None = None


class ProviderPatch(BaseModel):
    patch: dict[str, Any]


class TranslateBody(BaseModel):
    text: str
    target_lang: str = "zh-CN"
    provider_id: str | None = None
    llm_provider_id: str | None = None
    item_id: str | None = None


def _reg():
    return container.provider_registry


@router.get("/api/providers/presets")
def get_presets() -> dict:
    return presets_payload()


@router.get("/api/providers/export")
def export_providers() -> dict:
    return _reg().export_config()


@router.post("/api/providers/import")
def import_providers(body: dict) -> dict:
    return _reg().import_config(body)


@router.post("/api/translate")
def translate(body: TranslateBody) -> dict:
    return translate_text(container.db, _reg(), body.text, body.target_lang,
                          body.provider_id, body.llm_provider_id, body.item_id)


@router.get("/api/providers")
def list_providers() -> list[dict]:
    return _reg().list()


@router.post("/api/providers")
def create_provider(body: ProviderBody) -> dict:
    if body.kind not in ("llm", "translate", "vision", "image_gen", "video_gen"):
        raise HTTPException(400, "kind 不合法")
    pid = _reg().create(body.model_dump())
    return {"id": pid}


@router.get("/api/providers/{provider_id}")
def get_provider(provider_id: str) -> dict:
    rows = [p for p in _reg().list() if p["id"] == provider_id]
    if not rows:
        raise HTTPException(404, "provider not found")
    return rows[0]


@router.put("/api/providers/{provider_id}")
def update_provider(provider_id: str, body: ProviderPatch) -> dict:
    if not _reg().update(provider_id, body.patch):
        raise HTTPException(404, "provider not found")
    return get_provider(provider_id)


@router.delete("/api/providers/{provider_id}")
def delete_provider(provider_id: str) -> dict:
    if not _reg().delete(provider_id):
        raise HTTPException(404, "provider not found")
    return {"deleted": provider_id}


@router.post("/api/providers/{provider_id}/test")
def test_provider(provider_id: str) -> dict:
    spec = _reg().get(provider_id)
    if not spec:
        raise HTTPException(404, "provider not found")
    return connectivity_test(spec, _reg().secret(provider_id))
