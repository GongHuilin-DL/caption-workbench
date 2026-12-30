"""「应用于工作台」：把已探测服务/模型注册成 Provider（design-v2 §4.3 / §4.4）。

把选中服务/模型注册成 Provider，随后自动出现在 ② 的模型来源里。
硬边界：
- 只读 DB 里已探测到的服务与能力缓存，**不触网、不启停进程、不新增 conda 环境**；
- 能力以 `model_capabilities`（WP14 的 /api/show、/props 探测结果）为准，
  不按名称猜；纯文本模型注册为 llm Provider，明确不进 ② 视觉反推列表；
- 幂等：同 adapter + base_url + model_id 已存在就复用，不重复建；
- 撤销只删本功能创建、带可识别标记的 Provider，绝不误删用户手工配置。
"""
from __future__ import annotations

import json
import time
import uuid

# note 里的归属标记；撤销时精确匹配，避免误删手工 Provider
APPLY_MARK = "applied_from_service="
ADAPTER_OF_KIND = {"ollama": "ollama", "llama_cpp": "llama_server"}
SOURCE_KIND_OF_SERVICE = {"ollama": "ollama", "llama_cpp": "llama_cpp"}


def mark(service_id: str, model_name: str) -> str:
    return f"{APPLY_MARK}{service_id}|{model_name}"


def _capabilities(row: dict) -> dict:
    """v32：注册的 Provider 也带上探测证据状态，便于 Provider 页核对。"""
    try:
        meta = json.loads(row.get("params_json") or "{}")
    except Exception:
        meta = {}
    return {"chat": True, "streaming": True,
            "vision_image": bool(row["vision_image"]),
            "vision_video": bool(row["vision_video"]),
            "multi_image": bool(row["multi_image"]),
            "pure_text": bool(row["pure_text"]),
            "vision_verified": bool(meta.get("vision_verified")),
            "needs_verification": bool(meta.get("needs_verification")),
            "projector": meta.get("projector", ""),
            "probe_source": row.get("probe_source", "")}


def list_applied(db, service_id: str | None = None) -> dict:
    """列出本功能注册的 Provider，供 /services 页显示「已应用于工作台」。"""
    rows = [dict(r) for r in db.query("SELECT * FROM providers ORDER BY created_at")]
    out = []
    for r in rows:
        note = r["note"] or ""
        if not note.startswith(APPLY_MARK):
            continue
        payload = note[len(APPLY_MARK):]
        sid, _, model_name = payload.partition("|")
        if service_id and sid != service_id:
            continue
        out.append({"provider_id": r["id"], "service_id": sid,
                    "model_name": model_name, "name": r["name"],
                    "kind": r["kind"], "adapter": r["adapter"],
                    "base_url": r["base_url"], "model_id": r["model_id"],
                    "enabled": bool(r["enabled"]),
                    "source_id": f"{SOURCE_KIND_OF_SERVICE.get(sid, sid)}:{model_name}",
                    "in_vision_sources": r["kind"] == "vision"})
    return {"items": out, "total": len(out), "mark": APPLY_MARK}


