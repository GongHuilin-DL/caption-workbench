"""本地服务接管 + 镜像注册表 API（WP18/WP21）。"""
from __future__ import annotations

import time
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.container import container
from app.services import (
    local_installs,
    runtime_context,
    service_apply,
    service_catalog,
    service_sync,
)
from app.services import mirrors as mirror_svc

router = APIRouter(tags=["services"])


class ModeBody(BaseModel):
    mode: str


class ManageBody(BaseModel):
    action: str
    body: dict[str, Any] = {}


class MirrorProbeBody(BaseModel):
    mirror_id: str


class CustomMirrorBody(BaseModel):
    name: str
    url: str


class StartInstallBody(BaseModel):
    model_path: str | None = None
    port: int | None = None


class ApplyBody(BaseModel):
    model_name: str
    name: str | None = None
    api_key: str | None = None


def _installs_probe() -> dict:
    return local_installs.detect_installs(container.settings, container.db)


def _full_probe() -> dict:
    """当前运行环境 PATH 安装态 → 上卡片服务行 → HTTP 端点探测，一次做全。

    顺序重要：先同步安装态，保证「装了但端口没起」时上卡片也有行可显示；
    再跑 HTTP 探测，成功会把 health 升到 ok。
    """
    installs = _installs_probe()
    sync = service_sync.sync_from_installs(container.db, installs)
    detected = container.local_services.detect()
    # v31：端点探测成功后枚举 /api/tags 或 /v1/models，并逐模型 /api/show、/props
    catalog = service_catalog.refresh(container.db, container.settings)
    return {"detected": detected, "installs": installs, "sync": sync,
            "catalog": catalog, "services": container.local_services.list()}


def _service_payload(detected: dict, installs: dict, sync: dict | None = None,
                     services: list | None = None, catalog: dict | None = None) -> dict:
    return {"services": services if services is not None
            else container.local_services.list(),
            "detected": detected, "installs": installs,
            "catalog": catalog if catalog is not None
                       else {"refresh": service_catalog.summary(container.db),
                             "transport": "cache", "note": "点「重新检测」刷新真机模型目录"},
            "sync": sync or {"synced": [], "count": 0,
                             "runtime": runtime_context.runtime()},
            "runtime": runtime_context.runtime(),
            "applied": service_apply.list_applied(container.db),
            "boundary": local_installs.BOUNDARY}


@router.get("/api/services")
def list_services() -> dict:
    rows = container.local_services.list()
    # 懒探测：从未探测过时才触发一次，避免每个请求都打本机回环
    if not rows or not any(r["last_probe_at"] for r in rows):
        p = _full_probe()
        return _service_payload(p["detected"], p["installs"], p["sync"], p["services"])
    return _service_payload(
        {"detected": [], "degraded": []},
        {"enabled": True, "items": local_installs.list_installs(container.db),
         "boundary": local_installs.BOUNDARY,
         "runtime": runtime_context.runtime()},
        services=rows)


@router.post("/api/services/probe")
def probe_services() -> dict:
    """「重新检测」：当前运行环境的安装态、回环端点、模型目录与能力探测。"""
    p = _full_probe()
    return _service_payload(p["detected"], p["installs"], p["sync"], p["services"],
                            p["catalog"])


@router.get("/api/services/catalog")
def get_catalog() -> dict:
    """只读能力缓存汇总（不触网）。"""
    return service_catalog.summary(container.db)


@router.post("/api/services/catalog/refresh")
def refresh_catalog() -> dict:
    """只刷新模型目录与能力缓存，不动安装态/服务行。"""
    return service_catalog.refresh(container.db, container.settings)


@router.get("/api/services/installs")
def list_installs() -> dict:
    return {"items": local_installs.list_installs(container.db),
            "boundary": local_installs.BOUNDARY}


@router.post("/api/services/installs/probe")
def probe_installs() -> dict:
    return _installs_probe()


@router.post("/api/services/installs/{install_id}/start")
def start_install(install_id: str, body: StartInstallBody) -> dict:
    return local_installs.start_install(container.db, container.settings, install_id,
                                        model_path=body.model_path, port=body.port)


