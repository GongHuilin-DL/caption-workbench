"""工作台 ② 四类来源（design-v2 §5.1）与 §5.4 提交契约。

来源：integrated（5 份 manifest）/ ollama / llama_cpp / cloud。
硬要求：能力过滤 —— 纯文本模型不出现在 ② 的视觉反推列表里；
探测失败退化为「公共层 + 手填扩展字段」，不把未知后端当 OpenAI 全兼容。

清单只读 DB 缓存与本地 manifest 文件，不触网；需要真机探测时去 /services
「重新检测」写回 model_capabilities / local_services 后再刷新本页。
"""
from __future__ import annotations

import json

from app.providers.adapters.base import serialize_params

PARAM_SCHEMA_VERSION = "v25.1"
SOURCE_KINDS = ("integrated", "ollama", "llama_cpp", "cloud")
BACKEND_OF_KIND = {"integrated": "integrated", "ollama": "ollama",
                   "llama_cpp": "llama_cpp", "cloud": "cloud"}


def _redact(url: str) -> str:
    """只留 scheme://host[:port]/path，去掉 query / userinfo / 凭据。"""
    from urllib.parse import urlparse
    try:
        p = urlparse(url)
        if not p.scheme or not p.netloc:
            return ""
        host = p.hostname or ""
        port = f":{p.port}" if p.port else ""
        return f"{p.scheme}://{host}{port}{p.path}"
    except Exception:
        return ""


def _manifest_caps(raw: dict) -> dict:
    """从 manifest 推视觉能力：input_mode 是唯一真相，不按名称猜。"""
    mode = raw.get("input_mode") or []
    if isinstance(mode, str):
        mode = [mode]
    video = raw.get("video") or {}
    return {"vision_image": bool("single_image" in mode or "image_multi" in mode
                                 or "video_frames" in mode),
            "multi_image": bool("image_multi" in mode or "video_frames" in mode),
            "vision_video": bool("video_frames" in mode or video.get("supported")),
            "input_mode": list(mode),
            "max_frames": int((video or {}).get("max_frames") or 8)}


def _integrated(manifests: dict) -> list[dict]:
    out = []
    for mid, m in (manifests or {}).items():
        raw = getattr(m, "raw", None) or (m if isinstance(m, dict) else {}) or {}
        caps = _manifest_caps(raw)
        if not caps["vision_image"]:
            continue                       # 能力过滤：不算视觉反推来源
        out.append({
            "id": f"integrated:{mid}", "source_kind": "integrated", "model_id": mid,
            "label": f"{raw.get('display_name') or mid} · 集成本地",
            "adapter": "integrated_worker", "provider_id": None,
            "base_url_redacted": "", "capabilities": caps,
            "multi_image": caps["multi_image"], "video_supported": caps["vision_video"],
            "max_frames": caps["max_frames"], "needs_provider": False,
            "note": f"conda env: {((raw.get('env') or {}).get('conda_env_name') or '—')};"
                    " 走原任务调度器与 5 模型链路",
        })
    return out


def _provider_rows(db) -> list[dict]:
    rows = db.query("SELECT * FROM providers WHERE enabled=1 ORDER BY created_at")
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["capabilities"] = json.loads(d.pop("capabilities_json") or "{}")
        except Exception:
            d["capabilities"] = {}
        out.append(d)
    return out


def _in_catalog(row) -> bool:
    """v32：本次检测未枚举到的模型（已删除/端点未响应）不进 ② 视觉来源。"""
    try:
        d = dict(row)          # db.query 返回 sqlite3.Row，没有 .get()
        return json.loads(d.get("params_json") or "{}").get("in_catalog", True) is not False
    except Exception:
        return True


def _local_service_rows(db) -> list[dict]:
    return [dict(r) for r in db.query("SELECT * FROM model_capabilities "
                                      "WHERE vision_image=1 ORDER BY model_name")
            if _in_catalog(r)]