def apply(db, *, service_id: str, model_name: str,
          name: str | None = None, api_key: str | None = None) -> dict:
    """注册为 Provider；失败一律结构化返回，不抛异常、不触网。"""
    srows = db.query("SELECT * FROM local_services WHERE id=?", (service_id,))
    if not srows:
        return {"ok": False, "error_code": "SERVICE_NOT_FOUND",
                "error_message": "服务不存在；请先在 /services 点「重新检测」"}
    s = dict(srows[0])
    kind = s["kind"]
    if kind not in ADAPTER_OF_KIND:
        return {"ok": False, "error_code": "UNSUPPORTED_SERVICE_KIND",
                "error_message": f"该服务类型不支持应用于工作台：{kind}"}
    endpoint = (s["endpoint"] or "").rstrip("/")
    if not endpoint:
        return {"ok": False, "error_code": "SERVICE_ENDPOINT_EMPTY",
                "error_message": "服务未探测到有效端点，无法注册 Provider"}

    crows = db.query("SELECT * FROM model_capabilities WHERE service_kind=? AND model_name=?",
                     (kind, model_name))
    if not crows:
        return {"ok": False, "error_code": "MODEL_NOT_PROBED",
                "error_message": "该模型未做能力探测；请先在 /services 重新检测或到隔离实验页探测"}
    cap = _capabilities(dict(crows[0]))
    row = dict(crows[0])
    adapter = ADAPTER_OF_KIND[kind]
    provider_kind = "vision" if cap["vision_image"] else "llm"

    # 幂等：同 adapter + endpoint + model_id 已存在则复用（不覆盖用户配置）
    existing = db.query("SELECT * FROM providers WHERE adapter=? AND base_url=? AND model_id=?",
                        (adapter, endpoint, model_name))
    if existing:
        e = dict(existing[0])
        return {"ok": True, "created": False, "provider_id": e["id"],
                "service_id": service_id, "model_name": model_name,
                "source_kind": SOURCE_KIND_OF_SERVICE[kind],
                "source_id": f"{SOURCE_KIND_OF_SERVICE[kind]}:{model_name}",
                "kind": e["kind"], "adapter": e["adapter"],
                "endpoint_redacted": endpoint,
                "capabilities_snapshot": cap,
                "appears_in_vision_sources": bool(cap["vision_image"]),
                "note": "已存在同端点同模型 Provider，直接复用；未改动其配置"}

    pid = "applied-" + uuid.uuid4().hex[:12]
    now = time.time()
    pname = name or f"{model_name} · {kind} 本地服务"
    db.execute(
        "INSERT INTO providers(id,name,kind,adapter,base_url,model_id,capabilities_json,"
        " proxy_override_json,secret_ref,enabled,preset_id,note,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,1,NULL,?,?,?)",
        (pid, pname, provider_kind, adapter, endpoint, model_name,
         json.dumps(cap, ensure_ascii=False), None, None,
         mark(service_id, model_name), now, now))
    # 本地服务通常无 Key；用户显式传入才入 KeyVault，绝不明文写 providers。
    # KeyVault 未就绪（degraded）时不阻断注册，只给结构化 warning。
    warning = None
    if api_key:
        from app.core.container import container
        from app.core.keyvault import KeyVault
        if container.vault is not None:
            try:
                KeyVault.save_secret(db, pid, container.vault, api_key)
            except Exception as e:
                warning = f"KeyVault 不可用，Key 未落库（{type(e).__name__}）；注册本身已完成"
    out = {"ok": True, "created": True, "provider_id": pid,
            "service_id": service_id, "model_name": model_name,
            "source_kind": SOURCE_KIND_OF_SERVICE[kind],
            "source_id": f"{SOURCE_KIND_OF_SERVICE[kind]}:{model_name}",
            "kind": provider_kind, "adapter": adapter,
            "endpoint_redacted": endpoint,
            "capabilities_snapshot": cap,
            "appears_in_vision_sources": bool(cap["vision_image"]),
            "vision_probe_source": row["probe_source"],
            "note": ("视觉模型已出现在 ② 的模型来源里，刷新工作台即可选择" if cap["vision_image"]
                     else "纯文本模型注册为 llm Provider，只用于文本加工/翻译/归并，"
                          "不出现在 ② 的视觉反推列表")}
    if warning:
        out["warning"] = warning
    return out


def unapply(db, *, service_id: str, provider_id: str) -> dict:
    """撤销注册：只删带归属标记且属于该服务的 Provider。"""
    rows = db.query("SELECT * FROM providers WHERE id=?", (provider_id,))
    if not rows:
        return {"ok": False, "error_code": "PROVIDER_NOT_FOUND",
                "error_message": "Provider 不存在"}
    r = dict(rows[0])
    note = r["note"] or ""
    if not note.startswith(APPLY_MARK) or not note[len(APPLY_MARK):].startswith(service_id + "|"):
        return {"ok": False, "error_code": "NOT_APPLIED_PROVIDER",
                "error_message": "该 Provider 不是本功能从此服务注册的，拒绝删除以保护手工配置"}
    db.execute("DELETE FROM provider_secrets WHERE provider_id=?", (provider_id,))
    db.execute("DELETE FROM providers WHERE id=?", (provider_id,))
    return {"ok": True, "removed": True, "provider_id": provider_id,
            "service_id": service_id,
            "model_name": note[len(APPLY_MARK):].partition("|")[2],
            "note": "已撤销；② 中该来源将重新标为「尚未注册 Provider」"}