@router.post("/api/services/installs/{install_id}/stop")
def stop_install(install_id: str) -> dict:
    return local_installs.stop_install(container.db, install_id)


@router.put("/api/services/{service_id}/mode")
def set_service_mode(service_id: str, body: ModeBody) -> dict:
    r = container.local_services.set_mode(service_id, body.mode)
    if not r.get("ok") and "服务不存在" not in r.get("reason", ""):
        raise HTTPException(400, r.get("reason", "切换失败"))
    if not r.get("ok"):
        raise HTTPException(404, "服务不存在")
    return r


@router.get("/api/services/{service_id}/models")
def service_models(service_id: str) -> dict:
    """v28：失败返回 200 + 结构化原因，不再把底层异常类名当 404 detail。"""
    r = container.local_services.models(service_id)
    if not r.get("ok"):
        reason = r.get("reason") or "读取失败"
        hint = ("服务未启动或端点不可达：请在下方「本机安装检测」受控启动，"
                "或确认 base_url / 端口；装了但没跑起来也能看到 installed 状态。"
                if reason not in ("服务不存在",) else
                f"本地服务 {service_id} 尚未登记，请先点「重新检测」")
        return {"ok": False, "service": service_id, "reason": reason,
                "error_code": "SERVICE_MODELS_UNAVAILABLE", "hint": hint,
                "models": []}
    return r


@router.get("/api/services/applied")
def list_applied(service_id: str | None = None) -> dict:
    """列出由「应用于工作台」注册的 Provider，供 /services 页显示状态。"""
    return service_apply.list_applied(container.db, service_id)


@router.post("/api/services/{service_id}/apply")
def apply_service_model(service_id: str, body: ApplyBody) -> dict:
    """§4.3：把选中服务/模型注册成 Provider，随后出现在 ② 的模型来源里。"""
    r = service_apply.apply(container.db, service_id=service_id,
                            model_name=body.model_name, name=body.name,
                            api_key=body.api_key)
    if not r["ok"]:
        code = r["error_code"]
        raise HTTPException(404 if code in ("SERVICE_NOT_FOUND", "MODEL_NOT_PROBED") else 400,
                            r["error_message"])
    return r


@router.delete("/api/services/{service_id}/apply/{provider_id}")
def unapply_service_model(service_id: str, provider_id: str) -> dict:
    r = service_apply.unapply(container.db, service_id=service_id,
                              provider_id=provider_id)
    if not r["ok"]:
        raise HTTPException(404 if r["error_code"] == "PROVIDER_NOT_FOUND" else 400,
                            r["error_message"])
    return r


@router.post("/api/services/{service_id}/manage")
def service_manage(service_id: str, body: ManageBody) -> dict:
    r = container.local_services.manage(service_id, body.action, body.body)
    if not r.get("ok") and r.get("reason") == "服务不存在":
        raise HTTPException(404, "服务不存在")
    return r


@router.get("/api/services/mirrors")
def list_mirrors(kind: str | None = None) -> dict:
    rows = mirror_svc.list_mirrors(container.db, kind)
    return {"mirrors": rows, "recommended": "hf-mirror-com",
            "note": "verified=unverified 的条目需真机连通性探测，标 degraded 可换源"}


@router.post("/api/services/mirrors/probe")
def probe_mirror(body: MirrorProbeBody) -> dict:
    return mirror_svc.probe_mirror(container.db, body.mirror_id)


@router.post("/api/services/mirrors/custom")
def add_custom_mirror(body: CustomMirrorBody) -> dict:
    ok, reason = mirror_svc.validate_custom_mirror(body.url)
    if not ok:
        raise HTTPException(400, reason)
    mid = "custom-" + uuid.uuid4().hex[:10]
    container.db.execute(
        "INSERT INTO mirrors(id,kind,name,url,verified,note,enabled,sort_order) "
        "VALUES(?, 'hf_endpoint', ?, ?, 'community', ?, 1, 900)",
        (mid, body.name, body.url.rstrip("/"), "用户自定义；已通过 https/非内网校验"))
    return {"ok": True, "id": mid, "verified": "community", "probe_at": time.time()}