def _local(db, kind: str) -> list[dict]:
    """ollama / llama_cpp 来源来自能力缓存（v24 WP14 播种 + /api/show、/props 探测）。"""
    adapters = {"ollama": ("ollama",), "llama_cpp": ("llama_server", "llama_cpp")}
    providers = _provider_rows(db)
    services = {r["kind"]: r for r in db.query("SELECT * FROM local_services")}
    out = []
    for row in _local_service_rows(db):
        if row["service_kind"] != kind:
            continue
        try:
            meta = json.loads(row.get("params_json") or "{}")
        except Exception:
            meta = {}
        caps = {"vision_image": True, "multi_image": bool(row["multi_image"]),
                "vision_video": bool(row["vision_video"]), "input_mode": ["image_multi"],
                "max_frames": 8, "probe_source": row["probe_source"],
                "vision_verified": bool(meta.get("vision_verified")),
                "needs_verification": bool(meta.get("needs_verification")),
                "projector": meta.get("projector", "")}
        # 只认精确 model_id：空 model_id 的 Provider 不能算「某模型已注册」，
        # 否则请求体会带上空 model，且 7B 等未注册模型被误标为可用。
        matching = [p for p in providers if p["adapter"] in adapters[kind]
                    and p["model_id"] == row["model_name"]]
        p = matching[0] if matching else None
        svc = services.get(kind)
        out.append({
            "id": f"{kind}:{row['model_name']}", "source_kind": kind,
            "model_id": row["model_name"],
            "label": f"{row['model_name']} · 本地服务 ({row['probe_source']})",
            "adapter": p["adapter"] if p else ("ollama" if kind == "ollama" else "llama_server"),
            "provider_id": p["id"] if p else None,
            "base_url_redacted": _redact(p["base_url"]) if p else
                                (_redact(svc["endpoint"]) if svc else ""),
            "capabilities": caps, "multi_image": caps["multi_image"],
            "video_supported": caps["vision_video"],
            "max_frames": 8, "needs_provider": p is None,
            "note": (row["note"] or ("尚未注册 Provider：到 /services 或 /providers "
                                     "把该模型应用于工作台后再提交" if p is None else
                                     "能力探测已确认视觉可用"))
                    + ("；⚠ 未检出 Projector，视觉通道需真机实测，失败可换已挂载视觉的模型"
                       if caps["needs_verification"] else ""),
        })
    return out


def _cloud(db) -> list[dict]:
    out = []
    for p in _provider_rows(db):
        caps = p["capabilities"] or {}
        if not caps.get("vision_image"):
            continue                       # 硬要求：不把未声明视觉能力的云 Provider 列进 ②
        if p["adapter"] in ("ollama", "llama_server", "async_task", "comfyui", "translate"):
            continue                       # 本地/异步/翻译 Provider 归各自来源
        url = p["base_url"] or ""
        # 声明了 vision_image 不等于支持多图：只有显式 multi_image / vision_video
        # 才允许送多图消息，否则视频抽帧路径会静默传一摞图给单图后端。
        multi_image = bool(caps.get("multi_image") or caps.get("vision_video"))
        out.append({
            "id": f"cloud:{p['id']}", "source_kind": "cloud",
            "model_id": p["model_id"] or p["name"],
            "label": f"{p['name']} · 云端 OpenAI 兼容",
            "adapter": p["adapter"], "provider_id": p["id"],
            "base_url_redacted": _redact(url),
            "capabilities": {"vision_image": True,
                             "multi_image": multi_image,
                             "vision_video": bool(caps.get("vision_video")),
                             "input_mode": ["single_image"] + (["image_multi"] if multi_image else []),
                             "max_frames": 8 if multi_image else 1},
            "multi_image": multi_image, "video_supported": bool(caps.get("vision_video")),
            "max_frames": 8 if multi_image else 1, "needs_provider": False,
            "note": p["note"] or ("兼容层吃 image_url data URI；Key 由 KeyVault 本地加密保管"
                                  if multi_image else
                                  "仅声明单图视觉能力；视频多帧需在 /providers 补充 capabilities.multi_image"),
        })
    return out


def list_sources(db, manifests: dict | None = None) -> dict:
    """② 的统一模型来源清单（视觉反推可用项），不触网。"""
    items = (_integrated(manifests or {}) + _local(db, "ollama")
             + _local(db, "llama_cpp") + _cloud(db))
    by_kind: dict = {k: [] for k in SOURCE_KINDS}
    for x in items:
        by_kind[x["source_kind"]].append(x)
        x["param_schema_version"] = PARAM_SCHEMA_VERSION
        x["capabilities_snapshot"] = dict(x["capabilities"])
    text_llm = []
    for row in db.query("SELECT * FROM model_capabilities WHERE vision_image=0 "
                        "ORDER BY model_name"):
        text_llm.append({"model_name": row["model_name"],
                         "service_kind": row["service_kind"]})
    return {"items": items, "by_source": by_kind, "total": len(items),
            "source_kinds": list(SOURCE_KINDS), "text_llm_only": text_llm,
            "param_schema_version": PARAM_SCHEMA_VERSION,
            "capabilities_snapshot": {x["id"]: x["capabilities"] for x in items},
            "note": "能力过滤：纯文本模型不出现在 ② 视觉反推列表；清单只读 DB/manifest 缓存，"
                    "真机能力探测请到 /services 重新检测"}


