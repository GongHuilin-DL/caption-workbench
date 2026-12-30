from __future__ import annotations

import json
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.container import container
from app.scheduler.worker_manager import MOCK_MODELS
from app.services.events import emit
from app.workers.spawn import resolve_conda_env_name

router = APIRouter(tags=["models"])


@router.get("/api/models")
async def list_models() -> dict:
    reg = container.worker_manager.registry
    manifests = reg.scan()
    out: list[dict] = []
    for r in container.db.query("SELECT * FROM model_configs ORDER BY model_id"):
        d = dict(r)
        m = manifests.get(r["model_id"])
        # v25 修复：把 manifest 的输入模式/视频能力随列表返回，
        # 否则前端视频面板过滤 m.manifest.video.supported 永远为空。
        raw = (m.raw if m else None) or {}
        video = raw.get("video") or {}
        input_mode = raw.get("input_mode") or []
        if isinstance(input_mode, str):
            input_mode = [input_mode]
        d["manifest"] = ({"category": m.category, "hf_repo": m.hf_repo,
                          "max_batch": m.max_batch,
                          "preferred_backend": m.preferred_backend,
                          "conda_env_name": resolve_conda_env_name(
                              r["model_id"], m.conda_env_name),
                          "input_mode": list(input_mode),
                          "video": {"supported": bool(video.get("supported") or
                                                      "video_frames" in input_mode),
                                    "max_frames": int(video.get("max_frames") or 8),
                                    "fps": float(video.get("fps") or 1.0),
                                    "max_pixels": int(video.get("max_pixels") or 401408)}} if m else None)
        spec_mock = MOCK_MODELS.get(r["model_id"])
        d["mock_behavior"] = spec_mock.behavior if spec_mock else None
        mw = container.worker_manager.workers.get(r["model_id"])
        d["alive"] = bool(mw and mw.client and mw.client.is_alive)
        out.append(d)
    return {"models": out, "manifest_errors": reg.errors}


@router.get("/api/models/{model_id}/schemas")
async def get_model_schemas(model_id: str) -> dict:
    m = container.worker_manager.registry.get(model_id)
    if m is None:
        raise HTTPException(404, f"未知模型：{model_id}")
    base = m.manifest_path.parent

    def load(name: str):
        f = base / name
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None

    return {"params": load("params.schema.json"),
            "decode": load("decode.schema.json"),
            "output": load("output.schema.json")}


class ModelConfigBody(BaseModel):
    user_params: dict = {}


@router.post("/api/models/{model_id}/config")
async def set_model_config(model_id: str, body: ModelConfigBody) -> dict:
    """设置模型级用户配置（载入参数 + 默认参数覆盖）。

    保留键：model_path（离线预量化目录）、hf_repo（权重来源覆盖）。
    生效时机：worker 卸载后重新加载；推理参数仍以任务提交参数为最高优先级。
    """
    row = container.db.query(
        "SELECT user_params_json FROM model_configs WHERE model_id=?", (model_id,))
    if not row:
        raise HTTPException(404, f"未知模型：{model_id}")

    m = container.worker_manager.registry.get(model_id)
    if m is not None:
        allowed = set(m.defaults["params"]) | set(m.defaults["decode"]) | {"system_prompt"}
        matrix = (m.raw.get("backends", {}) or {}).get("params_matrix", {}) or {}
        allowed |= set(matrix.get(m.preferred_backend, {}).get("supported_params", []))
        allowed |= {"model_path", "hf_repo"}
        unknown = set(body.user_params) - allowed
        if unknown:
            raise HTTPException(400, f"不支持的配置项：{sorted(unknown)}")

    current: dict = {}
    if row[0]["user_params_json"]:
        try:
            current = json.loads(row[0]["user_params_json"])
        except Exception:
            current = {}
    current.update(body.user_params)
    container.db.execute(
        "UPDATE model_configs SET user_params_json=?, updated_at=? WHERE model_id=?",
        (json.dumps(current, ensure_ascii=False), time.time(), model_id),
    )
    emit(container.db, "model", model_id, "model_config_updated",
         {"keys": list(body.user_params.keys())})
    mw = container.worker_manager.workers.get(model_id)
    return {"model_id": model_id, "user_params": current,
            "note": "已加载的模型需卸载后重新加载才生效" if (mw and mw.client) else None}


@router.post("/api/models/{model_id}/load")
async def load_model(model_id: str) -> dict:
    try:
        await container.worker_manager.ensure_loaded(model_id)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(503, f"加载失败：{e}")
    return {"model_id": model_id,
            "state": container.worker_manager.workers[model_id].state}


@router.post("/api/models/{model_id}/unload")
async def unload_model(model_id: str) -> dict:
    await container.worker_manager.unload(model_id, reason="manual")
    return {"model_id": model_id, "state": "unloaded"}