def explain(db, manifests: dict | None = None) -> dict:
    """把 ② 下拉里「来源(数字)」与模型名怎么来的说清楚，便于界面直接展示。"""
    data = list_sources(db, manifests)
    caps_rows = [dict(r) for r in db.query(
        "SELECT service_kind,model_name,vision_image,multi_image,vision_video,probe_source "
        "FROM model_capabilities ORDER BY service_kind,model_name")]
    providers = _provider_rows(db)
    derivation = {
        "integrated": "扫描 models/*/manifest.yaml；input_mode 含 single_image/image_multi/video_frames 即算视觉来源，model_id 取 manifest 的 id",
        "ollama": "读 model_capabilities 里 service_kind=ollama 且 vision_image=1 的行（来自 /api/show、/api/tags 探测或 KNOWN_MODELS 播种），名字取 model_name",
        "llama_cpp": "同上，service_kind=llama_cpp；视觉能力以 /props 的 mmproj / modalities 为准",
        "cloud": "读 providers 表 enabled=1 且 capabilities.vision_image=true、adapter 为 OpenAI 兼容的行，名字取 provider.name / model_id",
    }
    return {
        "counts": {k: len(v) for k, v in data["by_source"].items()},
        "total": data["total"],
        "derivation": derivation,
        "items": [{"id": x["id"], "source_kind": x["source_kind"],
                   "model_id": x["model_id"], "label": x["label"],
                   "multi_image": x["multi_image"],
                   "needs_provider": x["needs_provider"]}
                  for x in data["items"]],
        "capability_rows": caps_rows,
        "provider_count": len(providers),
        "param_schema_version": PARAM_SCHEMA_VERSION,
        "note": "清单只读 DB/manifest 缓存不触网；真机探测在 /services「重新检测」写回后刷新。"
                "计数即 by_source 各类条目数，下拉模型名即该来源的 id/label；"
                "纯文本模型被硬过滤，列在 text_llm_only 供文本 LLM 归并使用。",
        "text_llm_only": data["text_llm_only"],
    }


def resolve(db, source_id: str, manifests: dict | None = None) -> dict | None:
    for x in list_sources(db, manifests)["items"]:
        if x["id"] == source_id:
            return x
    return None


def serialize(db, source_id: str, params: dict | None = None,
              extensions: dict | None = None, manifests: dict | None = None) -> dict:
    """§5.4 提交契约：规范化键 → 后端实际键名 + 三态 warning。"""
    src = resolve(db, source_id, manifests)
    if src is None:
        return {"ok": False, "error_code": "SOURCE_NOT_FOUND",
                "error_message": f"未知来源：{source_id}"}
    p = dict(params or {})
    ext = dict(extensions or {})
    conflicts = [k for k in ext if k in p]
    backend = BACKEND_OF_KIND.get(src["source_kind"], "cloud")
    if src["source_kind"] == "cloud" and src["base_url_redacted"] and any(
            x in src["base_url_redacted"] for x in ("localhost", "127.0.0.1")):
        backend = "cloud_legacy"
    if src["source_kind"] == "ollama" and src["adapter"] != "ollama":
        backend = "ollama_compat"
    body, warnings = serialize_params(p, backend)
    for k in conflicts:
        warnings.append(f"扩展字段 {k} 与规范化键冲突，已忽略")
        ext.pop(k)
    body.update(ext)
    return {"ok": True, "source_id": source_id, "source_kind": src["source_kind"],
            "model_id": src["model_id"], "backend": backend,
            "request_params": body, "warnings": warnings,
            "capabilities_snapshot": src["capabilities_snapshot"],
            "param_schema_version": PARAM_SCHEMA_VERSION,
            "extensions": ext,
            "submission_contract": {"source_kind": src["source_kind"],
                                    "provider_id": src["provider_id"],
                                    "model_id": src["model_id"], "params": p,
                                    "extensions": ext}}
